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


def search(query: str, scope: str = "all", files: list[str] | None = None, limit: int = 5) -> tuple[list[dict] | None, list[dict], str]:
    """Asosiy top-5 (score >= 0.45) va qo‘shni bo‘laklar. Xato bo‘lsa (None, [], sabab)."""
    from app.services.answer_clean import dedupe_hits

    vectors, err = embed_texts([query], "query")
    if err or not vectors:
        return None, [], err or "embeddings yoʻq"
    fetch = max(10, limit)
    body: dict = {"vector": vectors[0], "limit": fetch, "score_threshold": 0.30, "with_payload": True}
    chosen = [name for name in (files or []) if name]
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
        return None, [], exc.__class__.__name__
    if response.status_code != 200:
        return None, [], _detail(response)
    payload = response.json()
    hits = payload.get("result") if isinstance(payload, dict) else None
    if not isinstance(hits, list):
        return None, [], "qidiruv javobi yoʻq"
    raw = [hit for hit in hits if isinstance(hit, dict) and _in_files(hit, chosen)]
    file_only = []
    if chosen and not raw:
        file_only = _chunks_for_files(chosen)
    primary_pool = [hit for hit in raw if float(hit.get("score") or 0) >= 0.45]
    ranked = dedupe_hits(_rerank(query, _by_score(primary_pool)))[:5]
    used = {id(hit) for hit in ranked}
    used_text = {str((hit.get("payload") or {}).get("text") or "")[:160] for hit in ranked}
    neighbors = []
    for hit in sorted(raw, key=lambda item: float(item.get("score") or 0), reverse=True):
        score = float(hit.get("score") or 0)
        text = str((hit.get("payload") or {}).get("text") or "")[:160]
        if score < 0.30 or hit in ranked or id(hit) in used or text in used_text:
            continue
        neighbors.append(hit)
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
