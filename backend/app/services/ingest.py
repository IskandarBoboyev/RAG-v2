"""Ommaviy yuklash va bir martalik arxiv importi.

Har bir fayl SHA-256 dan o'tadi, so'ng pipeline qabul qiladi.
Matn bo'laklari lokal jadvalga yoziladi. Qdrant yoki embed servisi
javob bermasa, hujjat baribir saqlanadi va navbat to'xtamaydi.
"""

from __future__ import annotations

import threading
import time
import uuid
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from app import db
from app.config import BACKEND_ROOT, CLASSIFICATIONS
from app.services.pipeline import accept_file, sha256_file

COUNTRY_CODES = {"KZ", "KG", "TJ", "TM", "AF", "ALL", "AUTO_FROM_SUBFOLDER"}
FOLDER_CODES = {"KZ", "KG", "TJ", "TM", "AF"}
BATCH_EXTENSIONS = {".docx", ".pdf", ".jpg", ".jpeg", ".png", ".txt", ".xlsx", ".mp3", ".wav", ".mp4"}
SKIP_NAMES = {".ds_store", "thumbs.db", "desktop.ini"}
_WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"


def resolve_country(country_code: str, relative_path: str) -> str:
    code = (country_code or "").strip().upper()
    if code != "AUTO_FROM_SUBFOLDER":
        return code or "ALL"
    for part in Path(relative_path.replace("\\", "/")).parts:
        token = part.strip().upper()
        if token in FOLDER_CODES:
            return token
    return "ALL"


def allowed_file(name: str) -> bool:
    base = Path(name).name
    if not base or base.lower() in SKIP_NAMES or base.startswith("."):
        return False
    if "__MACOSX" in Path(name).parts:
        return False
    return Path(base).suffix.lower() in BATCH_EXTENSIONS


def safe_relative(raw: str, fallback: str) -> str:
    text = (raw or fallback or "fayl").replace("\\", "/").strip()
    parts = [part for part in Path(text).parts if part not in ("", ".", "..")]
    return "/".join(parts) if parts else Path(fallback).name


def extract_text(path: Path) -> str:
    suffix = path.suffix.lower()
    try:
        if suffix == ".txt":
            return path.read_text(encoding="utf-8", errors="replace").strip()
        if suffix == ".docx":
            return _docx_text(path)
        if suffix == ".pdf":
            return _pdf_text(path)
        if suffix == ".xlsx":
            return _xlsx_text(path)
    except (OSError, zipfile.BadZipFile, ET.ParseError, ValueError):
        return ""
    return ""


def _docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("word/document.xml")
    root = ET.fromstring(xml)
    return " ".join(node.text or "" for node in root.iter(_WORD_NS)).strip()


def _pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    reader = PdfReader(str(path))
    return "\n".join(page.extract_text() or "" for page in reader.pages).strip()


def _xlsx_text(path: Path) -> str:
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(path) as archive:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in root.iter(ns + "si"):
                shared.append("".join(node.text or "" for node in item.iter(ns + "t")))
        pieces: list[str] = []
        for name in archive.namelist():
            if not (name.startswith("xl/worksheets/sheet") and name.endswith(".xml")):
                continue
            sheet = ET.fromstring(archive.read(name))
            for cell in sheet.iter(ns + "c"):
                value = cell.find(ns + "v")
                if value is None or not value.text:
                    continue
                if cell.get("t") == "s":
                    index = int(value.text)
                    if 0 <= index < len(shared):
                        pieces.append(shared[index])
                else:
                    pieces.append(value.text)
    return " ".join(piece for piece in pieces if piece).strip()


def chunk_text(text: str, size: int = 900, overlap: int = 100) -> list[str]:
    body = " ".join(text.split())
    if not body:
        return []
    chunks = []
    start = 0
    while start < len(body):
        chunks.append(body[start:start + size])
        if start + size >= len(body):
            break
        start += max(1, size - overlap)
    return chunks


def _push_qdrant(document_id: int, chunks: list[str], country_code: str, classification: str, topic: str, file_name: str) -> bool:
    if not chunks:
        return False
    from app.services.knowledge import embed_texts, upsert
    vectors, err = embed_texts(chunks, "passage")
    if err or not vectors:
        return False
    points = []
    for index, (text, vector) in enumerate(zip(chunks, vectors)):
        if not isinstance(vector, list) or not vector:
            return False
        points.append({
            "id": document_id * 1000 + index,
            "vector": vector,
            "payload": {
                "document_id": document_id,
                "file_name": file_name,
                "country_code": country_code,
                "classification": classification,
                "topic": topic,
                "text": text,
            },
        })
    ok, _why = upsert(points)
    return ok


def _wait_job(document_id: int, seconds: int = 180) -> dict | None:
    from app.services.pipeline_track import job_payload
    deadline = time.time() + seconds
    last = None
    while time.time() < deadline:
        last = job_payload(document_id)
        if last and last.get("status") in {"done", "failed", "waiting_server"}:
            return last
        time.sleep(0.5)
    return last


def _process_one(path: Path, country_code: str, classification: str, topic: str, source: str = "upload") -> str:
    result = accept_file(path, country_code, classification, source=source)
    if result["status"] == "duplicate":
        return "skipped"
    if topic:
        with db._lock:
            conn = db.connect()
            try:
                conn.execute("UPDATE documents SET topic = ? WHERE id = ?", (topic, result["id"]))
                conn.commit()
            finally:
                conn.close()
    finished = _wait_job(int(result["id"]))
    status = (finished or {}).get("status")
    if status == "done":
        db.audit("index", country_code, path.name, "Konveyer tayyor · " + str((finished or {}).get("chunk_count") or 0) + " boʻlak")
        return "done"
    db.audit("index", country_code, path.name, "Konveyer tugamadi: " + str(status or "kutilmoqda"))
    return "failed"


def _run(batch_id: str, jobs: list[dict]) -> None:
    from concurrent.futures import ThreadPoolExecutor, as_completed

    db.update_batch(batch_id, status="running")

    def _one(job: dict) -> str:
        return _process_one(
            Path(job["path"]),
            job["country_code"],
            job["classification"],
            job["topic"],
            job.get("source") or "upload",
        )

    workers = min(4, max(1, len(jobs)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_one, job): job for job in jobs}
        for future in as_completed(futures):
            job = futures[future]
            db.update_batch(batch_id, current_file=job["name"])
            try:
                outcome = future.result()
            except Exception:
                db.bump_batch(batch_id, "failed")
                db.audit("index", job.get("country_code"), job.get("name"), "Qayta ishlashda xato")
                continue
            db.bump_batch(batch_id, "skipped" if outcome == "skipped" else "done")
    db.update_batch(batch_id, status="done", current_file="")


def start_batch(jobs: list[dict], skipped_extra: int = 0) -> dict:
    skipped = skipped_extra
    queued = []
    for job in jobs:
        file_hash = sha256_file(Path(job["path"]))
        if db.hash_exists(file_hash):
            skipped += 1
            db.audit("duplicate", job["country_code"], job["name"], "SHA-256 allaqachon bor, navbatga olinmadi")
            continue
        queued.append(job)
    batch_id = uuid.uuid4().hex
    total = len(queued) + skipped
    db.create_batch(batch_id, total, skipped)
    if queued:
        threading.Thread(target=_run, args=(batch_id, queued), daemon=True).start()
    return {"ok": True, "batch_id": batch_id, "queued_count": len(queued), "skipped_count": skipped}


def store_upload(batch_hint: str, relative_path: str, payload: bytes) -> Path:
    relative = safe_relative(relative_path, "fayl.bin")
    root = (BACKEND_ROOT / "data" / "ingest" / batch_hint).resolve()
    dest = (root / relative).resolve()
    if root not in dest.parents and dest != root:
        raise ValueError("Nisbiy yoʻl papkadan tashqariga chiqyapti")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(payload)
    return dest


def jobs_from_folder(folder: Path, country_code: str, classification: str, topic: str, recursive: bool) -> tuple[list[dict], int]:
    iterator = folder.rglob("*") if recursive else folder.iterdir()
    jobs = []
    skipped = 0
    for path in iterator:
        if not path.is_file():
            continue
        relative = path.relative_to(folder).as_posix()
        if not allowed_file(relative):
            skipped += 1
            continue
        jobs.append({
            "path": str(path),
            "name": path.name,
            "country_code": resolve_country(country_code, relative),
            "classification": classification,
            "topic": topic,
            "source": "archive",
        })
    return jobs, skipped


def index_stored(path: Path, country_code: str = "ALL", classification: str = "xizmat_uchun", topic: str = "") -> dict:
    """Faylni konveyerga oladi. Indeks faqat pipeline orqali yoziladi."""
    code = resolve_country(country_code or "ALL", path.name)
    kind = {
        ".pdf": "pdf", ".docx": "doc", ".txt": "txt", ".xlsx": "xlsx",
        ".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image",
        ".wav": "audio", ".mp3": "audio", ".ogg": "audio", ".m4a": "audio",
    }.get(path.suffix.lower(), "bin")
    try:
        saved = accept_file(path, code, classification, source="upload")
    except Exception as exc:
        return {"ok": False, "indexed": False, "file": path.name, "chunks": 0, "kind": kind, "country_code": code, "detail": str(exc)[:200]}
    if saved.get("status") == "duplicate":
        return {"ok": True, "indexed": True, "file": path.name, "chunks": 0, "kind": kind, "country_code": code, "detail": "Allaqachon qabul qilingan"}
    document_id = int(saved.get("id") or 0)
    if topic and document_id:
        with db._lock:
            conn = db.connect()
            try:
                conn.execute("UPDATE documents SET topic = ? WHERE id = ?", (topic, document_id))
                conn.commit()
            finally:
                conn.close()
    finished = _wait_job(document_id) if document_id else None
    chunks = int((finished or {}).get("chunk_count") or 0)
    if (finished or {}).get("status") == "done":
        return {"ok": True, "indexed": True, "file": path.name, "chunks": chunks, "kind": kind, "country_code": code, "detail": "Fayl bilim bazasiga qoʻshildi"}
    detail = ((finished or {}).get("error") or (finished or {}).get("status") or "Indekslash tugamadi")
    return {"ok": False, "indexed": False, "file": path.name, "chunks": chunks, "kind": kind, "country_code": code, "detail": str(detail)[:200]}


def check_request(country_code: str, classification: str) -> str:
    code = (country_code or "").strip().upper()
    if code not in COUNTRY_CODES:
        raise ValueError("Davlat kodi notoʻgʻri")
    if classification not in CLASSIFICATIONS:
        raise ValueError("Maxfiylik: ochiq, xizmat_uchun yoki maxfiy")
    return code
