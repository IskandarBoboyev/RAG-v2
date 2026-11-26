"""ai-stt-s3 — GPU 1, port 8022.

POST /stt/transcribe  model=standart-v9|muqobil-v9|kop-tilli-v1
"""

from __future__ import annotations

import logging
import os
import tempfile
import threading
import wave
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile

from app.engines import transcribe

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("stt")

MODELS_DIR = Path(os.environ.get("MODELS_DIR", "/models"))
SERVICE_NAME = os.environ.get("SERVICE_NAME", "ai-stt-s3")
PORT = int(os.environ.get("PORT", "8022"))
DEVICE = os.environ.get("STT_DEVICE", "cuda:0")
HOST_GPU = os.environ.get("HOST_GPU_INDEX", "1")

CATALOG = {
    "standart-v9": {
        "adapter": "nemo",
        "dir": MODELS_DIR / "stt" / "standart-v9",
        "entry": "uzbek_fast_conformer_hybrid_v9_avg3.nemo",
    },
    "muqobil-v9": {
        "adapter": "gigaam",
        "dir": MODELS_DIR / "stt" / "muqobil-v9",
        "entry": "step015518-wer0.1385.ckpt",
        "code_dir": MODELS_DIR / "stt" / "kop-tilli-v1",
    },
    "kop-tilli-v1": {
        "adapter": "gigaam",
        "dir": MODELS_DIR / "stt" / "kop-tilli-v1",
        "entry": ".",
        "weights": ("config.json", "modeling_gigaam.py", "pytorch_model.bin"),
    },
}


def _disk(spec: dict) -> dict:
    root: Path = spec["dir"]
    entry = spec["entry"]
    if entry == ".":
        missing = [name for name in spec.get("weights", ()) if not (root / name).is_file()]
        ready = root.is_dir() and not missing
        path = str(root)
    else:
        path = str(root / entry)
        ready = (root / entry).is_file()
        missing = [] if ready else [entry]
    return {"path": path, "disk_ready": ready, "missing": missing, "adapter": spec["adapter"]}


def _runtime() -> dict:
    found = {}
    for name, module in (
        ("torch", "torch"),
        ("nemo", "nemo.collections.asr"),
        ("transformers", "transformers"),
    ):
        try:
            __import__(module)
            found[name] = True
        except Exception:
            found[name] = False
    return found


def _write_wav(raw: bytes, suffix: str) -> Path:
    tmp = tempfile.NamedTemporaryFile(suffix=suffix or ".audio", delete=False)
    tmp.write(raw)
    tmp.close()
    src = Path(tmp.name)
    wav = src.with_suffix(".wav")
    if src.suffix.lower() == ".wav":
        return src
    import subprocess

    proc = subprocess.run(
        ["ffmpeg", "-y", "-i", str(src), "-ac", "1", "-ar", "16000", "-f", "wav", str(wav)],
        capture_output=True,
        timeout=600,
    )
    src.unlink(missing_ok=True)
    if proc.returncode != 0 or not wav.is_file():
        err = (proc.stderr or b"")[-300:].decode("utf-8", "replace")
        raise RuntimeError(f"audioni o'qib bo'lmadi: {err}")
    return wav


app = FastAPI(title=SERVICE_NAME, version="0.2.0")
_LIVE: dict = {"done": False, "ok": False, "error": None}


def _silence_wav() -> Path:
    path = Path(tempfile.gettempdir()) / "stt-health-silence.wav"
    if path.is_file() and path.stat().st_size > 44:
        return path
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * 8000)
    return path


def _live_probe() -> tuple[bool, str | None]:
    """Model yuklangach 0.5 s jimjit ovoz bilan bir marta transkripsiya qilinadi."""
    if _LIVE["done"]:
        return bool(_LIVE["ok"]), _LIVE["error"]
    spec = CATALOG["standart-v9"]
    if not _disk(spec)["disk_ready"]:
        message = "standart-v9 diskda yo'q"
        _LIVE.update(done=True, ok=False, error=message)
        return False, message
    try:
        transcribe("standart-v9", spec, _silence_wav(), DEVICE)
    except Exception as exc:
        message = str(exc)[:300]
        _LIVE.update(done=True, ok=False, error=message)
        logger.exception("health transkripsiya sinovi yiqildi")
        return False, message
    _LIVE.update(done=True, ok=True, error=None)
    return True, None


@app.get("/health")
def health() -> dict:
    models = {key: _disk(spec) for key, spec in CATALOG.items()}
    runtime = _runtime()
    disk_ok = all(item["disk_ready"] for item in models.values()) and all(runtime.values())
    if not disk_ok:
        live_ok, live_error = False, "disk yoki kutubxona tayyor emas"
    elif not _LIVE["done"]:
        live_ok, live_error = False, "sinov ketmoqda"
    else:
        live_ok, live_error = bool(_LIVE["ok"]), _LIVE["error"]
    return {
        "status": "ok" if live_ok else "error",
        "service": SERVICE_NAME,
        "port": PORT,
        "gpu": HOST_GPU,
        "device": DEVICE,
        "ready": bool(disk_ok and live_ok),
        "error": live_error,
        "runtime": runtime,
        "models": models,
    }


threading.Thread(target=_live_probe, name="stt-health-probe", daemon=True).start()


@app.post("/stt/transcribe")
async def transcribe_route(
    file: UploadFile = File(...),
    model: str = Form("standart-v9"),
) -> dict:
    key = (model or "").strip()
    if key not in CATALOG:
        raise HTTPException(status_code=400, detail="model: standart-v9 | muqobil-v9 | kop-tilli-v1")
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="audio fayl bo'sh")
    spec = CATALOG[key]
    disk = _disk(spec)
    if not disk["disk_ready"]:
        raise HTTPException(status_code=503, detail={"model": key, **disk})
    suffix = Path(file.filename or "audio.wav").suffix or ".wav"
    wav = _write_wav(raw, suffix)
    try:
        text = transcribe(key, spec, wav, DEVICE)
    except Exception as exc:
        logger.exception("transcribe xato model=%s", key)
        raise HTTPException(status_code=500, detail=str(exc)[:500]) from exc
    finally:
        wav.unlink(missing_ok=True)
    return {"ok": True, "model": key, "text": text}
