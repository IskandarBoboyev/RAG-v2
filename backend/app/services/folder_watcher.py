"""Davlat papkalarini vaqti-vaqti bilan ko'rib, yangi faylni konveyerga uzatadi."""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

from app.config import IGNORE_SUFFIXES, WATCH_EXTENSIONS, poll_sec, stable_sec
from app import db
from app.services.pipeline import accept_file

logger = logging.getLogger("folder_watcher")

_stable: dict[str, tuple[int, float, float]] = {}
_seen: dict[str, tuple[int, float]] = {}
_task: asyncio.Task | None = None
_loop_error = ""
_retry_after: dict[int, float] = {}
_retry_count: dict[int, int] = {}
_next_retry = 0.0


def loop_error() -> str:
    return _loop_error


def file_is_stable(path: Path, wait_sec: int | None = None) -> bool:
    """Birinchi ko'rish faqat hajm va mtime ni yozadi. Keyingi skan, barqaror vaqt o'tgach, hajm o'sha va musbat bo'lsa qabul qiladi."""
    seconds = stable_sec() if wait_sec is None else wait_sec
    try:
        stat = path.stat()
    except OSError:
        return False
    key = str(path)
    now = time.monotonic()
    size = int(stat.st_size)
    mtime = float(stat.st_mtime)
    prev = _stable.get(key)
    if prev is None or prev[0] != size or prev[1] != mtime:
        _stable[key] = (size, mtime, now)
        return False
    return size > 0 and (now - prev[2]) >= seconds


_ARTIFACTS = (".translation.txt", ".transcript.txt", ".clean.wav", ".pipeline.wav")


def _is_pipeline_artifact(path: Path) -> bool:
    name = path.name.lower()
    if ".clean." in name:
        return True
    if name.startswith("~$") or name.startswith(".~"):
        return True
    if path.suffix.lower() in IGNORE_SUFFIXES:
        return True
    return any(name.endswith(suffix) for suffix in _ARTIFACTS)


def _candidates(folder: Path) -> tuple[list[Path], int]:
    if not folder.is_dir():
        return [], 0
    found = []
    unsupported = 0
    for path in folder.rglob("*"):
        parts = path.relative_to(folder).parts
        if any(part.startswith(".") for part in parts):
            continue
        if not path.is_file():
            continue
        if _is_pipeline_artifact(path):
            continue
        if path.suffix.lower() not in WATCH_EXTENSIONS:
            unsupported += 1
            continue
        found.append(path)
    found.sort(key=lambda item: item.as_posix())
    return found, unsupported


def _scan_remote(country_code: str, folder: dict, force: bool, empty: dict) -> dict:
    from app.config import WATCH_EXTENSIONS
    from app.services.remote_fs import fetch, list_files
    spec = folder["folder_path"]
    try:
        files = list_files(spec)
        exists = True
    except Exception as exc:
        db.touch_scan(country_code, clear_last_file=True, last_error=str(exc)[:300], last_result={"path_exists": False, "errors": 1})
        return {**empty, "ok": False, "errors": 1}
    found = []
    unsupported = 0
    for item in files:
        name = str(item.get("name") or "")
        if not name or name.startswith("."):
            continue
        suffix = Path(name).suffix.lower()
        if suffix not in WATCH_EXTENSIONS:
            unsupported += 1
            continue
        found.append(item)
    ingested = 0
    already_indexed = 0
    duplicate = 0
    unstable = 0
    errors = 0
    last_name = None
    for item in found:
        key = str(item.get("path") or item.get("name"))
        signature = (int(item.get("size") or 0), float(item.get("mtime") or 0))
        if signature[0] <= 0:
            unstable += 1
            continue
        if not force and _seen.get(key) == signature:
            already_indexed += 1
            continue
        try:
            local = fetch(spec, key)
            result = accept_file(local, country_code, folder["default_classification"], source="watcher")
        except Exception as exc:
            errors += 1
            db.audit("index", country_code, Path(key).name, "Masofaviy qabul xatosi: " + str(exc)[:180])
            continue
        _seen[key] = signature
        if result.get("status") == "ingested":
            ingested += 1
            last_name = Path(key).name
        else:
            already_indexed += 1
            duplicate += 1
    body = {
        "found": len(found),
        "ingested": ingested,
        "already_indexed": already_indexed,
        "duplicate": duplicate,
        "unsupported": unsupported,
        "unstable": unstable,
        "errors": errors,
        "path_exists": exists,
    }
    db.touch_scan(country_code, last_file_name=last_name, last_error="", last_result=body)
    return {"ok": True, "country_code": country_code, **body}


def scan_country(country_code: str, force: bool = False) -> dict:
    """Bitta davlat papkasini hozir skanerlaydi. auto_enabled dan qat'i nazar."""
    folder = db.get_folder(country_code)
    empty = {
        "ok": False,
        "country_code": country_code,
        "found": 0,
        "ingested": 0,
        "already_indexed": 0,
        "duplicate": 0,
        "unsupported": 0,
        "unstable": 0,
        "errors": 0,
        "path_exists": False,
    }
    if not folder:
        return empty
    from app.services.remote_fs import is_remote
    if is_remote(folder["folder_path"]):
        return _scan_remote(country_code, folder, force, empty)
    root = Path(folder["folder_path"])
    exists = root.is_dir()
    ingested = 0
    already_indexed = 0
    duplicate = 0
    unstable = 0
    errors = 0
    last_name = None
    found_files, unsupported = _candidates(root) if exists else ([], 0)
    if exists:
        for path in found_files:
            try:
                stat = path.stat()
            except OSError as exc:
                errors += 1
                db.audit("index", country_code, path.name, "Oʻqilmadi: " + str(exc)[:180])
                continue
            signature = (stat.st_size, stat.st_mtime)
            if not force and _seen.get(str(path)) == signature:
                already_indexed += 1
                continue
            if not file_is_stable(path):
                unstable += 1
                continue
            try:
                result = accept_file(path, country_code, folder["default_classification"], source="watcher")
            except Exception as exc:
                errors += 1
                logger.exception("fayl qabul qilinmadi: %s", path)
                db.audit("index", country_code, path.name, "Qabul xatosi: " + str(exc)[:180])
                continue
            _seen[str(path)] = signature
            if result.get("status") == "ingested":
                ingested += 1
                last_name = path.name
            elif force:
                from app.services.pipeline import sha256_file
                from app.services.pipeline_track import _index
                doc_id = db.document_id_by_hash(sha256_file(path))
                status = ""
                if doc_id:
                    status, _progress, _detail, _error, _chunks = _index(path, {"doc_id": doc_id, "country_code": country_code})
                if status == "done":
                    ingested += 1
                    last_name = path.name
                else:
                    already_indexed += 1
            else:
                already_indexed += 1
                duplicate += 1
    result_body = {
        "found": len(found_files),
        "ingested": ingested,
        "already_indexed": already_indexed,
        "duplicate": duplicate,
        "unsupported": unsupported,
        "unstable": unstable,
        "errors": errors,
        "path_exists": exists,
    }
    db.touch_scan(
        country_code,
        last_file_name=last_name,
        clear_last_file=not exists,
        last_error="" if exists else "Papka topilmadi",
        last_result=result_body,
    )
    return {"ok": True, "country_code": country_code, **result_body}


def scan_enabled() -> list[dict]:
    results = []
    for folder in db.list_folders():
        if not folder["auto_enabled"]:
            continue
        code = folder["country_code"]
        try:
            results.append(scan_country(code))
        except Exception as exc:
            logger.exception("papka skaneri yiqildi: %s", code)
            db.touch_scan(code, last_error=str(exc)[:300], last_result={"errors": 1, "path_exists": folder["path_exists"]})
            results.append({"ok": False, "country_code": code, "errors": 1, "path_exists": folder["path_exists"]})
    return results


def _retry_waiting() -> None:
    from app.services.pipeline_track import retry_job
    now = time.monotonic()
    with db._lock:
        conn = db.connect()
        try:
            rows = conn.execute(
                "SELECT doc_id, status FROM pipeline_jobs WHERE status = 'waiting_server'"
            ).fetchall()
        finally:
            conn.close()
    for row in rows:
        doc_id = int(row["doc_id"])
        if now < _retry_after.get(doc_id, 0):
            continue
        attempt = _retry_count.get(doc_id, 0) + 1
        _retry_count[doc_id] = attempt
        _retry_after[doc_id] = now + min(3600, 60 * (2 ** (attempt - 1)))
        try:
            retry_job(doc_id, attempts=attempt)
        except Exception:
            logger.exception("kutayotgan vazifa qayta urinilmadi: %s", doc_id)


async def watch_loop() -> None:
    global _loop_error, _next_retry
    while True:
        await asyncio.sleep(poll_sec())
        try:
            await asyncio.to_thread(scan_enabled)
            now = time.monotonic()
            if now >= _next_retry:
                _next_retry = now + 60
                await asyncio.to_thread(_retry_waiting)
            _loop_error = ""
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _loop_error = str(exc)[:300]
            logger.exception("papka kuzatuvi yiqildi")


def start() -> None:
    global _task
    if _task and not _task.done():
        return
    _task = asyncio.create_task(watch_loop())


async def stop() -> None:
    global _task
    if not _task:
        return
    _task.cancel()
    try:
        await _task
    except asyncio.CancelledError:
        pass
    _task = None
