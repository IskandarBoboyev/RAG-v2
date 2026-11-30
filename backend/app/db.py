"""SQLite: davlat papkalari, hujjat xeshlari va audit."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import COUNTRIES, DEFAULT_CLASSIFICATION, db_path, default_folder

_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _lock:
        conn = connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS country_folders (
                    country_code TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    folder_path TEXT NOT NULL,
                    auto_enabled INTEGER NOT NULL DEFAULT 1,
                    default_classification TEXT NOT NULL DEFAULT 'xizmat_uchun',
                    last_scan_at TEXT,
                    last_file_name TEXT,
                    files_count INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_name TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    file_hash TEXT NOT NULL,
                    country_code TEXT NOT NULL,
                    classification TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_documents_file_hash ON documents(file_hash);
                CREATE TABLE IF NOT EXISTS document_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    document_id INTEGER NOT NULL,
                    position INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    country_code TEXT NOT NULL,
                    classification TEXT NOT NULL,
                    topic TEXT
                );
                CREATE TABLE IF NOT EXISTS ingest_batches (
                    id TEXT PRIMARY KEY,
                    total INTEGER NOT NULL,
                    done INTEGER NOT NULL DEFAULT 0,
                    failed INTEGER NOT NULL DEFAULT 0,
                    skipped INTEGER NOT NULL DEFAULT 0,
                    current_file TEXT,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    at TEXT NOT NULL,
                    action TEXT NOT NULL,
                    country_code TEXT,
                    file_name TEXT,
                    detail TEXT
                );
                CREATE TABLE IF NOT EXISTS pipeline_jobs (
                    doc_id INTEGER PRIMARY KEY,
                    filename TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    file_type TEXT NOT NULL,
                    country_code TEXT NOT NULL,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL,
                    overall_pct INTEGER NOT NULL DEFAULT 0,
                    file_hash TEXT NOT NULL,
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS pipeline_stages (
                    doc_id INTEGER NOT NULL,
                    stage_id TEXT NOT NULL,
                    position INTEGER NOT NULL,
                    label TEXT NOT NULL,
                    target_server TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress_pct INTEGER NOT NULL DEFAULT 0,
                    started_at TEXT,
                    finished_at TEXT,
                    duration_ms INTEGER,
                    detail TEXT,
                    error TEXT,
                    PRIMARY KEY (doc_id, stage_id)
                );
                CREATE TABLE IF NOT EXISTS chat_sessions (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    pinned_file TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    text TEXT NOT NULL DEFAULT '',
                    sources_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON chat_messages(session_id, id);
                CREATE TABLE IF NOT EXISTS saved_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT,
                    template TEXT,
                    country_code TEXT,
                    period TEXT,
                    content_md TEXT,
                    content_html TEXT,
                    doc_count INTEGER DEFAULT 0,
                    created_at TEXT
                );
                CREATE TABLE IF NOT EXISTS glossary_terms (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_term TEXT NOT NULL,
                    target_term TEXT NOT NULL,
                    lang_pair TEXT DEFAULT 'uz-ru',
                    domain TEXT DEFAULT 'Umumiy',
                    status TEXT DEFAULT 'approved',
                    created_at TEXT
                );
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE,
                    full_name TEXT,
                    role TEXT,
                    active INTEGER DEFAULT 1,
                    last_seen TEXT,
                    created_at TEXT
                );
                CREATE TABLE IF NOT EXISTS role_permissions (
                    role TEXT NOT NULL,
                    capability TEXT NOT NULL,
                    allowed INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (role, capability)
                );
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT
                );
                """
            )
            _ensure_column(conn, "country_folders", "last_error", "TEXT")
            _ensure_column(conn, "country_folders", "last_result_json", "TEXT")
            _ensure_column(conn, "documents", "topic", "TEXT")
            _ensure_column(conn, "documents", "headline", "TEXT")
            _ensure_column(conn, "documents", "summary", "TEXT")
            _ensure_column(conn, "documents", "category", "TEXT")
            _ensure_column(conn, "documents", "full_text", "TEXT")
            _ensure_column(conn, "documents", "rag_indexed", "INTEGER NOT NULL DEFAULT 0")
            _ensure_column(conn, "documents", "rag_chunks_count", "INTEGER NOT NULL DEFAULT 0")
            _ensure_column(conn, "documents", "ai_important", "INTEGER DEFAULT 0")
            _ensure_column(conn, "documents", "analyst_important", "INTEGER DEFAULT 0")
            _ensure_column(conn, "documents", "analyst_reviewed", "INTEGER DEFAULT 0")
            _ensure_column(conn, "documents", "translation_edited", "INTEGER DEFAULT 0")
            _ensure_column(conn, "documents", "translated_text", "TEXT DEFAULT ''")
            _ensure_column(conn, "documents", "title_uz", "TEXT DEFAULT ''")
            _ensure_column(conn, "documents", "summary_uz", "TEXT DEFAULT ''")
            _ensure_column(conn, "documents", "analyst_note", "TEXT DEFAULT ''")
            _ensure_column(conn, "documents", "detected_language", "TEXT DEFAULT ''")
            _ensure_column(conn, "documents", "stt_segments", "TEXT DEFAULT ''")
            _ensure_column(conn, "chat_messages", "suggestions_json", "TEXT DEFAULT '[]'")
            _ensure_column(conn, "chat_messages", "meta_json", "TEXT DEFAULT '{}'")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS content_hashes (
                    content_hash TEXT PRIMARY KEY,
                    document_id INTEGER NOT NULL,
                    created_at TEXT
                )
                """
            )
            conn.commit()
        finally:
            conn.close()
    seed_folders()
    seed_users()
    seed_roles()
    seed_settings()


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    found = {row[1] for row in conn.execute("PRAGMA table_info(" + table + ")")}
    if column not in found:
        conn.execute("ALTER TABLE " + table + " ADD COLUMN " + column + " " + ddl)


def seed_folders() -> None:
    with _lock:
        conn = connect()
        try:
            for code, name in COUNTRIES:
                conn.execute(
                    """
                    INSERT INTO country_folders
                        (country_code, name, folder_path, auto_enabled, default_classification, files_count)
                    VALUES (?, ?, ?, 1, ?, 0)
                    ON CONFLICT(country_code) DO NOTHING
                    """,
                    (code, name, default_folder(code), DEFAULT_CLASSIFICATION),
                )
            conn.commit()
        finally:
            conn.close()


def _path_exists(path: str) -> bool:
    from app.services.remote_fs import exists_dir
    return exists_dir(path)


def _supported_count(path: str) -> int:
    from app.config import WATCH_EXTENSIONS
    from app.services.remote_fs import is_remote, list_files
    if is_remote(path):
        try:
            return sum(1 for item in list_files(path) if Path(item["name"]).suffix.lower() in WATCH_EXTENSIONS)
        except Exception:
            return 0
    root = Path(path)
    if not root.is_dir():
        return 0
    total = 0
    for item in root.rglob("*"):
        if any(part.startswith(".") for part in item.relative_to(root).parts):
            continue
        if item.is_file() and item.suffix.lower() in WATCH_EXTENSIONS:
            total += 1
    return total


def _row_folder(row: sqlite3.Row) -> dict[str, Any]:
    path = row["folder_path"] or ""
    keys = row.keys()
    raw_result = row["last_result_json"] if "last_result_json" in keys else ""
    try:
        result = json.loads(raw_result) if raw_result else {}
    except json.JSONDecodeError:
        result = {}
    return {
        "country_code": row["country_code"],
        "name": row["name"],
        "folder_path": path,
        "auto_enabled": bool(row["auto_enabled"]),
        "default_classification": row["default_classification"],
        "path_exists": _path_exists(path),
        "files_count": row["files_count"] or 0,
        "supported_count": _supported_count(path),
        "last_scan_at": row["last_scan_at"],
        "last_file_name": row["last_file_name"],
        "last_error": (row["last_error"] if "last_error" in keys else "") or "",
        "last_result": result if isinstance(result, dict) else {},
    }


def list_folders() -> list[dict[str, Any]]:
    order = {code: i for i, (code, _) in enumerate(COUNTRIES)}
    with _lock:
        conn = connect()
        try:
            rows = conn.execute("SELECT * FROM country_folders").fetchall()
        finally:
            conn.close()
    items = [_row_folder(row) for row in rows]
    items.sort(key=lambda item: order.get(item["country_code"], 99))
    stale = [item for item in items if int(item["files_count"] or 0) != int(item["supported_count"] or 0)]
    if stale:
        with _lock:
            conn = connect()
            try:
                for item in stale:
                    count = int(item["supported_count"] or 0)
                    conn.execute(
                        "UPDATE country_folders SET files_count = ? WHERE country_code = ?",
                        (count, item["country_code"]),
                    )
                    item["files_count"] = count
                conn.commit()
            finally:
                conn.close()
    return items


def get_folder(country_code: str) -> dict[str, Any] | None:
    with _lock:
        conn = connect()
        try:
            row = conn.execute(
                "SELECT * FROM country_folders WHERE country_code = ?",
                (country_code,),
            ).fetchone()
        finally:
            conn.close()
    return _row_folder(row) if row else None


def update_folder(
    country_code: str,
    *,
    folder_path: str | None = None,
    auto_enabled: bool | None = None,
    default_classification: str | None = None,
) -> dict[str, Any] | None:
    current = get_folder(country_code)
    if not current:
        return None
    path = folder_path if folder_path is not None else current["folder_path"]
    enabled = current["auto_enabled"] if auto_enabled is None else auto_enabled
    classification = default_classification or current["default_classification"]
    with _lock:
        conn = connect()
        try:
            conn.execute(
                """
                UPDATE country_folders
                SET folder_path = ?, auto_enabled = ?, default_classification = ?
                WHERE country_code = ?
                """,
                (path, 1 if enabled else 0, classification, country_code),
            )
            conn.commit()
        finally:
            conn.close()
    return get_folder(country_code)


def create_folder(country_code: str, name: str, folder_path: str, auto_enabled: bool, classification: str) -> dict[str, Any] | None:
    code = (country_code or "").strip().upper()
    if get_folder(code):
        return None
    with _lock:
        conn = connect()
        try:
            conn.execute(
                """
                INSERT INTO country_folders
                    (country_code, name, folder_path, auto_enabled, default_classification, files_count)
                VALUES (?, ?, ?, ?, ?, 0)
                """,
                (code, name or code, folder_path, 1 if auto_enabled else 0, classification),
            )
            conn.commit()
        finally:
            conn.close()
    return get_folder(code)


def delete_folder(country_code: str) -> bool:
    code = (country_code or "").strip().upper()
    with _lock:
        conn = connect()
        try:
            cur = conn.execute("DELETE FROM country_folders WHERE country_code = ?", (code,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def document_id_by_hash(file_hash: str) -> int | None:
    with _lock:
        conn = connect()
        try:
            row = conn.execute(
                "SELECT id FROM documents WHERE file_hash = ? ORDER BY id DESC LIMIT 1",
                (file_hash,),
            ).fetchone()
        finally:
            conn.close()
    return int(row["id"]) if row else None


def hash_exists(file_hash: str) -> bool:
    with _lock:
        conn = connect()
        try:
            row = conn.execute(
                "SELECT 1 FROM documents WHERE file_hash = ? LIMIT 1",
                (file_hash,),
            ).fetchone()
        finally:
            conn.close()
    return row is not None


def _norm_content(text: str) -> str:
    value = re.sub(r"\s+", " ", (text or "").casefold())
    return value.replace("ʻ", "").replace("ʼ", "").replace("'", "").replace("`", "").strip()


def content_digest(text: str) -> str:
    import hashlib

    body = _norm_content(text)[:8000]
    if len(body) < 80:
        return ""
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def content_hash_owner(content_hash: str) -> int | None:
    if not content_hash:
        return None
    with _lock:
        conn = connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS content_hashes (
                    content_hash TEXT PRIMARY KEY,
                    document_id INTEGER NOT NULL,
                    created_at TEXT
                )
                """
            )
            row = conn.execute(
                "SELECT document_id FROM content_hashes WHERE content_hash = ? LIMIT 1",
                (content_hash,),
            ).fetchone()
        finally:
            conn.close()
    return int(row["document_id"]) if row else None


def register_content_hash(document_id: int, text: str) -> int | None:
    """Matn SHA-256 ni yozadi. Agar boshqa hujjat egasi bo‘lsa — o‘sha id ni qaytaradi."""
    digest = content_digest(text)
    if not digest:
        return None
    with _lock:
        conn = connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS content_hashes (
                    content_hash TEXT PRIMARY KEY,
                    document_id INTEGER NOT NULL,
                    created_at TEXT
                )
                """
            )
            row = conn.execute(
                "SELECT document_id FROM content_hashes WHERE content_hash = ? LIMIT 1",
                (digest,),
            ).fetchone()
            if row:
                owner = int(row["document_id"])
                if owner != int(document_id):
                    return owner
                return None
            conn.execute(
                "INSERT INTO content_hashes(content_hash, document_id, created_at) VALUES (?, ?, ?)",
                (digest, int(document_id), _now()),
            )
            conn.commit()
        finally:
            conn.close()
    return None


def insert_document(
    *,
    file_name: str,
    file_path: str,
    file_hash: str,
    country_code: str,
    classification: str,
) -> int:
    with _lock:
        conn = connect()
        try:
            cur = conn.execute(
                """
                INSERT INTO documents
                    (file_name, file_path, file_hash, country_code, classification, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (file_name, file_path, file_hash, country_code, classification, _now()),
            )
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM documents WHERE country_code = ?",
                (country_code,),
            ).fetchone()["n"]
            conn.execute(
                """
                UPDATE country_folders
                SET files_count = ?, last_file_name = ?, last_scan_at = ?
                WHERE country_code = ?
                """,
                (count, file_name, _now(), country_code),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def touch_scan(
    country_code: str,
    *,
    last_file_name: str | None = None,
    clear_last_file: bool = False,
    last_error: str = "",
    last_result: dict | None = None,
) -> None:
    with _lock:
        conn = connect()
        try:
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM documents WHERE country_code = ?",
                (country_code,),
            ).fetchone()["n"]
            fields = ["last_scan_at = ?", "files_count = ?", "last_error = ?", "last_result_json = ?"]
            values: list[Any] = [_now(), count, last_error or "", json.dumps(last_result or {}, ensure_ascii=False)]
            if clear_last_file:
                fields.append("last_file_name = NULL")
            elif last_file_name:
                fields.append("last_file_name = ?")
                values.append(last_file_name)
            values.append(country_code)
            conn.execute(
                "UPDATE country_folders SET " + ", ".join(fields) + " WHERE country_code = ?",
                values,
            )
            conn.commit()
        finally:
            conn.close()


def document_index_meta(document_id: int) -> dict[str, str]:
    with _lock:
        conn = connect()
        try:
            row = conn.execute(
                "SELECT classification, topic FROM documents WHERE id = ?",
                (document_id,),
            ).fetchone()
        finally:
            conn.close()
    if not row:
        return {"classification": "", "topic": ""}
    return {
        "classification": row["classification"] or "",
        "topic": (row["topic"] or "") if "topic" in row.keys() else "",
    }


def audit(action: str, country_code: str | None, file_name: str | None, detail: str) -> None:
    with _lock:
        conn = connect()
        try:
            conn.execute(
                "INSERT INTO audit_log (at, action, country_code, file_name, detail) VALUES (?, ?, ?, ?, ?)",
                (_now(), action, country_code, file_name, detail),
            )
            conn.commit()
        finally:
            conn.close()


def _active_sql() -> str:
    return """
        SELECT d.file_name, d.country_code, d.created_at, d.summary_uz, d.title_uz
        FROM documents d
        LEFT JOIN pipeline_jobs j ON j.doc_id = d.id
        WHERE d.rag_indexed = 1
          AND COALESCE(j.status, '') != 'failed'
          AND length(trim(COALESCE(d.full_text, '') || COALESCE(d.translated_text, ''))) > 20
        ORDER BY d.id DESC
    """


def document_catalog() -> list[dict[str, str]]:
    """Faqat tasdiqlangan, indekslangan hujjatlar."""
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(_active_sql()).fetchall()
        finally:
            conn.close()
    return [
        {
            "file_name": row["file_name"] or "",
            "country_code": (row["country_code"] or "").upper(),
            "created_at": row["created_at"] or "",
        }
        for row in rows
    ]


def active_catalog() -> list[dict[str, str]]:
    return document_catalog()


def active_briefs() -> list[dict[str, str]]:
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(_active_sql()).fetchall()
        finally:
            conn.close()
    seen = set()
    briefs = []
    for row in rows:
        code = (row["country_code"] or "ALL").upper()
        if code in seen:
            continue
        text = (row["summary_uz"] or row["title_uz"] or "").strip()
        if not text:
            continue
        seen.add(code)
        briefs.append({"country_code": code, "summary_uz": text})
    return briefs


def documents_for_brief(ids: list[int]) -> list[dict[str, Any]]:
    wanted = []
    for item in ids:
        try:
            number = int(item)
        except (TypeError, ValueError):
            continue
        if number > 0 and number not in wanted:
            wanted.append(number)
    if not wanted:
        return []
    marks = ",".join("?" for _ in wanted)
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(
                "SELECT id, file_name, country_code, created_at, headline, translated_text, full_text FROM documents WHERE id IN (" + marks + ")",
                wanted,
            ).fetchall()
        finally:
            conn.close()
    order = {number: index for index, number in enumerate(wanted)}
    items = []
    for row in rows:
        body = (row["translated_text"] or "").strip() or (row["full_text"] or "").strip()
        items.append({
            "id": int(row["id"]),
            "file_name": row["file_name"] or "",
            "country_code": (row["country_code"] or "").upper(),
            "created_at": row["created_at"] or "",
            "headline": row["headline"] or "",
            "text": body,
        })
    items.sort(key=lambda item: order.get(item["id"], 99))
    return items


def followup_seeds() -> dict[str, Any]:
    """Meta takliflar uchun real davlat, sarlavha va muhimlik soni."""
    with _lock:
        conn = connect()
        try:
            countries = conn.execute(
                """
                SELECT country_code, COUNT(*) AS n
                FROM documents
                WHERE country_code NOT IN ('', 'ALL')
                GROUP BY country_code
                ORDER BY n DESC, country_code
                LIMIT 3
                """
            ).fetchall()
            headlines = conn.execute(
                """
                SELECT headline, file_name
                FROM documents
                WHERE rag_indexed = 1 AND TRIM(COALESCE(headline, '')) != ''
                ORDER BY id DESC
                LIMIT 8
                """
            ).fetchall()
            important = conn.execute(
                """
                SELECT COUNT(*) AS n FROM documents
                WHERE ai_important = 1 OR analyst_important = 1
                """
            ).fetchone()
        finally:
            conn.close()
    return {
        "countries": [(row["country_code"] or "", int(row["n"] or 0)) for row in countries],
        "headlines": [(row["headline"] or "", row["file_name"] or "") for row in headlines],
        "important": int(important["n"] or 0) if important else 0,
    }


def headlines_by_file(names: list[str]) -> dict[str, str]:
    wanted = [name for name in names if name]
    if not wanted:
        return {}
    marks = ",".join("?" for _ in wanted)
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(
                "SELECT file_name, headline FROM documents WHERE file_name IN (" + marks + ")",
                wanted,
            ).fetchall()
        finally:
            conn.close()
    return {row["file_name"]: (row["headline"] or "") for row in rows if row["file_name"]}


def _local_zone():
    from datetime import timedelta, timezone
    return timezone(timedelta(hours=5))


def _as_local(stamp: str):
    from datetime import datetime, timezone
    raw = (stamp or "").strip()
    if not raw:
        return None
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(_local_zone())


def display_day(stamp: str) -> str:
    from datetime import datetime, timedelta
    local = _as_local(stamp)
    if local is None:
        return ""
    today = datetime.now(_local_zone()).date()
    if local.date() == today:
        return "Bugun"
    if local.date() == today - timedelta(days=1):
        return "Kecha"
    return local.strftime("%d.%m.%Y")


def local_clock(stamp: str) -> str:
    local = _as_local(stamp)
    if local is None:
        return (stamp or "")[11:16]
    return local.strftime("%H:%M")


def save_digest(document_id: int, headline: str, summary: str, category: str, full_text: str, important: bool = False) -> None:
    with _lock:
        conn = connect()
        try:
            conn.execute(
                """
                UPDATE documents
                SET headline = ?, summary = ?, category = ?, full_text = ?, ai_important = ?
                WHERE id = ?
                """,
                (headline[:240], summary[:1200], category[:40], full_text[:20000], 1 if important else 0, document_id),
            )
            conn.commit()
        finally:
            conn.close()
    refresh_uz_card(document_id)


def set_analyst_important(document_id: int, important: bool) -> dict[str, str] | None:
    with _lock:
        conn = connect()
        try:
            found = conn.execute(
                "SELECT file_name, country_code FROM documents WHERE id = ?",
                (document_id,),
            ).fetchone()
            if not found:
                return None
            saved = {"file_name": found["file_name"] or "", "country_code": found["country_code"] or ""}
            conn.execute(
                "UPDATE documents SET analyst_important = ? WHERE id = ?",
                (1 if important else 0, document_id),
            )
            conn.commit()
        finally:
            conn.close()
    return saved


def _kind_from_name(name: str) -> str:
    suffix = Path(name or "").suffix.lower()
    if suffix in {".wav", ".mp3", ".ogg", ".m4a", ".webm"}:
        return "audio"
    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
        return "image"
    if suffix == ".pdf":
        return "pdf"
    if suffix == ".docx":
        return "docx"
    if suffix == ".xlsx":
        return "xlsx"
    return "txt"


def _cell(row: sqlite3.Row, key: str) -> str:
    return (row[key] or "") if key in row.keys() else ""


def _uz_view(row: sqlite3.Row) -> tuple[str, str]:
    from app.services.knowledge import derive_uz

    title = _cell(row, "title_uz").strip()
    summary = _cell(row, "summary_uz").strip()
    if title and summary:
        return title, summary
    derived_title, derived_summary = derive_uz(_cell(row, "translated_text"), _cell(row, "full_text"))
    return title or derived_title, summary or derived_summary


def write_uz_card(document_id: int, title: str, summary: str, translated: str, language: str = "") -> None:
    """O‘zbekcha sarlavha, xulosa va tarjimani birga yozadi."""
    with _lock:
        conn = connect()
        try:
            conn.execute(
                """
                UPDATE documents
                SET title_uz = ?, summary_uz = ?, headline = ?, summary = ?, translated_text = ?,
                    detected_language = CASE WHEN ? != '' THEN ? ELSE detected_language END
                WHERE id = ?
                """,
                (
                    (title or "")[:240],
                    (summary or "")[:1200],
                    (title or "")[:240],
                    (summary or "")[:1200],
                    translated or "",
                    language or "",
                    language or "",
                    document_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()


def refresh_uz_card(document_id: int) -> None:
    """Tarjimadan o‘zbekcha sarlavha/xulosa yozadi va matnga zid sarlavhani almashtiradi."""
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
                """
                SELECT COUNT(*) AS n
                FROM documents d
                LEFT JOIN pipeline_jobs j ON j.doc_id = d.id
                WHERE UPPER(COALESCE(d.country_code, '')) = ?
                  AND d.rag_indexed = 1
                  AND COALESCE(j.status, '') != 'failed'
                  AND length(trim(COALESCE(d.full_text, '') || COALESCE(d.translated_text, ''))) > 20
                """,
                (wanted,),
            ).fetchone()
        finally:
            conn.close()
    return int(row["n"] if row else 0)


def country_hits(code: str, limit: int = 8) -> list[dict[str, Any]]:
    """Davlat hujjatlaridan qisqa RAG parchasi. Vektor bo‘sh bo‘lsa ham manba qoladi."""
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
                  AND rag_indexed = 1
                  AND length(trim(COALESCE(translated_text, '') || COALESCE(full_text, ''))) > 20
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
        from app.services.knowledge import script_foreign
        text = " ".join((translated or brief or title or "").split())
        if script_foreign(text):
            text = ""
        if not text and full and not script_foreign(full) and not _TAJIK_MARK.search(full):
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


_STEM_SUFFIXES = (
    "laridan", "larining", "lariga", "larida", "lardan", "larni", "lari", "lar",
    "likdan", "likni", "likka", "likda", "lik",
    "dan", "ning", "ga", "ni", "da", "di", "ib",
)

_DATE_STEMS = {
    "yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul",
    "avgust", "sentabr", "oktabr", "noyabr", "dekabr",
}


def _keyword_stems(query: str) -> list[str]:
    from app.services.knowledge import _fold_query

    folded = _fold_query(query or "")
    raw = re.findall(r"[a-z0-9ʻʼ']{3,}", folded.replace("-", " "))
    stop = {
        "kuni", "haqida", "haqi", "malumot", "bor", "qanday", "nechta", "necha",
        "uchun", "bilan", "yoki", "ham", "bo'yicha", "boyicha", "savol", "javob",
        "qisqa", "umumiy", "xulosa", "ber", "yozing",
    }
    out: list[str] = []
    seen: set[str] = set()
    for token in raw:
        if token in stop or len(token) < 3:
            continue
        stem = token
        for suf in _STEM_SUFFIXES:
            if stem.endswith(suf) and len(stem) - len(suf) >= 4:
                stem = stem[: -len(suf)]
                break
        if stem in stop or len(stem) < 3 or stem in seen:
            continue
        seen.add(stem)
        out.append(stem)
        if len(out) >= 8:
            break
    # Noyob/uzun ildizlar oldinga — panjshir, kobul, hasht...
    out.sort(key=lambda item: (-(len(item) >= 5), -len(item)))
    return out


def keyword_hits(query: str, scope: str = "all", limit: int = 8) -> list[dict[str, Any]]:
    """SQLite matn/sarlavha bo‘yicha ildiz so‘z qidiruvi (vektor bo‘sh qolsa ham)."""
    stems = _keyword_stems(query)
    if not stems:
        return []
    wanted = (scope or "").strip().upper()
    cap = max(1, min(12, int(limit or 8)))
    clauses = []
    params: list[Any] = []
    for stem in stems:
        like = "%" + stem + "%"
        clauses.append(
            "(lower(ifnull(translated_text,'')||' '||ifnull(title_uz,'')||' '||ifnull(summary_uz,'')||' '||ifnull(headline,'')||' '||ifnull(full_text,'')) like ?)"
        )
        params.append(like)
    where = "(" + " OR ".join(clauses) + ")"
    if wanted and wanted not in {"", "ALL", "PROJ"}:
        where += " AND UPPER(COALESCE(country_code, '')) = ?"
        params.append(wanted)
    where += " AND length(trim(COALESCE(translated_text, '') || COALESCE(full_text, ''))) > 20"
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(
                """
                SELECT id, file_name, country_code, headline, summary, full_text, translated_text, title_uz, summary_uz
                FROM documents
                WHERE """ + where + """
                ORDER BY id DESC
                LIMIT 40
                """,
                params,
            ).fetchall()
        finally:
            conn.close()
    hits = []
    for row in rows:
        blob = " ".join([
            _cell(row, "title_uz"),
            _cell(row, "summary_uz"),
            _cell(row, "translated_text"),
            _cell(row, "headline"),
            _cell(row, "full_text"),
        ]).casefold()
        rare = [stem for stem in stems if len(stem) >= 5]
        content_rare = [stem for stem in rare if stem not in _DATE_STEMS]
        matched = [stem for stem in stems if stem in blob]
        if not matched:
            continue
        rare_hit = [stem for stem in rare if stem in blob]
        content_hit = [stem for stem in content_rare if stem in blob]
        # Faqat sana ("dekabr") bilan yopishib qolmasin — mazmun ildizi bo‘lsa u shart
        if content_rare and not content_hit:
            continue
        # Juda xos ildiz (panjshir, konferensiya...) majburiy
        key_stems = [stem for stem in content_rare if len(stem) >= 7]
        if key_stems and not any(stem in blob for stem in key_stems):
            continue
        longest = max(content_rare or rare, key=len) if (content_rare or rare) else ""
        if longest and len(longest) >= 6 and longest not in blob and len(matched) < 2:
            continue
        full = " ".join((_cell(row, "translated_text") or _cell(row, "summary_uz") or _cell(row, "title_uz") or "").split())
        if not full:
            continue
        anchor = (content_hit[0] if content_hit else None) or (rare_hit[0] if rare_hit else matched[0])
        at = full.casefold().find(anchor)
        if at < 0:
            text = full[:850]
        else:
            left = max(0, at - 120)
            text = full[left:left + 850]
        name = (row["file_name"] or "").lower()
        noisy = ("shovqinli" in full.casefold()) or name.endswith((".wav", ".mp3", ".m4a", ".ogg"))
        score = 0.50 + 0.10 * len(matched) + 0.14 * len(content_hit)
        if longest and longest in blob:
            score += 0.16
        if content_rare and len(content_hit) == len(content_rare):
            score += 0.08
        if content_rare and not content_hit:
            score -= 0.40
        if noisy:
            score -= 0.14
        hits.append({
            "score": min(0.95, score),
            "payload": {
                "document_id": int(row["id"]),
                "file_name": row["file_name"] or "",
                "country_code": (row["country_code"] or "").upper(),
                "text": text,
                "via": "keyword",
            },
        })
    hits.sort(key=lambda item: float(item.get("score") or 0), reverse=True)
    return hits[:cap]


def delete_documents(ids: list[int]) -> int:
    """SQLite dan hujjatlarni o‘chiradi (Qdrant alohida tozalanadi)."""
    wanted = []
    for item in ids:
        try:
            number = int(item)
        except (TypeError, ValueError):
            continue
        if number > 0 and number not in wanted:
            wanted.append(number)
    if not wanted:
        return 0
    marks = ",".join("?" for _ in wanted)
    with _lock:
        conn = connect()
        try:
            conn.execute("DELETE FROM pipeline_jobs WHERE doc_id IN (" + marks + ")", wanted)
            conn.execute("DELETE FROM document_chunks WHERE document_id IN (" + marks + ")", wanted)
            cur = conn.execute("DELETE FROM documents WHERE id IN (" + marks + ")", wanted)
            conn.commit()
            return int(cur.rowcount or 0)
        finally:
            conn.close()


def document_record(document_id: int) -> dict[str, Any] | None:
    with _lock:
        conn = connect()
        try:
            row = conn.execute(
                """
                SELECT documents.*, pipeline_jobs.file_type AS job_type, pipeline_jobs.status AS job_status
                FROM documents
                LEFT JOIN pipeline_jobs ON pipeline_jobs.doc_id = documents.id
                WHERE documents.id = ?
                """,
                (document_id,),
            ).fetchone()
        finally:
            conn.close()
    if not row:
        return None
    file_type = row["job_type"] or _kind_from_name(row["file_name"] or "")
    title_uz, summary_uz = _uz_view(row)
    return {
        "id": int(row["id"]),
        "file_name": row["file_name"] or "",
        "file_path": row["file_path"] or "",
        "country_code": row["country_code"] or "",
        "file_type": file_type,
        "headline": row["headline"] or "",
        "summary": row["summary"] or "",
        "category": row["category"] or "",
        "full_text": row["full_text"] or "",
        "translated_text": row["translated_text"] or "",
        "title_uz": title_uz,
        "summary_uz": summary_uz,
        "analyst_note": row["analyst_note"] or "",
        "ai_important": bool(row["ai_important"]),
        "analyst_important": bool(row["analyst_important"]),
        "analyst_reviewed": bool(row["analyst_reviewed"]),
        "translation_edited": bool(row["translation_edited"]),
        "rag_indexed": bool(row["rag_indexed"]),
        "rag_chunks_count": int(row["rag_chunks_count"] or 0),
        "created_at": row["created_at"] or "",
        "classification": row["classification"] or "",
        "topic": row["topic"] or "",
        "status": row["job_status"] or "",
        "file_url": "/api/v1/documents/" + str(int(row["id"])) + "/file",
    }


def documents_missing_translation() -> list[dict[str, Any]]:
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(
                """
                SELECT id, file_path FROM documents
                WHERE translated_text IS NULL OR trim(translated_text) = ''
                """
            ).fetchall()
        finally:
            conn.close()
    return [{"id": int(row["id"]), "file_path": row["file_path"] or ""} for row in rows]


def set_translated_text(document_id: int, text: str) -> None:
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
    refresh_uz_card(document_id)


def set_translated_text_by_path(path: str, text: str) -> None:
    target = str(Path(path))
    resolved = str(Path(path).resolve()) if path else ""
    with _lock:
        conn = connect()
        try:
            found = conn.execute(
                "SELECT id FROM documents WHERE file_path = ? OR file_path = ?",
                (target, resolved),
            ).fetchall()
            conn.execute(
                """
                UPDATE documents SET translated_text = ?
                WHERE file_path = ? OR file_path = ?
                """,
                (text[:20000], target, resolved),
            )
            conn.commit()
            ids = [int(row["id"]) for row in found]
        finally:
            conn.close()
    for number in ids:
        refresh_uz_card(number)


def set_detected_language_by_path(path: str, language: str) -> None:
    target = str(Path(path))
    resolved = str(Path(path).resolve()) if path else ""
    with _lock:
        conn = connect()
        try:
            conn.execute(
                "UPDATE documents SET detected_language = ? WHERE file_path = ? OR file_path = ?",
                ((language or "")[:16], target, resolved),
            )
            conn.commit()
        finally:
            conn.close()


def set_stt_meta_by_path(path: str, language: str, segments_json: str) -> None:
    target = str(Path(path))
    resolved = str(Path(path).resolve()) if path else ""
    with _lock:
        conn = connect()
        try:
            conn.execute(
                """
                UPDATE documents
                SET detected_language = ?, stt_segments = ?
                WHERE file_path = ? OR file_path = ?
                """,
                ((language or "")[:16], (segments_json or "")[:20000], target, resolved),
            )
            conn.commit()
        finally:
            conn.close()


def set_analyst_reviewed(document_id: int, reviewed: bool | None) -> dict[str, Any] | None:
    with _lock:
        conn = connect()
        try:
            found = conn.execute(
                "SELECT file_name, country_code, analyst_reviewed FROM documents WHERE id = ?",
                (document_id,),
            ).fetchone()
            if not found:
                return None
            value = (0 if int(found["analyst_reviewed"] or 0) else 1) if reviewed is None else (1 if reviewed else 0)
            conn.execute("UPDATE documents SET analyst_reviewed = ? WHERE id = ?", (value, document_id))
            conn.commit()
            saved = {
                "file_name": found["file_name"] or "",
                "country_code": found["country_code"] or "",
                "reviewed": bool(value),
            }
        finally:
            conn.close()
    return saved


def update_document_text(document_id: int, full_text: str | None, translated_text: str | None, analyst_note: str | None) -> dict[str, Any] | None:
    current = document_record(document_id)
    if current is None:
        return None
    new_full = current["full_text"] if full_text is None else full_text
    new_tr = current["translated_text"] if translated_text is None else translated_text
    new_note = current["analyst_note"] if analyst_note is None else analyst_note
    changed = new_full != current["full_text"] or new_tr != current["translated_text"]
    with _lock:
        conn = connect()
        try:
            conn.execute(
                """
                UPDATE documents
                SET full_text = ?, translated_text = ?, analyst_note = ?,
                    translation_edited = CASE WHEN ? THEN 1 ELSE translation_edited END
                WHERE id = ?
                """,
                (new_full[:20000], new_tr[:20000], new_note[:4000], 1 if changed else 0, document_id),
            )
            conn.commit()
        finally:
            conn.close()
    refresh_uz_card(document_id)
    updated = document_record(document_id)
    if updated is None:
        return None
    updated["text_changed"] = changed
    return updated


def apply_rag_counts(counts: dict[int, int]) -> int:
    """Hujjatning rag_indexed va rag_chunks_count qiymatini berilgan haqiqiy songa tenglar."""
    indexed = 0
    with _lock:
        conn = connect()
        try:
            rows = conn.execute("SELECT id FROM documents").fetchall()
            for row in rows:
                count = int(counts.get(int(row["id"]), 0))
                if count > 0:
                    indexed += 1
                conn.execute(
                    "UPDATE documents SET rag_indexed = ?, rag_chunks_count = ? WHERE id = ?",
                    (1 if count > 0 else 0, count, int(row["id"])),
                )
            conn.commit()
        finally:
            conn.close()
    return indexed


def chunk_counts_from_db() -> dict[int, int]:
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(
                "SELECT document_id, COUNT(*) AS n FROM document_chunks GROUP BY document_id"
            ).fetchall()
        finally:
            conn.close()
    return {int(row["document_id"]): int(row["n"]) for row in rows}


def mark_rag(document_id: int, chunks: int) -> None:
    with _lock:
        conn = connect()
        try:
            conn.execute(
                "UPDATE documents SET rag_indexed = ?, rag_chunks_count = ? WHERE id = ?",
                (1 if int(chunks) else 0, int(chunks), document_id),
            )
            conn.commit()
        finally:
            conn.close()


def feed_items() -> list[dict[str, Any]]:
    """Papkadan qabul qilingan hujjatlarni bosh sahifa lentasiga mos shaklda qaytaradi."""
    from app.services.pipeline import CLASS_LABEL, KIND

    try:
        with _lock:
            conn = connect()
            try:
                rows = conn.execute(
                    """
                    SELECT documents.*, pipeline_jobs.status AS job_status, pipeline_jobs.source AS job_source,
                           pipeline_jobs.file_type AS job_type, pipeline_jobs.error AS job_error
                    FROM documents
                    LEFT JOIN pipeline_jobs ON pipeline_jobs.doc_id = documents.id
                    ORDER BY documents.id DESC
                    """
                ).fetchall()
            finally:
                conn.close()
    except sqlite3.OperationalError:
        return []
    items = []
    for row in rows:
        suffix = Path(row["file_name"]).suffix.lower()
        created = row["created_at"] or ""
        clock = local_clock(created)
        label = CLASS_LABEL.get(row["classification"], row["classification"])
        job_status = row["job_status"] or ""
        title_uz, summary_uz = _uz_view(row)
        items.append({
            "id": "in-" + str(row["id"]),
            "t": clock,
            "day": display_day(created) or "Bugun",
            "aiImp": bool(row["ai_important"]),
            "amark": bool(row["analyst_important"]),
            "reviewed": bool(row["analyst_reviewed"]),
            "translationEdited": bool(row["translation_edited"]),
            "cc": row["country_code"],
            "kind": KIND.get(suffix, "txt"),
            "st": "ver" if job_status == "done" else "edit" if job_status == "failed" else "ai",
            "file": row["file_name"],
            "file_hash": row["file_hash"],
            "head": title_uz or row["headline"] or row["file_name"],
            "headline": row["headline"] or "",
            "title_uz": title_uz,
            "summary_uz": summary_uz,
            "summary": summary_uz or row["summary"] or "",
            "category": row["category"] or "",
            "full_text": row["full_text"] or "",
            "translated_text": row["translated_text"] or "",
            "rag_indexed": bool(row["rag_indexed"]),
            "rag_chunks_count": int(row["rag_chunks_count"] or 0),
            "sum": summary_uz or row["summary"] or label,
            "classification": row["classification"],
            "status": row["job_status"] or "",
            "source": row["job_source"] or "",
            "file_type": row["job_type"] or "",
            "error": row["job_error"] or "",
            "created_at": created,
        })
    return items


def dashboard_facts() -> dict[str, Any]:
    """Bosh sahifa KPI va audit. Kun xulosasi matni shu yerda yaratilmaydi."""
    from datetime import datetime

    with _lock:
        conn = connect()
        try:
            docs = conn.execute(
                """
                SELECT id, file_name, headline, summary, created_at, rag_indexed,
                       ai_important, analyst_important, analyst_reviewed, translation_edited
                FROM documents
                ORDER BY id DESC
                """
            ).fetchall()
            jobs = conn.execute("SELECT status FROM pipeline_jobs").fetchall()
            folders = conn.execute("SELECT COUNT(*) AS n FROM country_folders WHERE auto_enabled = 1").fetchone()
            actions = conn.execute(
                """
                SELECT at, action, country_code, file_name, detail
                FROM audit_log
                ORDER BY id DESC
                LIMIT 12
                """
            ).fetchall()
        finally:
            conn.close()
    today_name = "Bugun"
    today_rows = [row for row in docs if display_day(row["created_at"]) == today_name]
    indexed_rows = [row for row in docs if int(row["rag_indexed"] or 0) == 1]
    queued = sum(1 for row in jobs if row["status"] in {"queued", "running", "waiting_server"})
    failed = sum(1 for row in jobs if row["status"] == "failed")
    important_rows = [row for row in docs if int(row["ai_important"] or 0) == 1 or int(row["analyst_important"] or 0) == 1]
    important_seen = sum(1 for row in important_rows if int(row["analyst_reviewed"] or 0) == 1)
    reviewed = sum(1 for row in docs if int(row["analyst_reviewed"] or 0) == 1)
    edited = sum(1 for row in docs if int(row["translation_edited"] or 0) == 1)
    queue_sub = str(queued) + " tasi navbatda"
    if failed:
        queue_sub = str(queued) + " navbatda · " + str(failed) + " xato"
    sources = today_rows if today_rows else indexed_rows[:10]
    labels = {
        "ingest": "Qabul qilindi",
        "index": "Indeksland",
        "duplicate": "Takroriy fayl o‘tkazildi",
        "important": "Muhimlik yangilandi",
    }
    recent = []
    for row in actions:
        name = labels.get(row["action"] or "", row["action"] or "Harakat")
        file_name = row["file_name"] or ""
        recent.append({
            "t": local_clock(row["at"] or ""),
            "what": name + (" · " + file_name if file_name else ""),
            "who": row["detail"] or row["country_code"] or "",
            "ink": "#991B1B" if row["action"] == "important" else "#475467",
            "action": row["action"] or "",
            "country_code": row["country_code"] or "",
            "file_name": file_name,
            "detail": row["detail"] or "",
        })
    last_id = int(docs[0]["id"]) if docs else 0
    return {
        "kpi": {
            "today_received": {
                "value": len(today_rows),
                "sub": str(int(folders["n"] if folders else 0)) + " ta papkadan · jami " + str(len(docs)) + " ta",
            },
            "processed_done": {"value": len(indexed_rows), "sub": queue_sub},
            "important_total": {
                "value": len(important_rows),
                "sub": str(important_seen) + " tasini tahlilchi koʻrdi",
            },
            "analyst_reviewed": {
                "value": reviewed,
                "sub": str(edited) + " ta tarjima tahrirlandi",
            },
        },
        "unread_badge": len(today_rows),
        "brief_key": [last_id, len(indexed_rows)],
        "brief_sources": [
            {"headline": row["headline"] or row["file_name"] or "", "summary": row["summary"] or ""}
            for row in sources
            if (row["headline"] or row["summary"] or row["file_name"])
        ],
        "recent_actions": recent,
        "generated_hint": datetime.now(_local_zone()).strftime("%H:%M"),
    }


def insert_chunks(document_id: int, chunks: list[str], country_code: str, classification: str, topic: str) -> None:
    if not chunks:
        return
    with _lock:
        conn = connect()
        try:
            conn.executemany(
                """
                INSERT INTO document_chunks
                    (document_id, position, text, country_code, classification, topic)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (document_id, index, text, country_code, classification, topic)
                    for index, text in enumerate(chunks)
                ],
            )
            conn.commit()
        finally:
            conn.close()


def create_batch(batch_id: str, total: int, skipped: int) -> None:
    status = "done" if total == skipped else "queued"
    with _lock:
        conn = connect()
        try:
            conn.execute(
                """
                INSERT INTO ingest_batches
                    (id, total, done, failed, skipped, current_file, status, created_at)
                VALUES (?, ?, 0, 0, ?, '', ?, ?)
                """,
                (batch_id, total, skipped, status, _now()),
            )
            conn.commit()
        finally:
            conn.close()


def update_batch(batch_id: str, **fields: Any) -> None:
    allowed = {"done", "failed", "skipped", "current_file", "status"}
    pairs = [(key, value) for key, value in fields.items() if key in allowed]
    if not pairs:
        return
    sets = ", ".join(f"{key} = ?" for key, _ in pairs)
    with _lock:
        conn = connect()
        try:
            conn.execute(
                f"UPDATE ingest_batches SET {sets} WHERE id = ?",
                [value for _, value in pairs] + [batch_id],
            )
            conn.commit()
        finally:
            conn.close()


def bump_batch(batch_id: str, field: str) -> None:
    if field not in {"done", "failed", "skipped"}:
        return
    with _lock:
        conn = connect()
        try:
            conn.execute(
                f"UPDATE ingest_batches SET {field} = {field} + 1 WHERE id = ?",
                (batch_id,),
            )
            conn.commit()
        finally:
            conn.close()


def get_batch(batch_id: str) -> dict[str, Any] | None:
    with _lock:
        conn = connect()
        try:
            row = conn.execute("SELECT * FROM ingest_batches WHERE id = ?", (batch_id,)).fetchone()
        finally:
            conn.close()
    if not row:
        return None
    return {
        "batch_id": row["id"],
        "total": row["total"],
        "done": row["done"],
        "failed": row["failed"],
        "skipped": row["skipped"],
        "current_file": row["current_file"] or "",
        "status": row["status"],
    }


def document_count() -> int:
    with _lock:
        conn = connect()
        try:
            return int(conn.execute("SELECT COUNT(*) AS n FROM documents").fetchone()["n"])
        finally:
            conn.close()


def done_report_rows() -> list[dict[str, Any]]:
    with _lock:
        conn = connect()
        try:
            docs = conn.execute(
                """
                SELECT d.id, d.file_name, d.file_path, d.country_code, d.classification,
                       d.created_at, d.topic, j.file_type
                FROM documents d
                INNER JOIN pipeline_jobs j ON j.doc_id = d.id
                WHERE j.status = 'done'
                ORDER BY d.created_at, d.id
                """
            ).fetchall()
            chunks = conn.execute(
                "SELECT document_id, text FROM document_chunks ORDER BY document_id, position"
            ).fetchall()
        finally:
            conn.close()
    grouped: dict[int, list[str]] = {}
    for row in chunks:
        grouped.setdefault(int(row["document_id"]), []).append(row["text"] or "")
    items = []
    for row in docs:
        item = dict(row)
        item["chunks"] = grouped.get(int(row["id"]), [])
        items.append(item)
    return items


def set_document_country(document_id: int, country_code: str) -> None:
    code = (country_code or "").strip().upper()
    if not code:
        return
    with _lock:
        conn = connect()
        try:
            conn.execute("UPDATE documents SET country_code = ? WHERE id = ?", (code, document_id))
            conn.execute("UPDATE pipeline_jobs SET country_code = ? WHERE doc_id = ?", (code, document_id))
            conn.execute("UPDATE document_chunks SET country_code = ? WHERE document_id = ?", (code, document_id))
            conn.commit()
        finally:
            conn.close()


def kb_stats() -> dict[str, int]:
    with _lock:
        conn = connect()
        try:
            row = conn.execute(
                """
                SELECT SUM(CASE WHEN rag_indexed = 1 THEN 1 ELSE 0 END) AS docs,
                       SUM(COALESCE(rag_chunks_count, 0)) AS chunks
                FROM documents
                """
            ).fetchone()
        finally:
            conn.close()
    return {"indexed_docs": int(row["docs"] or 0), "total_chunks": int(row["chunks"] or 0)}


def document_ids_by_filename() -> dict[str, int]:
    with _lock:
        conn = connect()
        try:
            rows = conn.execute("SELECT id, file_name FROM documents ORDER BY id").fetchall()
        finally:
            conn.close()
    found: dict[str, int] = {}
    for row in rows:
        name = str(row["file_name"] or "")
        if name:
            found[name] = int(row["id"])
    return found


def _chat_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"] or "",
        "pinned_file": row["pinned_file"] or "",
        "created_at": row["created_at"] or "",
        "updated_at": row["updated_at"] or "",
    }


def list_chats() -> list[dict[str, Any]]:
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(
                "SELECT id, title, pinned_file, created_at, updated_at FROM chat_sessions ORDER BY updated_at DESC, created_at DESC"
            ).fetchall()
        finally:
            conn.close()
    return [_chat_row(row) for row in rows]


def chat_session(session_id: str) -> dict[str, Any] | None:
    with _lock:
        conn = connect()
        try:
            row = conn.execute(
                "SELECT id, title, pinned_file, created_at, updated_at FROM chat_sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
        finally:
            conn.close()
    return _chat_row(row) if row else None


def create_chat(session_id: str, title: str, pinned_file: str) -> dict[str, Any]:
    now = _now()
    with _lock:
        conn = connect()
        try:
            conn.execute(
                """
                INSERT INTO chat_sessions (id, title, pinned_file, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (session_id, (title or "Yangi chat")[:160], (pinned_file or "")[:240], now, now),
            )
            conn.commit()
        finally:
            conn.close()
    return chat_session(session_id) or {"id": session_id, "title": title, "pinned_file": pinned_file, "created_at": now, "updated_at": now}


def touch_chat(session_id: str, pinned_file: str | None = None) -> None:
    with _lock:
        conn = connect()
        try:
            if pinned_file:
                conn.execute(
                    "UPDATE chat_sessions SET updated_at = ?, pinned_file = ? WHERE id = ? AND pinned_file = ''",
                    (_now(), pinned_file[:240], session_id),
                )
            conn.execute("UPDATE chat_sessions SET updated_at = ? WHERE id = ?", (_now(), session_id))
            conn.commit()
        finally:
            conn.close()


def add_chat_message(session_id: str, role: str, text: str, sources: dict | None, suggestions: list | None = None, meta: dict | None = None) -> None:
    with _lock:
        conn = connect()
        try:
            conn.execute(
                """
                INSERT INTO chat_messages (session_id, role, text, sources_json, suggestions_json, meta_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    role,
                    text or "",
                    json.dumps(sources or {}, ensure_ascii=False),
                    json.dumps(suggestions or [], ensure_ascii=False),
                    json.dumps(meta or {}, ensure_ascii=False),
                    _now(),
                ),
            )
            conn.execute("UPDATE chat_sessions SET updated_at = ? WHERE id = ?", (_now(), session_id))
            conn.commit()
        finally:
            conn.close()


def chat_messages(session_id: str) -> list[dict[str, Any]]:
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(
                """
                SELECT role, text, sources_json, suggestions_json, meta_json, created_at
                FROM chat_messages
                WHERE session_id = ?
                ORDER BY id
                """,
                (session_id,),
            ).fetchall()
        finally:
            conn.close()
    items = []
    for row in rows:
        raw = row["sources_json"] or "{}"
        try:
            sources = json.loads(raw)
        except json.JSONDecodeError:
            sources = {}
        if not isinstance(sources, dict):
            sources = {}
        raw_ideas = row["suggestions_json"] if "suggestions_json" in row.keys() else "[]"
        try:
            ideas = json.loads(raw_ideas or "[]")
        except json.JSONDecodeError:
            ideas = []
        if not isinstance(ideas, list):
            ideas = []
        raw_meta = row["meta_json"] if "meta_json" in row.keys() else "{}"
        try:
            meta = json.loads(raw_meta or "{}")
        except json.JSONDecodeError:
            meta = {}
        if not isinstance(meta, dict):
            meta = {}
        items.append({
            "role": row["role"] or "",
            "text": row["text"] or "",
            "sources": sources,
            "suggestions": ideas,
            "meta": meta,
            "created_at": row["created_at"] or "",
        })
    return items


def delete_chat(session_id: str) -> bool:
    with _lock:
        conn = connect()
        try:
            found = conn.execute("SELECT id FROM chat_sessions WHERE id = ?", (session_id,)).fetchone()
            if found is None:
                return False
            conn.execute("DELETE FROM chat_messages WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM chat_sessions WHERE id = ?", (session_id,))
            conn.commit()
        finally:
            conn.close()
    return True


def save_report(title: str, template: str, country_code: str, period: str, content_md: str, content_html: str, doc_count: int) -> int:
    with _lock:
        conn = connect()
        try:
            cur = conn.execute(
                """
                INSERT INTO saved_reports
                    (title, template, country_code, period, content_md, content_html, doc_count, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    (title or "Hisobot")[:240],
                    (template or "daily")[:40],
                    (country_code or "")[:80],
                    (period or "")[:40],
                    content_md or "",
                    content_html or "",
                    int(doc_count or 0),
                    _now(),
                ),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_reports() -> list[dict[str, Any]]:
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(
                """
                SELECT id, title, template, country_code, period, doc_count, created_at
                FROM saved_reports
                ORDER BY id DESC
                """
            ).fetchall()
        finally:
            conn.close()
    return [dict(row) for row in rows]


def get_report(report_id: int) -> dict[str, Any] | None:
    with _lock:
        conn = connect()
        try:
            row = conn.execute("SELECT * FROM saved_reports WHERE id = ?", (int(report_id),)).fetchone()
        finally:
            conn.close()
    return dict(row) if row else None


def delete_report(report_id: int) -> bool:
    with _lock:
        conn = connect()
        try:
            cur = conn.execute("DELETE FROM saved_reports WHERE id = ?", (int(report_id),))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def monitoring_analytics() -> dict[str, Any]:
    """Bosh sahifa bilan bir xil hujjat sonlari va 14 kunlik qator."""
    from datetime import datetime, timedelta
    from pathlib import Path

    months = ["yan", "fev", "mar", "apr", "may", "iyn", "iyl", "avg", "sen", "okt", "noy", "dek"]
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(
                """
                SELECT d.id, d.file_name, d.headline, d.summary, d.country_code, d.category, d.created_at,
                       d.full_text, d.translated_text, d.title_uz, d.summary_uz,
                       d.rag_indexed, d.ai_important, d.analyst_important, d.analyst_reviewed,
                       j.status AS job_status
                FROM documents d
                LEFT JOIN pipeline_jobs j ON j.doc_id = d.id
                """
            ).fetchall()
        finally:
            conn.close()

    def file_bucket(name: str) -> str:
        suffix = Path(name or "").suffix.lower()
        if suffix in {".wav", ".mp3", ".ogg", ".m4a", ".webm"}:
            return "Audio"
        if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
            return "Rasm"
        if suffix in {".pdf", ".doc", ".docx", ".txt", ".xlsx", ".xls", ".odt"}:
            return "PDF/Hujjat"
        return "Boshqa"

    def category_bucket(raw: str) -> str:
        text = (raw or "").casefold()
        if any(word in text for word in ("transport", "tranzit", "logist")):
            return "Transport"
        if any(word in text for word in ("xavf", "xavfsiz", "chegara", "harbiy")):
            return "Xavfsizlik"
        if any(word in text for word in ("iqtisod", "savdo", "energi", "moliya")):
            return "Iqtisodiyot"
        return "Boshqa"

    total = len(rows)
    indexed = sum(1 for row in rows if int(row["rag_indexed"] or 0) == 1)
    failed = sum(1 for row in rows if (row["job_status"] or "") == "failed")
    important = sum(1 for row in rows if int(row["ai_important"] or 0) == 1 or int(row["analyst_important"] or 0) == 1)
    reviewed = sum(1 for row in rows if int(row["analyst_reviewed"] or 0) == 1)
    by_country: dict[str, dict[str, int]] = {}
    by_file = {"Audio": 0, "Rasm": 0, "PDF/Hujjat": 0, "Boshqa": 0}
    by_category = {"Transport": 0, "Xavfsizlik": 0, "Iqtisodiyot": 0, "Boshqa": 0}
    for row in rows:
        code = (row["country_code"] or "ALL").upper()
        bucket = by_country.setdefault(code, {"country_code": code, "total": 0, "indexed": 0, "failed": 0, "important": 0})
        bucket["total"] += 1
        if int(row["rag_indexed"] or 0) == 1:
            bucket["indexed"] += 1
        if (row["job_status"] or "") == "failed":
            bucket["failed"] += 1
        if int(row["ai_important"] or 0) == 1 or int(row["analyst_important"] or 0) == 1:
            bucket["important"] += 1
        by_file[file_bucket(row["file_name"] or "")] += 1
        by_category[category_bucket(row["category"] or "")] += 1
    today = datetime.now(_local_zone()).date()
    days = [today - timedelta(days=13 - index) for index in range(14)]
    per_day = {day.isoformat(): 0 for day in days}
    for row in rows:
        local = _as_local(row["created_at"] or "")
        if local is None:
            continue
        key = local.date().isoformat()
        if key in per_day:
            per_day[key] += 1
    signals = []
    for row in rows:
        is_failed = (row["job_status"] or "") == "failed"
        is_important = int(row["ai_important"] or 0) == 1 or int(row["analyst_important"] or 0) == 1
        if not is_failed and not is_important:
            continue
        title_uz, summary_uz = _uz_view(row)
        shown = title_uz or summary_uz or row["headline"] or row["file_name"] or ""
        signals.append({
            "id": int(row["id"]),
            "file_name": row["file_name"] or "",
            "headline": shown,
            "title_uz": title_uz,
            "summary_uz": summary_uz,
            "translated_text": (row["translated_text"] or "")[:700],
            "country_code": (row["country_code"] or "").upper(),
            "status": "failed" if is_failed else "important",
            "created_at": row["created_at"] or "",
        })
    signals.sort(key=lambda item: item["created_at"], reverse=True)
    return {
        "ok": True,
        "kpi": {
            "total_docs": total,
            "indexed_docs": indexed,
            "failed_docs": failed,
            "important_docs": important,
            "reviewed_docs": reviewed,
        },
        "by_country": sorted(by_country.values(), key=lambda item: item["country_code"]),
        "by_file_type": [{"label": key, "count": value} for key, value in by_file.items()],
        "by_category": [{"label": key, "count": value} for key, value in by_category.items()],
        "daily_series": [
            {"date": day.isoformat(), "label": str(day.day) + "-" + months[day.month - 1], "count": per_day[day.isoformat()]}
            for day in days
        ],
        "recent_signals": signals[:24],
    }


def audit_count(action: str) -> int:
    with _lock:
        conn = connect()
        try:
            return int(
                conn.execute(
                    "SELECT COUNT(*) AS n FROM audit_log WHERE action = ?",
                    (action,),
                ).fetchone()["n"]
            )
        finally:
            conn.close()


def list_audit(action: str = "", country_code: str = "", limit: int = 100) -> list[dict[str, Any]]:
    cap = max(1, min(100, int(limit or 100)))
    sql = "SELECT id, at, action, country_code, file_name, detail FROM audit_log WHERE 1=1"
    params: list[Any] = []
    if (action or "").strip():
        sql += " AND action = ?"
        params.append(action.strip())
    if (country_code or "").strip():
        sql += " AND country_code = ?"
        params.append(country_code.strip().upper())
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(cap)
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()
    return [
        {
            "id": int(row["id"]),
            "at": row["at"] or "",
            "action": row["action"] or "",
            "country_code": row["country_code"] or "",
            "file_name": row["file_name"] or "",
            "detail": row["detail"] or "",
        }
        for row in rows
    ]


def sqlite_backup(dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        source = connect()
        try:
            target = sqlite3.connect(dest)
            try:
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()


def _glossary_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "source_term": row["source_term"] or "",
        "target_term": row["target_term"] or "",
        "lang_pair": row["lang_pair"] or "uz-ru",
        "domain": row["domain"] or "Umumiy",
        "status": row["status"] or "approved",
        "created_at": row["created_at"] or "",
    }


def list_glossary() -> list[dict[str, Any]]:
    with _lock:
        conn = connect()
        try:
            rows = conn.execute("SELECT * FROM glossary_terms ORDER BY id DESC").fetchall()
        finally:
            conn.close()
    return [_glossary_row(row) for row in rows]


def create_glossary(source_term: str, target_term: str, lang_pair: str, domain: str, status: str) -> dict[str, Any]:
    with _lock:
        conn = connect()
        try:
            cur = conn.execute(
                """
                INSERT INTO glossary_terms (source_term, target_term, lang_pair, domain, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    source_term.strip(),
                    target_term.strip(),
                    (lang_pair or "uz-ru").strip() or "uz-ru",
                    (domain or "Umumiy").strip() or "Umumiy",
                    (status or "approved").strip() or "approved",
                    _now(),
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM glossary_terms WHERE id = ?", (cur.lastrowid,)).fetchone()
        finally:
            conn.close()
    return _glossary_row(row)


def update_glossary(term_id: int, fields: dict[str, Any]) -> dict[str, Any] | None:
    allowed = ("source_term", "target_term", "lang_pair", "domain", "status")
    current = None
    with _lock:
        conn = connect()
        try:
            row = conn.execute("SELECT * FROM glossary_terms WHERE id = ?", (term_id,)).fetchone()
            if not row:
                return None
            values = {key: row[key] for key in allowed}
            for key in allowed:
                if key in fields and fields[key] is not None:
                    values[key] = str(fields[key]).strip()
            conn.execute(
                """
                UPDATE glossary_terms
                SET source_term = ?, target_term = ?, lang_pair = ?, domain = ?, status = ?
                WHERE id = ?
                """,
                (values["source_term"], values["target_term"], values["lang_pair"] or "uz-ru", values["domain"] or "Umumiy", values["status"] or "approved", term_id),
            )
            conn.commit()
            current = conn.execute("SELECT * FROM glossary_terms WHERE id = ?", (term_id,)).fetchone()
        finally:
            conn.close()
    return _glossary_row(current) if current else None


def delete_glossary(term_id: int) -> bool:
    with _lock:
        conn = connect()
        try:
            cur = conn.execute("DELETE FROM glossary_terms WHERE id = ?", (term_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def import_glossary_rows(rows: list[tuple[str, str, str, str, str]]) -> int:
    saved = 0
    with _lock:
        conn = connect()
        try:
            for source, target, pair, domain, status in rows:
                if not source.strip() or not target.strip():
                    continue
                conn.execute(
                    """
                    INSERT INTO glossary_terms (source_term, target_term, lang_pair, domain, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (source.strip(), target.strip(), pair.strip() or "uz-ru", domain.strip() or "Umumiy", status.strip() or "approved", _now()),
                )
                saved += 1
            conn.commit()
        finally:
            conn.close()
    return saved


_ROLE_NAMES = ("Tahlilchi", "Oddiy foydalanuvchi", "Admin")
_ROLE_CAPS = (
    "Bosh sahifa (kelgan materiallar, AI xulosasi)",
    "Material oynasi (asl + tarjima, asl fayl)",
    "Tahlilchi oynasi",
    "Hujjatni muhim deb belgilash",
    "Tarjimani tahrirlash va tasdiqlash",
    "Tahliliy monitoring",
    "AI xizmatlar",
    "Bilim chati",
    "Hisobot tayyorlash va tahrirlash",
    "Yuborilgan hisobotlarni koʻrish",
    "Glossariyni tahrirlash",
    "Barcha materiallarni koʻrish",
    "Foydalanuvchilar, papkalar va rollarni boshqarish",
)
_ROLE_MATRIX = {
    "Tahlilchi": (1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0),
    "Oddiy foydalanuvchi": (1, 1, 0, 0, 0, 1, 1, 1, 0, 1, 0, 0, 0),
    "Admin": (0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 1),
}


def seed_roles() -> None:
    with _lock:
        conn = connect()
        try:
            count = conn.execute("SELECT COUNT(*) AS n FROM role_permissions").fetchone()["n"]
            if count:
                return
            for role, flags in _ROLE_MATRIX.items():
                for cap, allowed in zip(_ROLE_CAPS, flags):
                    conn.execute(
                        "INSERT INTO role_permissions (role, capability, allowed) VALUES (?, ?, ?)",
                        (role, cap, int(allowed)),
                    )
            conn.commit()
        finally:
            conn.close()


def role_matrix() -> dict[str, Any]:
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(
                "SELECT role, capability, allowed FROM role_permissions ORDER BY role, capability"
            ).fetchall()
        finally:
            conn.close()
    grants: dict[str, dict[str, bool]] = {role: {} for role in _ROLE_NAMES}
    caps: list[str] = []
    for row in rows:
        role = row["role"] or ""
        cap = row["capability"] or ""
        grants.setdefault(role, {})[cap] = bool(row["allowed"])
        if cap not in caps:
            caps.append(cap)
    roles = [role for role in _ROLE_NAMES if role in grants] or sorted(grants)
    return {"roles": roles, "capabilities": caps or list(_ROLE_CAPS), "grants": grants}


def save_role_matrix(grants: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        conn = connect()
        try:
            for role, caps in (grants or {}).items():
                if not isinstance(caps, dict):
                    continue
                for cap, allowed in caps.items():
                    conn.execute(
                        """
                        INSERT INTO role_permissions (role, capability, allowed)
                        VALUES (?, ?, ?)
                        ON CONFLICT(role, capability) DO UPDATE SET allowed = excluded.allowed
                        """,
                        (str(role), str(cap), 1 if allowed else 0),
                    )
            conn.commit()
        finally:
            conn.close()
    return role_matrix()


def _user_row(row: sqlite3.Row) -> dict[str, Any]:
    name = row["full_name"] or row["username"] or ""
    active = int(row["active"] or 0) == 1
    ini = "".join(part[:1] for part in name.split()[:2]).upper() or (row["username"] or "U")[:2].upper()
    return {
        "id": int(row["id"]),
        "username": row["username"] or "",
        "full_name": row["full_name"] or "",
        "role": row["role"] or "",
        "active": 1 if active else 0,
        "last_seen": row["last_seen"] or "",
        "created_at": row["created_at"] or "",
        "ini": ini[:2],
        "name": name,
        "login": row["username"] or "",
        "folders": "",
        "last": row["last_seen"] or "—",
        "state": "Faol" if active else "Bloklangan",
        "dot": "#15803D" if active else "#991B1B",
        "ink": "#334155" if active else "#991B1B",
    }


def seed_users() -> None:
    with _lock:
        conn = connect()
        try:
            count = conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]
            if count:
                return
            conn.execute(
                """
                INSERT INTO users (username, full_name, role, active, last_seen, created_at)
                VALUES ('admin', 'Administrator', 'Admin', 1, '', ?)
                """,
                (_now(),),
            )
            conn.commit()
        finally:
            conn.close()


def list_users() -> list[dict[str, Any]]:
    with _lock:
        conn = connect()
        try:
            rows = conn.execute("SELECT * FROM users ORDER BY id").fetchall()
        finally:
            conn.close()
    return [_user_row(row) for row in rows]


def create_user(username: str, full_name: str, role: str, active: bool = True) -> dict[str, Any] | None:
    login = (username or "").strip()
    if not login:
        return None
    with _lock:
        conn = connect()
        try:
            exists = conn.execute("SELECT id FROM users WHERE username = ?", (login,)).fetchone()
            if exists:
                return None
            cur = conn.execute(
                """
                INSERT INTO users (username, full_name, role, active, last_seen, created_at)
                VALUES (?, ?, ?, ?, '', ?)
                """,
                (login, (full_name or login).strip(), (role or "Tahlilchi").strip(), 1 if active else 0, _now()),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
        finally:
            conn.close()
    return _user_row(row)


def update_user(user_id: int, fields: dict[str, Any]) -> dict[str, Any] | None:
    with _lock:
        conn = connect()
        try:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row:
                return None
            full_name = row["full_name"] if "full_name" not in fields else str(fields.get("full_name") or "")
            role = row["role"] if "role" not in fields else str(fields.get("role") or "")
            active = int(row["active"] or 0)
            if "active" in fields:
                active = 1 if fields.get("active") else 0
            last_seen = row["last_seen"] if "last_seen" not in fields else str(fields.get("last_seen") or "")
            conn.execute(
                "UPDATE users SET full_name = ?, role = ?, active = ?, last_seen = ? WHERE id = ?",
                (full_name, role, active, last_seen, user_id),
            )
            conn.commit()
            current = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        finally:
            conn.close()
    return _user_row(current) if current else None


def delete_user(user_id: int) -> bool:
    with _lock:
        conn = connect()
        try:
            cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


_SETTING_DEFAULTS = {
    "lang": "0",
    "theme": "0",
    "font": "15",
    "voice": "Zilola",
    "pedal": "ulanmagan",
    "translate_lang": "0",
    "speed": "100",
    "notify_file": "1",
    "notify_task": "1",
    "notify_note": "1",
    "notify_long": "0",
    "notify_source": "1",
}
_SETTING_NUMBERS = {"lang", "theme", "font", "translate_lang", "speed"}


def seed_settings() -> None:
    with _lock:
        conn = connect()
        try:
            for key, value in _SETTING_DEFAULTS.items():
                conn.execute(
                    "INSERT INTO app_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO NOTHING",
                    (key, value),
                )
            conn.commit()
        finally:
            conn.close()


def get_settings() -> dict[str, Any]:
    with _lock:
        conn = connect()
        try:
            rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
        finally:
            conn.close()
    raw = dict(_SETTING_DEFAULTS)
    for row in rows:
        raw[row["key"]] = row["value"] if row["value"] is not None else ""
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if key in _SETTING_NUMBERS:
            try:
                out[key] = int(value)
            except (TypeError, ValueError):
                out[key] = int(_SETTING_DEFAULTS.get(key, "0"))
        else:
            out[key] = value
    return out


def save_settings(body: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        conn = connect()
        try:
            for key, value in (body or {}).items():
                if key not in _SETTING_DEFAULTS:
                    continue
                conn.execute(
                    """
                    INSERT INTO app_settings (key, value) VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (key, "" if value is None else str(value)),
                )
            conn.commit()
        finally:
            conn.close()
    return get_settings()
