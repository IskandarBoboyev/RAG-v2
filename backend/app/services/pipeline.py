"""Yangi faylni hujjatlar jadvaliga qabul qilish.

Kuzatuvchi shu yerga country_code va default_classification ni uzatadi.
Og'ir STT/denoise chaqiruvi shu yerda qilinmaydi: servislar alohida
endpointlarda, oflayn holatda ham yozuv saqlanadi.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from app import db

KIND = {
    ".mp3": "audio", ".wav": "audio", ".ogg": "audio", ".m4a": "audio",
    ".mp4": "audio", ".mkv": "audio", ".mov": "audio",
    ".pdf": "pdf", ".docx": "doc", ".xlsx": "xlsx", ".txt": "txt",
    ".jpg": "image", ".jpeg": "image", ".png": "image",
}

CLASS_LABEL = {
    "ochiq": "Ochiq",
    "xizmat_uchun": "Xizmat uchun",
    "maxfiy": "Maxfiy",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _snippet(path: Path) -> str:
    if path.suffix.lower() != ".txt":
        return "Papkadan qabul qilindi. Qayta ishlash navbatiga qoʻyildi."
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    return text[:240]


def accept_file(path: Path, country_code: str, classification: str, source: str = "upload") -> dict:
    """Faylni konveyerga oladi yoki xesh bo'yicha dublikat deb qayd etadi."""
    file_hash = sha256_file(path)
    if db.hash_exists(file_hash):
        db.audit(
            "duplicate",
            country_code,
            path.name,
            "SHA-256 allaqachon documents.file_hash da bor, qayta ishlanmadi",
        )
        return {"status": "duplicate", "file_hash": file_hash, "file_name": path.name}

    doc_id = db.insert_document(
        file_name=path.name,
        file_path=str(path),
        file_hash=file_hash,
        country_code=country_code,
        classification=classification,
    )
    db.audit(
        "ingest",
        country_code,
        path.name,
        "Qabul qilindi · " + CLASS_LABEL.get(classification, classification),
    )
    from app.services.pipeline_track import open_job
    open_job(
        doc_id=doc_id,
        filename=path.name,
        file_path=str(path),
        country_code=country_code,
        source=source if source in {"watcher", "upload", "archive"} else "upload",
        file_hash=file_hash,
    )
    return {
        "status": "ingested",
        "id": doc_id,
        "file_hash": file_hash,
        "file_name": path.name,
        "kind": KIND.get(path.suffix.lower(), "txt"),
        "summary": _snippet(path),
        "classification": classification,
        "country_code": country_code,
    }
