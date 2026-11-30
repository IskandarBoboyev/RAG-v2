"""A5000 dagi :8001 nusxasiga audit tuzatishlarini qo'shadi. Idempotent."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else "/home/admin1/lingvo/backend")


KNOWLEDGE_TAIL = r'''

def _fold_query(text: str) -> str:
    value = _fold(text)
    pairs = (
        ("ш", "sh"), ("ч", "ch"), ("ё", "yo"), ("ю", "yu"), ("я", "ya"),
        ("ў", "o"), ("ӯ", "u"), ("ғ", "g"), ("қ", "q"), ("ҳ", "h"), ("ҷ", "j"), ("ӣ", "i"),
        ("ж", "j"), ("ц", "ts"), ("э", "e"),
        ("а", "a"), ("б", "b"), ("в", "v"), ("г", "g"), ("д", "d"), ("е", "e"), ("з", "z"),
        ("и", "i"), ("й", "y"), ("к", "k"), ("л", "l"), ("м", "m"), ("н", "n"), ("о", "o"),
        ("п", "p"), ("р", "r"), ("с", "s"), ("т", "t"), ("у", "u"), ("ф", "f"), ("х", "x"), ("ы", "i"),
    )
    for src, dst in pairs:
        value = value.replace(src, dst)
    return value


_LATIN_NAME = {
    "UZ": "Oʻzbekiston", "KZ": "Qozogʻiston", "KG": "Qirgʻiziston",
    "TJ": "Tojikiston", "TM": "Turkmaniston", "AF": "Afgʻoniston",
}
_CYR_NAME = {
    "UZ": "Ўзбекистон", "KZ": "Қозоғистон", "KG": "Қирғизистон",
    "TJ": "Тожикистон", "TM": "Туркманистон", "AF": "Афғонистон",
}
_EXTRA_ALIASES = (
    ("tojiiston", "TJ"), ("tojiston", "TJ"), ("qirgiston", "KG"), ("kirgiziston", "KG"),
    ("qozoqiston", "KZ"), ("turkmeniston", "TM"), ("afganiston", "AF"), ("uzbekiston", "UZ"),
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
    folded = _fold_query(question)
    found = []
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


def empty_country_text(code: str) -> str:
    name = _CYR_NAME.get((code or "").upper(), code or "")
    return name + " бўйича ҳозирча базада ҳужжат мавжуд эмас."


def _clip_sentences(text: str, count: int, limit: int) -> str:
    clean = " ".join((text or "").split())
    parts = [part.strip() for part in re.split(r"(?<=[.!?])\s+", clean) if part.strip()]
    chosen = " ".join(parts[:count]) if parts else clean
    if len(chosen) > limit:
        chosen = chosen[:limit].rsplit(" ", 1)[0].strip()
    return chosen.strip()


def derive_uz(translated: str, full: str) -> tuple[str, str]:
    source = (translated or "").strip()
    if not source:
        raw = (full or "").strip()
        if raw and not _TAJIK_MARK.search(raw):
            source = raw
    if not source:
        return "", ""
    return _clip_sentences(source, 2, 220), _clip_sentences(source, 3, 700)


def _has_place(text: str, keys: tuple[str, ...]) -> bool:
    low = (text or "").casefold()
    return any(key in low for key in keys)


def headline_conflicts(headline: str, body: str) -> bool:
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
'''


DB_HELPERS = r'''

def _cell(row, key: str) -> str:
    return (row[key] or "") if key in row.keys() else ""


def _uz_view(row):
    from app.services.knowledge import derive_uz

    title = _cell(row, "title_uz").strip()
    summary = _cell(row, "summary_uz").strip()
    if title and summary:
        return title, summary
    derived_title, derived_summary = derive_uz(_cell(row, "translated_text"), _cell(row, "full_text"))
    return title or derived_title, summary or derived_summary


def refresh_uz_card(document_id: int) -> None:
    from app.services.knowledge import uz_card

    current = document_record(document_id)
    if current is None:
        return
    card = uz_card(current["translated_text"], current["full_text"], current["headline"], current["summary"])
    with _lock:
        conn = connect()
        try:
            conn.execute(
                """
                UPDATE documents
                SET title_uz = ?, summary_uz = ?, headline = ?, summary = ?
                WHERE id = ?
                """,
                (card["title_uz"][:240], card["summary_uz"][:1200], card["headline"][:240], card["summary"][:1200], document_id),
            )
            conn.commit()
        finally:
            conn.close()


def count_by_country(code: str) -> int:
    wanted = (code or "").strip().upper()
    if not wanted:
        return 0
    with _lock:
        conn = connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM documents WHERE UPPER(COALESCE(country_code, '')) = ?",
                (wanted,),
            ).fetchone()
        finally:
            conn.close()
    return int(row["n"] if row else 0)


def country_hits(code: str, limit: int = 8) -> list:
    from app.services.knowledge import _TAJIK_MARK, derive_uz

    wanted = (code or "").strip().upper()
    cap = max(1, min(12, int(limit or 8)))
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(
                """
                SELECT id, file_name, country_code, headline, summary, full_text, translated_text, title_uz, summary_uz
                FROM documents
                WHERE UPPER(COALESCE(country_code, '')) = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (wanted, cap),
            ).fetchall()
        finally:
            conn.close()
    hits = []
    for row in rows:
        title, brief = _uz_view(row)
        translated = _cell(row, "translated_text").strip()
        full = _cell(row, "full_text").strip()
        if not title and not brief:
            title, brief = derive_uz(translated, full)
        text = " ".join((brief or title or translated or "").split())
        if not text and full and not _TAJIK_MARK.search(full):
            text = " ".join(full.split())
        if not text:
            continue
        hits.append({
            "score": 0.8,
            "payload": {
                "document_id": int(row["id"]),
                "file_name": row["file_name"] or "",
                "country_code": wanted,
                "text": text[:850],
            },
        })
    return hits
'''


def patch_knowledge(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    if "def asked_country(" in text:
        print("knowledge: bor")
        return
    if "import re\n" not in text and "\nimport re\n" not in text:
        raise SystemExit("knowledge: re import yo'q")
    path.write_text(text.rstrip() + "\n" + KNOWLEDGE_TAIL, encoding="utf-8")
    print("knowledge: qo'shildi")


def patch_db(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    if 'documents", "title_uz"' not in text:
        needle = '_ensure_column(conn, "documents", "translated_text", "TEXT DEFAULT \'\'")'
        if needle not in text:
            raise SystemExit("db: translated_text ustuni topilmadi")
        text = text.replace(
            needle,
            needle + '\n            _ensure_column(conn, "documents", "title_uz", "TEXT DEFAULT \'\'")\n            _ensure_column(conn, "documents", "summary_uz", "TEXT DEFAULT \'\'")',
            1,
        )
    if "def refresh_uz_card(" not in text:
        marker = "def document_record("
        if marker not in text:
            raise SystemExit("db: document_record yo'q")
        text = text.replace(marker, DB_HELPERS + "\n\ndef document_record(", 1)
    text = text.replace(
        '"translated_text": row["translated_text"] or "",\n        "analyst_note"',
        '"translated_text": row["translated_text"] or "",\n        "title_uz": _uz_view(row)[0],\n        "summary_uz": _uz_view(row)[1],\n        "analyst_note"',
        1,
    ) if '"title_uz": _uz_view(row)[0]' not in text else text
    if "refresh_uz_card(document_id)\n    updated = document_record" not in text:
        text = text.replace(
            "    updated = document_record(document_id)\n    if updated is None:\n        return None\n    updated[\"text_changed\"] = changed",
            "    refresh_uz_card(document_id)\n    updated = document_record(document_id)\n    if updated is None:\n        return None\n    updated[\"text_changed\"] = changed",
            1,
        )
    if "refresh_uz_card(document_id)\n\n\ndef set_analyst_important" not in text and "def set_translated_text(" in text:
        old = '''def set_translated_text(document_id: int, text: str) -> None:
    with _lock:
        conn = connect()
        try:
            conn.execute(
                "UPDATE documents SET translated_text = ? WHERE id = ?",
                (text[:20000], document_id),
            )
            conn.commit()
        finally:
            conn.close()
'''
        new = old + "    refresh_uz_card(document_id)\n"
        if old not in text:
            raise SystemExit("db: set_translated_text bloki boshqacha")
        text = text.replace(old, new, 1)
    old_path = '''            conn.commit()
        finally:
            conn.close()


def set_analyst_reviewed'''
    new_path = '''            conn.commit()
            ids = [int(row["id"]) for row in conn.execute(
                "SELECT id FROM documents WHERE file_path = ? OR file_path = ?",
                (target, resolved),
            ).fetchall()]
        finally:
            conn.close()
    for number in ids:
        refresh_uz_card(number)


def set_analyst_reviewed'''
    # path funksiyasi keyingi set_analyst_reviewed dan oldin turadi; faqat eski nusxada qo'shiladi
    if "for number in ids:\n        refresh_uz_card(number)" not in text and "def set_translated_text_by_path" in text:
        marker = "def set_translated_text_by_path"
        chunk = text.split(marker, 1)[1].split("def set_analyst_reviewed", 1)[0]
        if "refresh_uz_card" not in chunk and "conn.commit()\n        finally:\n            conn.close()\n" in chunk:
            text = text.replace(
                marker + chunk,
                marker + chunk.replace(
                    "            conn.commit()\n        finally:\n            conn.close()\n",
                    "            conn.commit()\n            ids = [int(row[\"id\"]) for row in conn.execute(\n                \"SELECT id FROM documents WHERE file_path = ? OR file_path = ?\",\n                (target, resolved),\n            ).fetchall()]\n        finally:\n            conn.close()\n    for number in ids:\n        refresh_uz_card(number)\n",
                    1,
                ),
                1,
            )
    if '"title_uz": title_uz' not in text:
        old_head = '''            "head": row["headline"] or row["file_name"],
            "headline": row["headline"] or "",
            "summary": row["summary"] or "",'''
        new_head = '''            "head": title_uz or row["headline"] or row["file_name"],
            "headline": row["headline"] or "",
            "title_uz": title_uz,
            "summary_uz": summary_uz,
            "summary": summary_uz or row["summary"] or "",
            "translated_text": row["translated_text"] or "",'''
        if old_head not in text:
            raise SystemExit("db: feed head bloki boshqacha")
        text = text.replace(
            "        label = CLASS_LABEL.get(row[\"classification\"], row[\"classification\"])\n        job_status = row[\"job_status\"] or \"\"\n        items.append({",
            "        label = CLASS_LABEL.get(row[\"classification\"], row[\"classification\"])\n        job_status = row[\"job_status\"] or \"\"\n        title_uz, summary_uz = _uz_view(row)\n        items.append({",
            1,
        )
        text = text.replace(old_head, new_head, 1)
        text = text.replace('"sum": row["summary"] or label,', '"sum": summary_uz or row["summary"] or label,', 1)
    if "d.title_uz" not in text:
        text = text.replace(
            "SELECT d.id, d.file_name, d.headline, d.country_code, d.category, d.created_at,\n                       d.rag_indexed, d.ai_important, d.analyst_important, d.analyst_reviewed,",
            "SELECT d.id, d.file_name, d.headline, d.summary, d.country_code, d.category, d.created_at,\n                       d.full_text, d.translated_text, d.title_uz, d.summary_uz,\n                       d.rag_indexed, d.ai_important, d.analyst_important, d.analyst_reviewed,",
            1,
        )
    if '"title_uz": title_uz' not in text.split("recent_signals")[-1] and "title_uz, summary_uz = _uz_view(row)\n        shown" not in text:
        old_sig = '''        signals.append({
            "id": int(row["id"]),
            "file_name": row["file_name"] or "",
            "headline": row["headline"] or row["file_name"] or "",'''
        new_sig = '''        title_uz, summary_uz = _uz_view(row)
        shown = title_uz or summary_uz or row["headline"] or row["file_name"] or ""
        signals.append({
            "id": int(row["id"]),
            "file_name": row["file_name"] or "",
            "headline": shown,
            "title_uz": title_uz,
            "summary_uz": summary_uz,
            "translated_text": (row["translated_text"] or "")[:700],'''
        if old_sig not in text:
            raise SystemExit("db: signal bloki boshqacha")
        text = text.replace(old_sig, new_sig, 1)
    if "refresh_uz_card(document_id)" not in text.split("def save_digest")[1].split("def set_analyst_important")[0]:
        text = text.replace(
            "(headline[:240], summary[:1200], category[:40], full_text[:20000], 1 if important else 0, document_id),\n            )\n            conn.commit()\n        finally:\n            conn.close()\n",
            "(headline[:240], summary[:1200], category[:40], full_text[:20000], 1 if important else 0, document_id),\n            )\n            conn.commit()\n        finally:\n            conn.close()\n    refresh_uz_card(document_id)\n",
            1,
        )
    path.write_text(text, encoding="utf-8")
    print("db: yangilandi")


GATE = '''
    from app.services.knowledge import asked_country, empty_country_text
    country_ask = asked_country(query)
    if country_ask["code"] and not chosen:
        count = await asyncio.to_thread(db.count_by_country, country_ask["code"])
        if count == 0:
            paragraphs = [[empty_country_text(country_ask["code"])]]
            if voice:
                async def _no_ideas():
                    return []
                return paragraphs, {}, True, {"task": asyncio.create_task(_no_ideas()), "fallback": lambda: [], "allow_report": False}
            return paragraphs, {}, True, []
'''


def patch_main(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    if "country_ask = asked_country" not in text:
        anchor = "    folders = await asyncio.to_thread(db.list_folders)\n"
        if anchor not in text:
            raise SystemExit("main: folders anchor yo'q")
        text = text.replace(anchor, anchor + GATE, 1)
        text = text.replace(
            "    intent = route[\"intent\"]\n    country = route[\"country\"]\n    when = route[\"time\"]\n",
            "    intent = route[\"intent\"]\n    country = country_ask[\"code\"] or route[\"country\"]\n    when = route[\"time\"]\n"
            "    if country_ask[\"bare\"] and country_ask[\"code\"] and not chosen:\n"
            "        intent = \"search\"\n"
            "        route = dict(route)\n"
            "        route[\"intent\"] = \"search\"\n"
            "        route[\"country\"] = country_ask[\"code\"]\n"
            "        route[\"search_query\"] = country_ask[\"latin\"] + \" bo‘yicha qisqa tahliliy xulosa\"\n",
            1,
        )
        old_miss = '''            if not hits and intent == "search":
                blocks.append(await asyncio.to_thread(inventory_text, country, when))
'''
        new_miss = '''            if not hits and intent == "search" and not (country_ask["bare"] and country_ask["code"]):
                blocks.append(await asyncio.to_thread(inventory_text, country, when))
    if country_ask["bare"] and country_ask["code"] and not sources and not chosen:
        extra = await asyncio.to_thread(db.country_hits, country_ask["code"])
        if extra:
            names = await asyncio.to_thread(db.document_ids_by_filename)
            chunk_text, sources = _chunk_facts(extra, names)
            blocks = [block for block in blocks if "Mos parcha" not in block]
            blocks.append(chunk_text)
            hits = extra
'''
        if old_miss not in text:
            raise SystemExit("main: search miss bloki boshqacha")
        text = text.replace(old_miss, new_miss, 1)
    old_inv = '''def _inventory_answer(facts: str) -> str:
    import re
    rows = []
    for line in facts.splitlines():
        match = re.match(r"^- (.+?) \\([A-Z]+\\): jami (\\d+) ta", line.strip())
        if match and int(match.group(2)) > 0:
            rows.append(match.group(1) + " — " + match.group(2) + " ta")
    if rows:
        return "Maʼlumot bor: " + "; ".join(rows) + "."
    return _plain_facts(facts)
'''
    new_inv = '''def _inventory_answer(facts: str, only: str = "") -> str:
    import re
    from app.services.knowledge import empty_country_text
    rows = []
    wanted = (only or "").strip().upper()
    for line in facts.splitlines():
        match = re.match(r"^- (.+?) \\(([A-Z]+)\\): jami (\\d+) ta", line.strip())
        if not match:
            continue
        label, code, count = match.group(1), match.group(2), int(match.group(3))
        if wanted and code != wanted:
            continue
        if count <= 0:
            if wanted and code == wanted:
                return empty_country_text(code)
            continue
        rows.append(label + " — " + str(count) + " ta")
    if wanted and not rows:
        return empty_country_text(wanted)
    if rows:
        return "Maʼlumot bor: " + "; ".join(rows) + "."
    return _plain_facts(facts)
'''
    if "def _inventory_answer(facts: str, only: str = \"\")" not in text and "def _inventory_answer(" in text:
        if old_inv not in text:
            raise SystemExit("main: _inventory_answer bloki boshqacha")
        text = text.replace(old_inv, new_inv, 1)
        text = text.replace("_inventory_answer(facts)", "_inventory_answer(facts, country or \"\")", 1)
    path.write_text(text, encoding="utf-8")
    print("main: yangilandi")


def patch_pipeline(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    if "def _refusal(" not in text:
        old = '''def _body_text(path: Path) -> str:
    translated = _side_text(path, ".translation.txt")
    if translated:
        return translated
'''
        new = '''def _refusal(text: str) -> bool:
    folded = (text or "").casefold()
    return "aniq tarjima qilish imkonsiz" in folded or "matnni toʻgʻri yozilgan" in folded or "matnni to'g'ri yozilgan" in folded


def _body_text(path: Path) -> str:
    translated = _side_text(path, ".translation.txt")
    if translated and not _refusal(translated):
        return translated
'''
        if old not in text:
            raise SystemExit("pipeline: _body_text boshqacha")
        text = text.replace(old, new, 1)
    if "Tarjima modeli matnni qabul qilmadi" not in text:
        old = '''    if not text:
        return "waiting_server", 0, "", "S1 Gemma javob bermadi" + (" · " + err if err else ""), None
    _side(path, ".translation.txt").write_text(text, encoding="utf-8")
'''
        new = '''    if not text:
        return "waiting_server", 0, "", "S1 Gemma javob bermadi" + (" · " + err if err else ""), None
    if _refusal(text):
        return "failed", 0, "", "Tarjima modeli matnni qabul qilmadi", None
    _side(path, ".translation.txt").write_text(text, encoding="utf-8")
'''
        if old not in text:
            raise SystemExit("pipeline: translate tugashi boshqacha")
        text = text.replace(old, new, 1)
    path.write_text(text, encoding="utf-8")
    print("pipeline: yangilandi")


def main() -> None:
    patch_knowledge(ROOT / "app/services/knowledge.py")
    patch_db(ROOT / "app/db.py")
    patch_main(ROOT / "app/main.py")
    patch_pipeline(ROOT / "app/services/pipeline_track.py")
    print("tayyor")


if __name__ == "__main__":
    main()
