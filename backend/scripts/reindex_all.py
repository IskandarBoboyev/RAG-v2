"""documents dagi hujjatlarni yagona indeks yo'li bilan qayta yozadi."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import db
from app.services.pipeline_track import _index


def main() -> int:
    db.init_db()
    with db._lock:
        conn = db.connect()
        try:
            rows = conn.execute(
                "SELECT id, file_name, file_path, country_code FROM documents ORDER BY id"
            ).fetchall()
        finally:
            conn.close()
    failed = 0
    for row in rows:
        path = Path(row["file_path"])
        if not path.is_file():
            print(row["id"], row["file_name"], "SKIP yo'q", path)
            continue
        status, _progress, detail, error, chunks = _index(path, {"doc_id": row["id"], "country_code": row["country_code"]})
        print(row["id"], row["file_name"], status, "chunks", chunks, detail or error)
        if status != "done":
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
