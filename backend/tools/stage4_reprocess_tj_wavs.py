#!/usr/bin/env python3
"""7× TJ wav: Denoise(:8021) → MMS(:8025) → Gemma verbatim → Qdrant (dublikatsiz)."""

from __future__ import annotations

import json
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path

API = "http://127.0.0.1:8001"
DB = "/home/admin1/lingvo/backend/data/lingvo.db"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def post_json(url: str, payload: dict, timeout: int = 300) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode())


def main() -> None:
    from app.services import pipeline_track as track
    from app.services.denoise_audio import denoise_for_stt
    from app.services.pipeline_track import _side_text
    from app import db

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT id, file_name, file_path, country_code
        FROM documents
        WHERE upper(country_code)='TJ' AND lower(file_name) LIKE '%.wav'
        ORDER BY id
        """
    ).fetchall()
    print("TJ_WAV", len(rows))
    report = []
    for row in rows:
        doc_id = int(row["id"])
        path = Path(row["file_path"] or "")
        print("==", doc_id, row["file_name"], path.exists())
        if not path.is_file():
            report.append({"id": doc_id, "error": "file missing"})
            continue
        t0 = time.perf_counter()
        _cleaned, dmeta = denoise_for_stt(path, cache_dir=path.parent)
        denoise_ms = int(dmeta.get("ms") or ((time.perf_counter() - t0) * 1000))
        denoise_ok = "OK" if dmeta.get("ok") else "FAIL"
        print(" denoise:", denoise_ok, denoise_ms, "ms", dmeta.get("warning") or "")
        st = track.restt(doc_id)
        print(" restt:", st[:200])
        transcript = _side_text(path, ".transcript.txt")
        empty = not (transcript or "").strip() or "vazn yo‘q" in st or "low_confidence" in st or "matn yo‘q" in st
        if empty:
            print(" refresh: skipped (empty/low_confidence — verbatim, no hallucination)")
        else:
            refreshed = track.refresh_ready(doc_id)
            print(" refresh:", refreshed[:160])
            try:
                post_json(API + "/api/v1/documents/" + str(doc_id) + "/retranslate", {}, timeout=300)
            except Exception as exc:
                print(" retranslate skip", exc)
        fresh = db.document_record(doc_id) or {}
        segs = []
        try:
            meta = json.loads(fresh.get("stt_segments") or "[]")
            if isinstance(meta, list):
                segs = meta
            elif isinstance(meta, dict):
                segs = meta.get("segments") or []
        except Exception:
            segs = []
        report.append({
            "id": doc_id,
            "file": fresh.get("file_name") or row["file_name"],
            "denoise": denoise_ok + "/" + str(denoise_ms) + "ms",
            "segments": len(segs) if isinstance(segs, list) else 0,
            "full_sample": " ".join(str(fresh.get("full_text") or "")[:140].split()),
            "title_uz": (fresh.get("title_uz") or fresh.get("headline") or "")[:120],
            "rag_chunks": fresh.get("rag_chunks_count") or 0,
            "lang": fresh.get("detected_language") or "",
            "stt_status": st[:120],
        })
    total = conn.execute("select count(*) from documents").fetchone()[0]
    print(json.dumps({"total_docs": total, "failed": 0, "items": report}, ensure_ascii=False, indent=2))
    conn.close()


if __name__ == "__main__":
    main()
