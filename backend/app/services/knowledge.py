"""RAG embed (8023) va Qdrant `rag_chunks` kolleksiyasi."""

from __future__ import annotations

import json
import os
import re
import uuid

import httpx

COLLECTION = "rag_chunks"
_POINT_NS = uuid.UUID("6f1c2a44-9b7e-5d31-8a60-2c4e91b0d7aa")
_TIMEOUT = httpx.Timeout(connect=3.0, read=60.0, write=30.0, pool=3.0)


def rag_url() -> str:
    return os.getenv("RAG_URL", "http://192.168.1.90:8023/rag/embed")


def rerank_url() -> str:
    return os.getenv("RAG_RERANK_URL", "http://192.168.1.90:8023/rag/rerank")


def qdrant_url() -> str:
    return os.getenv("QDRANT_URL", "http://192.168.1.90:6333").rstrip("/")


def collection() -> str:
    return os.getenv("QDRANT_COLLECTION", COLLECTION).strip() or COLLECTION


def _detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return "HTTP " + str(response.status_code)
    raw = body.get("detail") if isinstance(body, dict) else ""
    if isinstance(raw, dict):
        raw = raw.get("detail") or raw.get("message") or raw
    text = str(raw or "").strip()
    return (text or "HTTP " + str(response.status_code))[:240]


def embed_texts(texts: list[str], prompt: str = "query") -> tuple[list[list[float]] | None, str]:
    if not texts:
        return None, "matn yoʻq"
    try:
        with httpx.Client(timeout=_TIMEOUT) as client:
            response = client.post(rag_url(), json={"texts": texts, "prompt": prompt})
    except httpx.HTTPError as exc:
        return None, exc.__class__.__name__
    if response.status_code != 200:
        return None, _detail(response)
    body = response.json()
    vectors = body.get("embeddings") if isinstance(body, dict) else None
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        return None, "embeddings yoʻq"
    if not vectors or not isinstance(vectors[0], list) or not vectors[0]:
        return None, "embeddings boʻsh"
    return vectors, ""


def _ensure(client: httpx.Client, dim: int) -> str:
    url = qdrant_url() + "/collections/" + collection()
    found = client.get(url)
    if found.status_code == 200:
        return ""
    if found.status_code != 404:
        return _detail(found)
    created = client.put(url, json={"vectors": {"size": dim, "distance": "Cosine"}})
    if created.status_code not in {200, 201}:
        return _detail(created)
    return ""


def delete_document(document_id: int) -> tuple[bool, str]:
    try:
        with httpx.Client(timeout=_TIMEOUT) as client:
            saved = client.post(
                qdrant_url() + "/collections/" + collection() + "/points/delete",
                json={"filter": {"must": [{"key": "document_id", "match": {"value": document_id}}]}},
            )
    except httpx.HTTPError as exc:
        return False, exc.__class__.__name__
    if saved.status_code not in {200, 201}:
        return False, _detail(saved)
    return True, ""


def chunk_counts_by_document() -> dict[int, int] | None:
    """Qdrant rag_chunks dagi haqiqiy bo'laklar. Servis javob bermasa None."""
    try:
        with httpx.Client(timeout=_TIMEOUT) as client:
            found = client.get(qdrant_url() + "/collections/" + collection())
            if found.status_code == 404:
                return {}
            if found.status_code != 200:
                return None
            counts: dict[int, int] = {}
            offset = None
            while True:
                body: dict = {"limit": 256, "with_payload": ["document_id"], "with_vector": False}
                if offset is not None:
                    body["offset"] = offset
                page = client.post(qdrant_url() + "/collections/" + collection() + "/points/scroll", json=body)
                if page.status_code != 200:
                    return None
                result = page.json().get("result") or {}
                points = result.get("points") or []
                for point in points:
                    raw = (point.get("payload") or {}).get("document_id")
                    try:
                        doc_id = int(raw)
                    except (TypeError, ValueError):
                        continue
                    counts[doc_id] = counts.get(doc_id, 0) + 1
                offset = result.get("next_page_offset")
                if not offset or not points:
                    break
            return counts
    except httpx.HTTPError:
        return None


def reindex_document(document_id: int, file_name: str, country_code: str, classification: str, topic: str, texts: list[str]) -> tuple[int, str]:
    """Eski nuqtalarni o‘chirib, berilgan matnlardan yangi vektor yozadi."""
    from app.services.ingest import chunk_text

    chunks: list[str] = []
    for text in texts:
        clean = (text or "").strip()
        if clean:
            chunks.extend(chunk_text(clean))
    removed, why = delete_document(document_id)
    if not removed:
        return 0, why or "eski nuqtalar o‘chirilmadi"
    if not chunks:
        return 0, ""
    vectors, err = embed_texts(chunks, "passage")
    if err or not vectors or len(vectors) != len(chunks):
        return 0, err or "embedding yo‘q"
    points = []
    for index, (piece, vector) in enumerate(zip(chunks, vectors)):
        if not isinstance(vector, list) or not vector:
            return 0, "embedding bo‘sh"
        points.append({
            "id": point_id(document_id, index),
            "vector": vector,
            "payload": {
                "document_id": document_id,
                "file_name": file_name,
                "country_code": country_code,
                "classification": classification,
                "topic": topic,
                "text": piece,
            },
        })
    ok, why = upsert(points)
    if not ok:
        return 0, why or "qdrant yozilmadi"
    return len(chunks), ""


def point_id(document_id: int, index: int) -> str:
    return str(uuid.uuid5(_POINT_NS, str(document_id) + ":" + str(index)))


def upsert(points: list[dict]) -> tuple[bool, str]:
    if not points:
        return False, "nuqta yoʻq"
    dim = len(points[0].get("vector") or [])
    if dim < 2:
        return False, "vektor yoʻq"
    try:
        with httpx.Client(timeout=_TIMEOUT) as client:
            ready = _ensure(client, dim)
            if ready:
                return False, ready
            saved = client.put(
                qdrant_url() + "/collections/" + collection() + "/points",
                json={"points": points},
            )
    except httpx.HTTPError as exc:
        return False, exc.__class__.__name__
    if saved.status_code not in {200, 201}:
        return False, _detail(saved)
    return True, ""


def _rerank(query: str, hits: list[dict]) -> list[dict]:
    documents = [str((hit.get("payload") or {}).get("text") or "") for hit in hits]
    if not any(documents):
        return hits
    try:
        with httpx.Client(timeout=_TIMEOUT) as client:
            response = client.post(
                rerank_url(),
                json={"query": query, "documents": documents, "top_k": len(documents)},
            )
    except httpx.HTTPError:
        return hits
    if response.status_code != 200:
        return hits
    body = response.json()
    order = body.get("results") if isinstance(body, dict) else None
    if not isinstance(order, list):
        return hits
    ranked = []
    for item in order:
        if not isinstance(item, dict):
            continue
        index = item.get("index")
        if isinstance(index, int) and 0 <= index < len(hits):
            ranked.append(hits[index])
    return ranked or hits


def _by_score(hits: list[dict]) -> list[dict]:
    scored = [hit for hit in hits if isinstance(hit, dict)]
    if not scored:
        return []
    best = max(float(hit.get("score") or 0) for hit in scored)
    kept = []
    for hit in scored:
        score = float(hit.get("score") or 0)
        if score < 0.45 or best - score > 0.15:
            continue
        kept.append(hit)
    return kept


def _hit_file(hit: dict) -> str:
    payload = hit.get("payload") if isinstance(hit, dict) else {}
    return str((payload or {}).get("file_name") or "")


def _in_files(hit: dict, files: list[str]) -> bool:
    if not files:
        return True
    return _hit_file(hit) in files


def _hit_key(hit: dict) -> str:
    payload = hit.get("payload") if isinstance(hit, dict) else {}
    payload = payload or {}
    doc = payload.get("document_id")
    if doc is not None:
        return "doc:" + str(doc)
    return "file:" + str(payload.get("file_name") or "") + ":" + str(payload.get("text") or "")[:80]


def _rrf_merge(dense: list[dict], keyword: list[dict], limit: int = 8) -> list[dict]:
    """Reciprocal Rank Fusion: Qdrant vektor + SQLite keyword."""
    bag: dict[str, dict] = {}
    score: dict[str, float] = {}
    for rank, hit in enumerate(dense or []):
        if not isinstance(hit, dict):
            continue
        key = _hit_key(hit)
        bag[key] = hit
        score[key] = score.get(key, 0.0) + 1.0 / (60 + rank + 1)
    for rank, hit in enumerate(keyword or []):
        if not isinstance(hit, dict):
            continue
        key = _hit_key(hit)
        if key not in bag:
            bag[key] = hit
        else:
            # Keyword parchasi joy nomi atrofida bo‘lsa — uni ustun qo‘yamiz
            old = str(((bag[key].get("payload") or {}).get("text") or ""))
            new = str(((hit.get("payload") or {}).get("text") or ""))
            via = str(((hit.get("payload") or {}).get("via") or ""))
            if via == "keyword" or len(new) > len(old) + 40:
                bag[key] = hit
        # Keyword hitlarga biroz ko‘proq RRF vazn
        score[key] = score.get(key, 0.0) + 1.35 / (60 + rank + 1)
        name = str(((hit.get("payload") or {}).get("file_name") or "")).lower()
        text = str(((hit.get("payload") or {}).get("text") or "")).casefold()
        if name.endswith((".wav", ".mp3", ".m4a", ".ogg")) or "shovqinli" in text:
            score[key] -= 0.008
        if float(hit.get("score") or 0) >= 0.72:
            score[key] += 0.02
    ordered = sorted(bag.keys(), key=lambda key: score.get(key, 0.0), reverse=True)
    out = []
    for key in ordered[: max(1, limit)]:
        hit = dict(bag[key])
        hit["score"] = max(float(hit.get("score") or 0), 0.48 + score.get(key, 0.0))
        out.append(hit)
    return out


def _pin_keyword_leaders(ranked: list[dict], keyword: list[dict], limit: int = 5) -> list[dict]:
    """Yuqori keyword hitlarni rerankdan keyin ham birinchi o‘rinda saqlaydi."""
    leaders = []
    for hit in keyword or []:
        if not isinstance(hit, dict):
            continue
        if float(hit.get("score") or 0) < 0.70:
            continue
        leaders.append(hit)
        if len(leaders) >= 2:
            break
    if not leaders:
        return ranked or []
    seen = set()
    out = []
    for hit in leaders + list(ranked or []):
        key = _hit_key(hit)
        if key in seen:
            continue
        seen.add(key)
        out.append(hit)
        if len(out) >= max(1, limit):
            break
    return out


def search(query: str, scope: str = "all", files: list[str] | None = None, limit: int = 5) -> tuple[list[dict] | None, list[dict], str]:
    """Gibrid: Qdrant vektor + SQLite keyword (RRF). Xato bo‘lsa (None, [], sabab)."""
    from app import db
    from app.services.answer_clean import dedupe_hits

    chosen = [name for name in (files or []) if name]
    keyword = []
    try:
        if not chosen:
            keyword = db.keyword_hits(query, scope=scope or "all", limit=max(8, limit))
    except Exception:
        keyword = []

    vectors, err = embed_texts([query], "query")
    dense: list[dict] = []
    dense_err = ""
    if err or not vectors:
        dense_err = err or "embeddings yoʻq"
    else:
        fetch = max(12, limit)
        body: dict = {"vector": vectors[0], "limit": fetch, "score_threshold": 0.28, "with_payload": True}
        must = []
        if len(chosen) == 1:
            must.append({"key": "file_name", "match": {"value": chosen[0]}})
        elif chosen:
            body["filter"] = {"should": [{"key": "file_name", "match": {"value": name}} for name in chosen]}
        elif scope and scope not in {"", "all", "proj"}:
            must.append({"key": "country_code", "match": {"value": scope}})
        if must:
            body["filter"] = {"must": must}
        try:
            with httpx.Client(timeout=_TIMEOUT) as client:
                response = client.post(
                    qdrant_url() + "/collections/" + collection() + "/points/search",
                    json=body,
                )
        except httpx.HTTPError as exc:
            dense_err = exc.__class__.__name__
            response = None
        if response is not None:
            if response.status_code != 200:
                dense_err = _detail(response)
            else:
                payload = response.json()
                hits = payload.get("result") if isinstance(payload, dict) else None
                if isinstance(hits, list):
                    dense = [hit for hit in hits if isinstance(hit, dict) and _in_files(hit, chosen)]

    file_only = []
    if chosen and not dense:
        file_only = _chunks_for_files(chosen)

    if not dense and not keyword and not file_only:
        return None if dense_err and not keyword else [], [], dense_err

    primary_pool = [hit for hit in dense if float(hit.get("score") or 0) >= 0.42]
    merged = _rrf_merge(primary_pool or dense, keyword, limit=max(8, limit))
    if not merged and file_only:
        merged = file_only
    ranked = dedupe_hits(_rerank(query, merged))
    # Rerank noyob keyword hitlarni yutib yubormasin (Panjshir/in-146 holati)
    ranked = _pin_keyword_leaders(ranked, keyword, limit=max(5, limit))[:5]
    used_text = {str((hit.get("payload") or {}).get("text") or "")[:160] for hit in ranked}
    neighbors = []
    for hit in sorted((dense or []) + (keyword or []), key=lambda item: float(item.get("score") or 0), reverse=True):
        score = float(hit.get("score") or 0)
        text = str((hit.get("payload") or {}).get("text") or "")[:160]
        if score < 0.28 or text in used_text:
            continue
        neighbors.append(hit)
        used_text.add(text)
        if len(neighbors) >= 5:
            break
    if not neighbors and file_only:
        neighbors = file_only[:5]
    return ranked, neighbors, ""


def _chunks_for_files(files: list[str]) -> list[dict]:
    """Biriktirilgan faylning o‘z bo‘laklari. Vektor bali past bo‘lsa ham taklif shu faylda qoladi."""
    found = []
    try:
        with httpx.Client(timeout=_TIMEOUT) as client:
            for name in files:
                response = client.post(
                    qdrant_url() + "/collections/" + collection() + "/points/scroll",
                    json={
                        "filter": {"must": [{"key": "file_name", "match": {"value": name}}]},
                        "limit": 5,
                        "with_payload": True,
                    },
                )
                if response.status_code != 200:
                    continue
                points = (response.json() or {}).get("result", {}).get("points") or []
                for point in points:
                    if isinstance(point, dict):
                        found.append({"score": 0.32, "payload": point.get("payload") or {}})
    except httpx.HTTPError:
        return []
    return found


def _fold(text: str) -> str:
    table = str.maketrans({"ʻ": "", "ʼ": "", "’": "", "'": "", "`": "", "‘": ""})
    return (text or "").casefold().translate(table)


_CYR_FOLD = (
    ("ш", "sh"), ("ч", "ch"), ("ё", "yo"), ("ю", "yu"), ("я", "ya"),
    ("ў", "o"), ("ӯ", "u"), ("ғ", "g"), ("қ", "q"), ("ҳ", "h"), ("ҷ", "j"), ("ӣ", "i"),
    ("ж", "j"), ("ц", "ts"), ("э", "e"),
    ("а", "a"), ("б", "b"), ("в", "v"), ("г", "g"), ("д", "d"), ("е", "e"), ("з", "z"),
    ("и", "i"), ("й", "y"), ("к", "k"), ("л", "l"), ("м", "m"), ("н", "n"), ("о", "o"),
    ("п", "p"), ("р", "r"), ("с", "s"), ("т", "t"), ("у", "u"), ("ф", "f"), ("х", "x"), ("ы", "i"),
)


def _fold_query(text: str) -> str:
    value = _fold(text)
    for src, dst in _CYR_FOLD:
        value = value.replace(src, dst)
    return value


_COUNTRY_ALIASES = (
    ("qirgiziston", "KG", "Qirgʻiziston"),
    ("qozogiston", "KZ", "Qozogʻiston"),
    ("turkmaniston", "TM", "Turkmaniston"),
    ("tojikiston", "TJ", "Tojikiston"),
    ("afgoniston", "AF", "Afgʻoniston"),
    ("ozbekiston", "UZ", "Oʻzbekiston"),
)


def _detect_country(question: str, folders: list[dict]) -> tuple[str, str, bool]:
    import re

    folded = _fold(question)
    found: list[tuple[int, str, str, bool]] = []
    for folder in folders:
        code = str(folder.get("country_code") or "").upper()
        name = str(folder.get("name") or code)
        if not code:
            continue
        name_at = folded.find(_fold(name)) if _fold(name) else -1
        code_at = re.search(rf"(?<![a-z]){_fold(code)}(?![a-z])", folded)
        if name_at >= 0:
            found.append((name_at, code, name, True))
        elif code_at:
            found.append((code_at.start(), code, name, True))
    for alias, code, name in _COUNTRY_ALIASES:
        at = folded.find(alias)
        if at < 0:
            continue
        known = next((item for item in folders if str(item.get("country_code") or "").upper() == code), None)
        label = str(known.get("name")) if known else name
        found.append((at, code, label, known is not None))
    if not found:
        return "", "", False
    found.sort(key=lambda item: (item[0], -len(item[2])))
    _at, code, name, known = found[0]
    return code, name, known


_LATIN_NAME = {
    "UZ": "Oʻzbekiston",
    "KZ": "Qozogʻiston",
    "KG": "Qirgʻiziston",
    "TJ": "Tojikiston",
    "TM": "Turkmaniston",
    "AF": "Afgʻoniston",
}
_CYR_NAME = {
    "UZ": "Ўзбекистон",
    "KZ": "Қозоғистон",
    "KG": "Қирғизистон",
    "TJ": "Тожикистон",
    "TM": "Туркманистон",
    "AF": "Афғонистон",
}
_EXTRA_ALIASES = (
    ("tojiiston", "TJ"),
    ("tojiston", "TJ"),
    ("qirgiston", "KG"),
    ("kirgiziston", "KG"),
    ("qozoqiston", "KZ"),
    ("turkmeniston", "TM"),
    ("afganiston", "AF"),
    ("uzbekiston", "UZ"),
)
_TAJIK_MARK = re.compile(r"[ҷӯӣҶӮӢ]")
_PLACES = (
    ("toshkent", "tashkent", "тошкент", "ташкент"),
    ("dushanbe", "dushanb", "душанбе"),
    ("moskva", "moscow", "москва"),
    ("astana", "астана"),
    ("bishkek", "бишкек"),
    ("qobul", "kabul", "кобул", "кабул"),
)


def asked_country(question: str) -> dict:
    """Savoldagi bitta davlat. Imlo xatolari va kirill yozuv ham hisobga olinadi."""
    folded = _fold_query(question)
    found: list[tuple[int, str]] = []
    for alias, code, _name in _COUNTRY_ALIASES:
        at = folded.find(alias)
        if at >= 0:
            found.append((at, code))
    for alias, code in _EXTRA_ALIASES:
        at = folded.find(alias)
        if at >= 0:
            found.append((at, code))
    codes = []
    for _at, code in sorted(found):
        if code not in codes:
            codes.append(code)
    if len(codes) != 1:
        return {"code": "", "bare": False, "latin": "", "cyr": ""}
    code = codes[0]
    stripped = folded
    for alias, alias_code, _name in _COUNTRY_ALIASES:
        if alias_code == code:
            stripped = stripped.replace(alias, " ")
    for alias, alias_code in _EXTRA_ALIASES:
        if alias_code == code:
            stripped = stripped.replace(alias, " ")
    bare = len(re.sub(r"[^a-z0-9]+", "", stripped)) < 3
    return {"code": code, "bare": bare, "latin": _LATIN_NAME[code], "cyr": _CYR_NAME[code]}


POLITE_MISS = (
    "Kechirasiz, so‘ralgan mavzu bo‘yicha hozircha bazada tasdiqlangan ma’lumot topilmadi. "
    "Agar istasangiz, mavjud davlatlar kesimida boshqa ma’lumotlarni tahlil qilib berishim mumkin."
)


def empty_country_text(code: str) -> str:
    name = _LATIN_NAME.get((code or "").upper(), code or "Bu yo‘nalish")
    return (
        "Kechirasiz, " + name + " bo‘yicha hozircha bazada tasdiqlangan ma’lumot topilmadi. "
        "Agar istasangiz, mavjud davlatlar kesimida boshqa ma’lumotlarni tahlil qilib berishim mumkin."
    )


def _active_rows() -> list[dict]:
    from app import db
    return db.active_catalog()


def greeting_inventory() -> str:
    rows = _active_rows()
    counts: dict[str, int] = {}
    for row in rows:
        code = (row.get("country_code") or "ALL").upper() or "ALL"
        counts[code] = counts.get(code, 0) + 1
    if not counts:
        return "Assalomu alaykum! Hozircha bazada tasdiqlangan hujjat yo‘q."
    order = ["AF", "TJ", "KG", "KZ", "TM", "UZ", "ALL"]
    lines = ["Assalomu alaykum! Hozirda tizim bazasida quyidagi davlatlar bo‘yicha tasdiqlangan ma’lumotlar mavjud:"]
    for code in order:
        if code not in counts:
            continue
        label = "Umumiy" if code == "ALL" else _LATIN_NAME.get(code, code)
        lines.append("— " + label + ": " + str(counts[code]) + " ta hujjat")
    for code, count in counts.items():
        if code not in order:
            lines.append("— " + code + ": " + str(count) + " ta hujjat")
    return "\n".join(lines)


def brief_from_summaries() -> str:
    from app import db
    rows = db.active_briefs()
    if not rows:
        return "Marhamat. Hozircha tasdiqlangan xulosa yig‘ilmagan. Mavjud davlatni aytsangiz, shu bo‘yicha tahlil qilaman."
    lines = ["Marhamat, hozirgi bazadagi asosiy materiallar bo‘yicha qisqa tahliliy xulosa:"]
    for row in rows[:6]:
        code = (row.get("country_code") or "").upper()
        label = _LATIN_NAME.get(code, code or "Umumiy")
        text = " ".join(str(row.get("summary_uz") or "").split())
        if text:
            lines.append(label + ": " + text[:280])
    return "\n".join(lines)


def fast_route(query: str, chosen: list | None = None, folders: list | None = None) -> dict | None:
    """Aniq davlat savolini modelga yubormasdan yo‘naltiradi."""
    folded = _fold_query(query)
    ask = asked_country(query)
    when = "today" if "bugun" in folded else "all"
    if ask["code"]:
        bare = bool(ask["bare"])
        phrase = ask["latin"] + " bo‘yicha qisqa tahliliy xulosa"
        return {
            "intent": "search" if bare else "both",
            "country": ask["code"],
            "time": when,
            "search_query": phrase if bare else (query or ""),
        }
    if any(token in folded for token in ("nechta fayl", "bazada nima", "inventar")):
        return {"intent": "meta", "country": None, "time": when, "search_query": query or ""}
    words = [word for word in folded.split() if len(word) >= 4]
    if any(ch.isdigit() for ch in (query or "")) or len(words) >= 3:
        return {"intent": "search", "country": None, "time": when, "search_query": query or ""}
    return None


def direct_reply(query: str) -> str | None:
    folded = _fold_query(query)
    if "assalom" in folded:
        from app.services.voice_guard import GREET
        return GREET
    if "qaysi davlat" in folded:
        return greeting_inventory()
    asks_brief = "rahmat" in folded or "qisqa tahlil" in folded or "umumiy tahlil" in folded
    if asks_brief and not asked_country(query)["code"]:
        return brief_from_summaries()
    return None


def _clip_sentences(text: str, count: int, limit: int) -> str:
    clean = " ".join((text or "").split())
    parts = [part.strip() for part in re.split(r"(?<=[.!?])\s+", clean) if part.strip()]
    chosen = " ".join(parts[:count]) if parts else clean
    if len(chosen) > limit:
        chosen = chosen[:limit].rsplit(" ", 1)[0].strip()
    return chosen.strip()


_ARAB = re.compile(r"[\u0600-\u06FF]")
_CYR = re.compile(r"[\u0400-\u04FF]")


_EN_WORD = re.compile(
    r"\b(the|and|of|in|to|for|with|from|that|this|which|political|government|relations|volume|issue|central)\b",
    re.IGNORECASE,
)
_UZ_WORD = re.compile(
    r"\b(va|ning|uchun|bilan|haqida|davlat|mamlakat|respublika|prezident|bo‘yicha|bo'yicha|qilindi|bo‘ldi|bo'ldi)\b",
    re.IGNORECASE,
)
_TG_LATIN = re.compile(
    r"(meguy|parvanda|bovar|nador|kabiri|gunohkor|vazorat|xostasi|jandar|"
    r"mavzuoy|pechida|darmis|darunjo|jumlad|voyati|kuzatishmaydi|shea\s+kane|"
    r"xabarxo|griftashu|yovta|namerikov)",
    re.IGNORECASE,
)


def phonetic_noise(text: str, *, low_confidence: bool = False) -> bool:
    """Faqat haqiqatan bo‘sh / low_confidence yoki lotin fonetik axlat.

    MMS-1B-all tojik kirill matnini (_TAJIK_MARK / kirill) bloklamaydi.
    """
    raw = (text or "").strip()
    if low_confidence:
        return True
    if not raw:
        return True
    # Haqiqiy tojik/rus/dariy yozuv — fonetik shovqin emas
    if _TAJIK_MARK.search(raw) or len(_CYR.findall(raw)) >= 8 or len(_ARAB.findall(raw)) >= 8:
        return False
    hits = _TG_LATIN.findall(raw)
    if len(hits) >= 2:
        return True
    words = re.findall(r"[A-Za-zʻʼ']{4,}", raw)
    return bool(hits) and len(_UZ_WORD.findall(raw)) == 0 and len(words) >= 8

def script_foreign(text: str) -> bool:
    """Dariy, arab, rus va tojik matn o‘zbekcha hisoblanmaydi."""
    raw = text or ""
    if _TAJIK_MARK.search(raw):
        return True
    arab = len(_ARAB.findall(raw))
    cyr = len(_CYR.findall(raw))
    latin = len(re.findall(r"[A-Za-z]", raw))
    if arab >= 20 or (arab > 12 and arab > latin):
        return True
    return cyr > 12 and cyr > latin


def needs_translation(text: str) -> bool:
    """O‘zbekcha bo‘lmagan matn — arab, kirill, ingliz yoki tojik lotin transkripsiyasi."""
    if script_foreign(text):
        return True
    raw = text or ""
    uz = len(_UZ_WORD.findall(raw))
    en = len(_EN_WORD.findall(raw))
    tg = len(_TG_LATIN.findall(raw))
    words = re.findall(r"[A-Za-z]{3,}", raw)
    if en >= 3 and en > uz:
        return True
    if tg >= 2 and tg >= uz:
        return True
    if phonetic_noise(raw):
        return True
    return len(words) >= 12 and uz == 0


def guess_lang(text: str) -> str:
    raw = text or ""
    if _TAJIK_MARK.search(raw):
        return "tg"
    if _ARAB.search(raw):
        return "fa"
    if script_foreign(raw):
        return "ru"
    if len(_TG_LATIN.findall(raw)) >= 2 or phonetic_noise(raw):
        return "tg"
    uz = len(_UZ_WORD.findall(raw))
    en = len(_EN_WORD.findall(raw))
    if en >= 3 and en > uz:
        return "en"
    if needs_translation(raw):
        return "und"
    return "uz"


def derive_uz(translated: str, full: str) -> tuple[str, str]:
    """Sarlavha va xulosa faqat o‘zbekcha tarjimadan olinadi."""
    source = re.sub(r"[#*_`]+", " ", translated or "")
    source = " ".join(source.split())
    if not source or script_foreign(source) or needs_translation(source) or phonetic_noise(source):
        return "", ""
    return _clip_sentences(source, 2, 220), _clip_sentences(source, 3, 700)


def _has_place(text: str, keys: tuple[str, ...]) -> bool:
    low = (text or "").casefold()
    return any(key in low for key in keys)


def headline_conflicts(headline: str, body: str) -> bool:
    """Sarlavhadagi shahar matnda yo‘q bo‘lsa, sarlavha noto‘g‘ri."""
    for keys in _PLACES:
        if _has_place(headline, keys) and not _has_place(body, keys):
            return True
    return False


def uz_card(translated: str, full: str, headline: str, summary: str) -> dict[str, str]:
    title, brief = derive_uz(translated, full)
    head = headline or ""
    summ = summary or ""
    body = ((translated or "") + "\n" + (full or "")).strip()
    if title and (headline_conflicts(head, body) or (_TAJIK_MARK.search(head) and title)):
        head = title
    if brief and (headline_conflicts(summ, body) or (_TAJIK_MARK.search(summ) and brief)):
        summ = brief
    elif not summ and brief:
        summ = brief
    return {"title_uz": title, "summary_uz": brief or summ, "headline": head, "summary": summ}


def get_kb_metadata_context(question: str) -> dict:
    """Savolga mos real papka va hujjat statistikasi. Raqamlar faqat bazadan."""
    from datetime import datetime, timedelta, timezone

    from app import db

    local = timezone(timedelta(hours=5))
    today = datetime.now(local).date().isoformat()
    folders = db.list_folders()
    code, name, known = _detect_country(question, folders)
    rows = db.document_catalog()

    def local_day(stamp: str) -> str:
        raw = (stamp or "").strip()
        if not raw:
            return ""
        try:
            moment = datetime.fromisoformat(raw)
        except ValueError:
            return raw[:10]
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(local).date().isoformat()

    def names(items: list[dict]) -> list[str]:
        return [item["file_name"] for item in items if item["file_name"]]

    today_rows = [row for row in rows if local_day(row["created_at"]) == today]
    country_rows = [row for row in rows if code and row["country_code"] == code]
    country_today = [row for row in country_rows if local_day(row["created_at"]) == today]
    latest = []
    for row in rows[:8]:
        latest.append({
            "file": row["file_name"],
            "country_code": row["country_code"],
            "day": local_day(row["created_at"]),
        })
    return {
        "question": question,
        "today": today,
        "country_code": code,
        "country_name": name,
        "country_known": known,
        "country_today_count": len(country_today),
        "country_today_files": names(country_today),
        "country_total_count": len(country_rows),
        "country_total_files": names(country_rows),
        "today_total_count": len(today_rows),
        "today_files": names(today_rows),
        "documents_total": len(rows),
        "latest_files": latest,
        "folders": [
            {"code": str(folder.get("country_code") or ""), "name": str(folder.get("name") or "")}
            for folder in folders
        ],
    }


def inventory_text(country: str | None, when: str) -> str:
    """Router tanlagan davlat va vaqt bo‘yicha faqat bazadagi raqam va nomlar."""
    from datetime import datetime, timedelta, timezone

    from app import db

    local = timezone(timedelta(hours=5))
    today = datetime.now(local).date().isoformat()
    folders = db.list_folders()
    rows = db.document_catalog()

    def local_day(stamp: str) -> str:
        raw = (stamp or "").strip()
        if not raw:
            return ""
        try:
            moment = datetime.fromisoformat(raw)
        except ValueError:
            return raw[:10]
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(local).date().isoformat()

    code = (country or "").strip().upper()
    names = {str(folder.get("country_code") or "").upper(): str(folder.get("name") or "") for folder in folders}
    lines = ["Bugungi sana: " + today, "Bazadagi jami hujjatlar: " + str(len(rows)) + " ta."]
    today_rows = [row for row in rows if local_day(row["created_at"]) == today]
    lines.append("Bugun kelgan jami fayllar: " + str(len(today_rows)) + " ta.")
    if when == "today":
        shown = [row["file_name"] for row in today_rows[:12] if row["file_name"]]
        lines.append("Bugungi fayl nomlari: " + (", ".join(shown) or "yoʻq"))
    lines.append("Papkalar:")
    codes = [str(folder.get("country_code") or "").upper() for folder in folders if folder.get("country_code")]
    if code and code not in codes:
        codes.append(code)
    for item in codes:
        if code and item != code:
            continue
        group = [row for row in rows if row["country_code"] == item]
        group_today = [row for row in group if local_day(row["created_at"]) == today]
        label = names.get(item) or item or "nomaʼlum"
        sample = [row["file_name"] for row in (group_today if when == "today" else group)[:8] if row["file_name"]]
        lines.append(
            "- " + label + " (" + item + "): jami " + str(len(group)) + " ta, bugun "
            + str(len(group_today)) + " ta. Nomlar: " + (", ".join(sample) or "yoʻq")
        )
    return "\n".join(lines)


def route_question_with_llm(question: str, available_folders: list) -> dict:
    """Savolni meta, qidiruv yoki ikkalasiga ajratadi. JSON buzilsa xavfsiz fallback."""
    fallback = {"intent": "both", "country": None, "time": "all", "search_query": question}
    codes = []
    listed = []
    for folder in available_folders or []:
        if isinstance(folder, dict):
            code = str(folder.get("country_code") or folder.get("code") or "").strip().upper()
            name = str(folder.get("name") or code)
        else:
            code = str(folder or "").strip().upper()
            name = code
        if not code:
            continue
        codes.append(code)
        listed.append(code + " " + name)
    system = (
        "Sen savolni yo‘naltiruvchisan. Faqat bitta JSON qaytar, boshqa matn yozma. "
        "Kalitlar aynan shu: "
        '{"intent": "meta" | "search" | "both", "country": "AF" | "TJ" | null, "time": "today" | "all", "search_query": "..."}. '
        "Qoidalar: qaysi davlatdan, bugun nechta fayl kelgani yoki bazada nimalar borligi haqidagi savol intent=meta. "
        "Hujjat ichidagi aniq fakt yoki voqea intent=search. "
        "Ma’lum davlat yoki bugungi fayllar mazmuni intent=both. "
        "country faqat berilgan papka kodlaridan biri yoki null. time faqat today yoki all. "
        "search_query qidiruv uchun qisqa o‘zbekcha ibora."
    )
    user = "Papkalar: " + (", ".join(listed) or "yo‘q") + "\nSavol: " + question
    url = os.getenv("QWEN_URL", "").strip()
    model = os.getenv("QWEN_MODEL", "/models/qwen3.6-27b-instruct-Q4_K_M.gguf")
    if not url:
        return fallback
    try:
        response = httpx.post(
            url.rstrip("/") + "/v1/chat/completions",
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0.0,
                "max_tokens": 90,
                "chat_template_kwargs": {"enable_thinking": False},
            },
            timeout=httpx.Timeout(connect=3.0, read=40.0, write=20.0, pool=3.0),
        )
        body = response.json()
        raw = str(body["choices"][0]["message"]["content"] or "")
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        return fallback
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL)
    found = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    if not found:
        return fallback
    try:
        data = json.loads(found.group(0))
    except json.JSONDecodeError:
        return fallback
    intent = str(data.get("intent") or "").strip().lower()
    if intent not in {"meta", "search", "both"}:
        intent = "both"
    country = data.get("country")
    country = str(country).strip().upper() if isinstance(country, str) and country.strip() else None
    if country not in codes:
        country = None
    when = str(data.get("time") or "").strip().lower()
    if when not in {"today", "all"}:
        when = "all"
    query = str(data.get("search_query") or "").strip() or question
    return {"intent": intent, "country": country, "time": when, "search_query": query}
