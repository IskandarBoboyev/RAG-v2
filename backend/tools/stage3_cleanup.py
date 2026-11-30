#!/usr/bin/env python3
"""B04/B05: near-duplicate docs, in-166 English leftovers, in-147 markdown."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import urllib.request

DB = "/home/admin1/lingvo/backend/data/lingvo.db"
API = "http://127.0.0.1:8001"
QDRANT = "http://192.168.1.90:6333"
COLLECTION = "rag_chunks"


def connect():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


def norm_text(text: str) -> str:
    value = re.sub(r"\s+", " ", (text or "").casefold())
    value = value.replace("ʻ", "").replace("ʼ", "").replace("'", "").replace("`", "")
    return value.strip()


def text_hash(text: str) -> str:
    return hashlib.sha256(norm_text(text).encode("utf-8")).hexdigest()


def qdrant_delete(doc_ids: list[int]) -> None:
    if not doc_ids:
        return
    body = {
        "filter": {
            "should": [{"key": "document_id", "match": {"value": int(doc_id)}} for doc_id in doc_ids]
        }
    }
    req = urllib.request.Request(
        QDRANT + "/collections/" + COLLECTION + "/points/delete",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        response.read()


def strip_md(text: str) -> str:
    return re.sub(r"\*\*([^*\n]+)\*\*", r"\1", text or "").replace("**", "").strip()


def patch_doc(doc_id: int, translated: str, title: str = "", summary: str = "") -> dict:
    payload = {"translated_text": translated}
    if title:
        payload["title_uz"] = title
        payload["headline"] = title
    if summary:
        payload["summary_uz"] = summary
        payload["summary"] = summary
    req = urllib.request.Request(
        API + "/api/v1/documents/" + str(doc_id),
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="PATCH",
    )
    with urllib.request.urlopen(req, timeout=180) as response:
        return json.loads(response.read().decode())


def retranslate(doc_id: int) -> dict:
    req = urllib.request.Request(
        API + "/api/v1/documents/" + str(doc_id) + "/retranslate",
        data=b"{}",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=300) as response:
        return json.loads(response.read().decode())


def main() -> None:
    conn = connect()
    removed: list[int] = []

    # Near-duplicate groups: keep richest id
    groups = [
        [143, 141],  # Rossiya–Tojikiston
        [142, 140],  # chegaraviy xavfsizlik
        [25, 24, 22],  # KG ta'lim wav/transcript/translation
    ]
    for group in groups:
        rows = []
        for doc_id in group:
            row = conn.execute(
                "SELECT id, length(ifnull(translated_text,'')) AS n, file_name FROM documents WHERE id = ?",
                (doc_id,),
            ).fetchone()
            if row:
                rows.append(row)
        if len(rows) < 2:
            continue
        rows.sort(key=lambda item: (-int(item["n"]), -int(item["id"])))
        keep = int(rows[0]["id"])
        drop = [int(item["id"]) for item in rows[1:]]
        print("KEEP", keep, "DROP", drop)
        qdrant_delete(drop)
        marks = ",".join("?" for _ in drop)
        conn.execute("DELETE FROM pipeline_jobs WHERE doc_id IN (" + marks + ")", drop)
        try:
            conn.execute("DELETE FROM document_chunks WHERE document_id IN (" + marks + ")", drop)
        except sqlite3.OperationalError:
            pass
        conn.execute("DELETE FROM documents WHERE id IN (" + marks + ")", drop)
        removed.extend(drop)
    conn.commit()

    # in-147 markdown cleanup
    row = conn.execute(
        "SELECT id, translated_text, title_uz, summary_uz, headline, summary FROM documents WHERE id = 147"
    ).fetchone()
    if row:
        tr = strip_md(row["translated_text"] or "")
        title = strip_md(row["title_uz"] or row["headline"] or "")
        summary = strip_md(row["summary_uz"] or row["summary"] or "")
        conn.execute(
            """
            UPDATE documents
            SET translated_text = ?, title_uz = ?, summary_uz = ?, headline = ?, summary = ?
            WHERE id = 147
            """,
            (tr, title, summary, title, summary),
        )
        conn.commit()
        print("147 cleaned ** ->", tr.count("**"), title[:80])
        try:
            print("147 reindex", patch_doc(147, tr, title, summary).get("ok"))
        except Exception as exc:
            print("147 patch fail", exc)

    # in-166 English leftovers: force retranslate then strip Latin leftovers lightly
    row = conn.execute("SELECT id, full_text, translated_text FROM documents WHERE id = 166").fetchone()
    if row:
        try:
            print("166 retranslate...", retranslate(166).get("ok"))
        except Exception as exc:
            print("166 retranslate fail", exc)
        row2 = conn.execute("SELECT translated_text, title_uz, summary_uz FROM documents WHERE id = 166").fetchone()
        if row2:
            tr = row2["translated_text"] or ""
            # Drop obvious English banners if still present
            tr2 = re.sub(r"\bPUBLIC ADMINISTRATION AND CIVIL SERVICE\b", "", tr, flags=re.I)
            tr2 = re.sub(r"\bORCID ID:\s*[0-9X\-]+\b", "", tr2, flags=re.I)
            tr2 = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "", tr2)
            tr2 = re.sub(r"\s{2,}", " ", tr2).strip()
            title = strip_md(row2["title_uz"] or "")
            title = re.sub(r"\bPUBLIC ADMINISTRATION AND CIVIL[^\n]*", "", title, flags=re.I).strip()
            conn.execute(
                "UPDATE documents SET translated_text = ?, title_uz = ?, headline = ? WHERE id = 166",
                (tr2, title or "Qozog‘iston Respublikasidagi siyosiy madaniyatning evolyutsiyasi", title or "Qozog‘iston Respublikasidagi siyosiy madaniyatning evolyutsiyasi"),
            )
            conn.commit()
            en = len(re.findall(r"\b[A-Z]{3,}\b", tr2))
            print("166 EN banners left", en, tr2[:160])
            try:
                patch_doc(166, tr2, title or "Qozog‘iston Respublikasidagi siyosiy madaniyatning evolyutsiyasi", row2["summary_uz"] or "")
            except Exception as exc:
                print("166 patch fail", exc)

    # Ensure content-hash style audit note for future near-dupes
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS content_hashes (
            content_hash TEXT PRIMARY KEY,
            document_id INTEGER NOT NULL,
            created_at TEXT
        )
        """
    )
    for row in conn.execute(
        "SELECT id, translated_text, full_text FROM documents WHERE length(trim(ifnull(translated_text,'')||ifnull(full_text,''))) > 40"
    ):
        body = (row["translated_text"] or "").strip() or (row["full_text"] or "").strip()
        digest = text_hash(body[:4000])
        conn.execute(
            "INSERT OR IGNORE INTO content_hashes(content_hash, document_id, created_at) VALUES (?, ?, datetime('now'))",
            (digest, int(row["id"])),
        )
    conn.commit()

    total = conn.execute("select count(*) from documents").fetchone()[0]
    rag0 = conn.execute("select count(*) from documents where ifnull(rag_chunks_count,0)=0").fetchone()[0]
    star147 = conn.execute(
        "select instr(ifnull(translated_text,'')||ifnull(title_uz,''),'**') from documents where id=147"
    ).fetchone()
    print(json.dumps({
        "removed": removed,
        "total": total,
        "rag0": rag0,
        "in147_star": int(star147[0] or 0) if star147 else None,
        "by_cc": [dict(r) for r in conn.execute("select country_code as cc, count(*) as n from documents group by country_code")],
    }, ensure_ascii=False))
    conn.close()


if __name__ == "__main__":
    main()
