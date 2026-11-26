"""Bandpass → Resemble denoise → LUFS → Silero segmentlar.

Tozalangan audio to'liq uzunlikda qaytadi (sukut kesilmaydi).
`segments` shu audio vaqt o'qidagi nutq oraliqlari: [{start, end}] soniya.
"""

from __future__ import annotations

import base64
import logging

import numpy as np

from app.audio_io import load_bytes, resample_mono, wav_bytes
from app.bandpass import butterworth_bandpass
from app.config import SAMPLE_RATE, TARGET_LUFS, TARGET_PEAK_DBFS
from app.denoise import resemble_denoiser
from app.loudness import normalize_loudness
from app.vad import silero_vad

logger = logging.getLogger(__name__)


def process_bytes(raw: bytes, filename: str = "", content_type: str = "") -> dict:
    mono, src_sr = load_bytes(raw, filename=filename, content_type=content_type)
    audio = resample_mono(mono, src_sr, SAMPLE_RATE)
    filtered = butterworth_bandpass(audio, SAMPLE_RATE)
    cleaned, denoise_backend = resemble_denoiser.denoise(filtered, SAMPLE_RATE)
    if cleaned.size != audio.size and cleaned.size > 0:
        cleaned = resample_mono(cleaned, SAMPLE_RATE, SAMPLE_RATE)
        if cleaned.size > audio.size:
            cleaned = cleaned[: audio.size]
        elif cleaned.size < audio.size:
            cleaned = np.pad(cleaned, (0, audio.size - cleaned.size))
    normalized, loud = normalize_loudness(
        cleaned,
        SAMPLE_RATE,
        target_lufs=TARGET_LUFS,
        peak_dbfs=TARGET_PEAK_DBFS,
    )
    segments, vad_backend = silero_vad.segments(normalized)
    wav = wav_bytes(normalized, SAMPLE_RATE)
    duration = round(normalized.size / float(SAMPLE_RATE), 3)
    logger.info(
        "process: %.2fs denoise=%s vad=%s segs=%s",
        duration,
        denoise_backend,
        vad_backend,
        len(segments),
    )
    return {
        "ok": True,
        "sample_rate": SAMPLE_RATE,
        "channels": 1,
        "duration_sec": duration,
        "audio_format": "wav",
        "audio_wav_base64": base64.b64encode(wav).decode("ascii"),
        "segments": segments,
        "denoise": {"backend": denoise_backend, **resemble_denoiser.status(), "loudness": loud},
        "vad": {"backend": vad_backend, **silero_vad.status()},
    }
