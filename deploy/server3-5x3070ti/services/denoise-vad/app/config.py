"""summarizatsiya-v2 studio zanjirining oflayn parametrlari."""

from __future__ import annotations

import os
from pathlib import Path


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)) or default)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)) or default)
    except ValueError:
        return default


MODELS_DIR = Path(os.environ.get("MODELS_DIR", "/models"))
SILERO_VAD_DIR = Path(os.environ.get("SILERO_VAD_DIR", str(MODELS_DIR / "vad" / "silero")))
RESEMBLE_ENHANCE_DIR = Path(
    os.environ.get("RESEMBLE_ENHANCE_DIR", str(MODELS_DIR / "denoise" / "resemble-enhance"))
)

SAMPLE_RATE = 16_000
RESEMBLE_DEVICE = os.environ.get("RESEMBLE_DEVICE", "cuda:0").strip() or "cuda:0"
RESEMBLE_MODE = (os.environ.get("RESEMBLE_MODE") or "denoise").strip().lower() or "denoise"

VAD_MIN_SILENCE_MS = _env_int("VAD_MIN_SILENCE_MS", 300)
VAD_SPEECH_PAD_MS = _env_int("VAD_SPEECH_PAD_MS", 100)
VAD_THRESHOLD = _env_float("VAD_THRESHOLD", 0.5)

BANDPASS_LOW_HZ = _env_float("BANDPASS_LOW_HZ", 120.0)
BANDPASS_HIGH_HZ = _env_float("BANDPASS_HIGH_HZ", 3800.0)
BANDPASS_ORDER = _env_int("BANDPASS_ORDER", 2)

TARGET_LUFS = _env_float("TARGET_LUFS", -16.0)
TARGET_PEAK_DBFS = _env_float("TARGET_PEAK_DBFS", -1.0)

DENOISE_CHUNK_SEC = _env_float("DENOISE_CHUNK_SEC", 20.0)
MAX_UPLOAD_MB = _env_int("MAX_UPLOAD_MB", 200)
SERVICE_NAME = os.environ.get("SERVICE_NAME", "ai-denoise-vad-s3")
PORT = _env_int("PORT", 8021)
