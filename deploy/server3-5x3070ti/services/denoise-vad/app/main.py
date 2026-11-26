"""ai-denoise-vad-s3 — GPU 0, port 8021."""

from __future__ import annotations

import logging
import threading

from fastapi import FastAPI, File, HTTPException, UploadFile

from app.config import MAX_UPLOAD_MB, PORT, SERVICE_NAME
from app.denoise import resemble_denoiser
from app.pipeline import process_bytes
from app.vad import silero_vad

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("denoise-vad")

app = FastAPI(title=SERVICE_NAME, version="0.2.0")


def _preload() -> None:
    for name, loader in (("vad", silero_vad.ensure_loaded), ("denoise", resemble_denoiser.ensure_loaded)):
        try:
            loader()
            logger.info("%s yuklandi", name)
        except Exception as exc:
            if name == "denoise":
                resemble_denoiser._error = f"{type(exc).__name__}: {exc}"[:500]
            logger.exception("%s yuklanmadi", name)


@app.on_event("startup")
def _startup() -> None:
    threading.Thread(target=_preload, name="denoise-preload", daemon=True).start()


@app.get("/health")
def health() -> dict:
    vad = silero_vad.status()
    denoise = resemble_denoiser.status()
    return {
        "status": "ok",
        "service": SERVICE_NAME,
        "port": PORT,
        "gpu": "0",
        # ready = ikkala model haqiqatan xotiraga yuklangan (disk emas).
        "ready": bool(vad["ready"] and denoise["ready"]),
        "vad": vad,
        "denoise": denoise,
    }


@app.post("/process")
async def process(file: UploadFile = File(...)) -> dict:
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="audio fayl bo'sh")
    if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"fayl {MAX_UPLOAD_MB} MB dan katta")
    try:
        return process_bytes(raw, filename=file.filename or "", content_type=file.content_type or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("process xato")
        raise HTTPException(status_code=500, detail=str(exc)[:500]) from exc
