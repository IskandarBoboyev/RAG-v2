"""ai-tts-s3 — GPU 3, port 8024. CosyVoice3 + Zilola prompti."""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import sys
import threading
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("tts")

COSYVOICE_DIR = Path(os.environ.get("COSYVOICE_DIR", "/models/tts/tabiiy-v1"))
VOICES_DIR = Path(os.environ.get("VOICES_DIR", "/models/tts/tabiiy-ovozlar-v3"))
COSYVOICE_ROOT = Path(os.environ.get("COSYVOICE_ROOT", "/opt/CosyVoice"))
DEFAULT_VOICE = os.environ.get("TTS_VOICE", "Zilola")
SERVICE_NAME = os.environ.get("SERVICE_NAME", "ai-tts-s3")
PORT = int(os.environ.get("PORT", "8024"))
DEVICE = os.environ.get("TTS_DEVICE", "cuda:0")
PROMPT_PREFIX = "You are a helpful assistant.<|endofprompt|>"

WEIGHTS = (
    "llm.pt",
    "flow.pt",
    "hift.pt",
    "speech_tokenizer_v3.onnx",
    "campplus.onnx",
    "cosyvoice3.yaml",
    "CosyVoice-BlankEN/model.safetensors",
)

_LOCK = threading.Lock()
_MODEL = None
_VOICES: set[str] = set()
_ERROR: str | None = None


def _model_disk() -> dict:
    missing = [name for name in WEIGHTS if not (COSYVOICE_DIR / name).is_file()]
    return {"path": str(COSYVOICE_DIR), "disk_ready": not missing, "missing": missing}


def _voice(name: str) -> dict:
    prompts_path = VOICES_DIR / "prompts.json"
    if not prompts_path.is_file():
        return {"name": name, "disk_ready": False, "missing": ["prompts.json"]}
    prompts = json.loads(prompts_path.read_text(encoding="utf-8"))
    item = prompts.get(name)
    if not item:
        return {"name": name, "disk_ready": False, "missing": [name], "voices": sorted(prompts)}
    wav = VOICES_DIR / item["wav"]
    text = item.get("text", "")
    if "<|endofprompt|>" not in text:
        text = PROMPT_PREFIX + text
    return {
        "name": name,
        "wav": str(wav),
        "prompt_text": text,
        "disk_ready": wav.is_file(),
        "missing": [] if wav.is_file() else [item["wav"]],
    }


def _runtime_ready() -> bool:
    cli = COSYVOICE_ROOT / "cosyvoice" / "cli" / "cosyvoice.py"
    return cli.is_file()


def _load():
    global _MODEL
    if _MODEL is not None:
        return _MODEL
    root = str(COSYVOICE_ROOT)
    matcha = str(COSYVOICE_ROOT / "third_party" / "Matcha-TTS")
    for path in (root, matcha):
        if path not in sys.path:
            sys.path.insert(0, path)
    from cosyvoice.cli.cosyvoice import CosyVoice3

    logger.info("CosyVoice3 yuklanmoqda, fp16: %s", COSYVOICE_DIR)
    _MODEL = CosyVoice3(str(COSYVOICE_DIR), fp16=True)
    return _MODEL


def _ensure_voice(model, voice: dict) -> None:
    name = voice["name"]
    if name in _VOICES:
        return
    model.add_zero_shot_spk(voice["prompt_text"], voice["wav"], name)
    _VOICES.add(name)


def _wav_bytes(chunks: list, sample_rate: int) -> bytes:
    import soundfile as sf

    audio = np.concatenate([np.asarray(chunk).reshape(-1) for chunk in chunks]).astype(np.float32)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak > 1.0:
        audio = audio / peak
    buf = io.BytesIO()
    sf.write(buf, audio, sample_rate, format="WAV", subtype="PCM_16")
    return buf.getvalue()


class SynthIn(BaseModel):
    text: str = Field(min_length=1)
    voice: str = DEFAULT_VOICE


app = FastAPI(title=SERVICE_NAME, version="0.3.0")


def _preload() -> None:
    global _ERROR
    try:
        voice = _voice(DEFAULT_VOICE)
        if not _model_disk()["disk_ready"] or not voice["disk_ready"]:
            raise FileNotFoundError("model yoki ovoz diskda yo'q")
        with _LOCK:
            model = _load()
            _ensure_voice(model, voice)
        _ERROR = None
        logger.info("CosyVoice3 + %s tayyor", DEFAULT_VOICE)
    except Exception as exc:
        _ERROR = f"{type(exc).__name__}: {exc}"[:500]
        logger.exception("CosyVoice3 yuklanmadi")


@app.on_event("startup")
def _startup() -> None:
    threading.Thread(target=_preload, name="tts-preload", daemon=True).start()


@app.get("/health")
def health() -> dict:
    model = _model_disk()
    voice = _voice(DEFAULT_VOICE)
    runtime = _runtime_ready()
    loaded = _MODEL is not None
    # ready = CosyVoice importlari ishladi, model xotirada va standart ovoz ro'yxatda.
    ready = bool(model["disk_ready"] and voice["disk_ready"] and runtime and loaded and DEFAULT_VOICE in _VOICES)
    return {
        "status": "ok",
        "service": SERVICE_NAME,
        "port": PORT,
        "gpu": "3",
        "device": DEVICE,
        "engine": "CosyVoice3",
        "ready": ready,
        "runtime": runtime,
        "loaded": loaded,
        "error": _ERROR,
        "model": model,
        "voice": {key: value for key, value in voice.items() if key != "prompt_text"},
    }


@app.post("/tts/synthesize")
def synthesize(body: SynthIn) -> dict:
    model_disk = _model_disk()
    voice = _voice(body.voice)
    if not model_disk["disk_ready"] or not voice["disk_ready"]:
        raise HTTPException(status_code=503, detail={"model": model_disk, "voice": voice})
    if not _runtime_ready():
        raise HTTPException(status_code=500, detail=f"CosyVoice kodi yo'q: {COSYVOICE_ROOT}")
    try:
        import torch
        with _LOCK:
            model = _load()
            _ensure_voice(model, voice)
            pieces = []
            with torch.inference_mode():
                for chunk in model.inference_zero_shot(
                    body.text,
                    voice["prompt_text"],
                    voice["wav"],
                    zero_shot_spk_id=voice["name"],
                    stream=False,
                    text_frontend=False,
                ):
                    speech = chunk["tts_speech"]
                    if hasattr(speech, "detach"):
                        speech = speech.detach().cpu().numpy()
                    pieces.append(np.asarray(speech, dtype=np.float32))
            sample_rate = int(model.sample_rate)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("sintez xato")
        raise HTTPException(status_code=500, detail=str(exc)[:500]) from exc
    if not pieces:
        raise HTTPException(status_code=500, detail="CosyVoice bo'sh audio qaytardi")
    wav = _wav_bytes(pieces, sample_rate)
    return {
        "ok": True,
        "voice": body.voice,
        "sample_rate": sample_rate,
        "audio_format": "wav",
        "audio_wav_base64": base64.b64encode(wav).decode("ascii"),
    }
