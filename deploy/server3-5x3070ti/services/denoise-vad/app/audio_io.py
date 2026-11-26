"""Kirish: ixtiyoriy audio/video. Chiqish: 16 kHz mono float32 va PCM16 WAV."""

from __future__ import annotations

import io
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from app.config import SAMPLE_RATE

_SUFFIX = {
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/flac": ".flac",
    "audio/ogg": ".ogg",
    "audio/opus": ".opus",
    "audio/webm": ".webm",
    "audio/mp4": ".m4a",
    "audio/aac": ".aac",
    "audio/x-m4a": ".m4a",
    "video/webm": ".webm",
    "video/mp4": ".mp4",
}


def guess_suffix(raw: bytes, content_type: str = "", filename: str = "") -> str:
    name = Path(filename or "").suffix.lower()
    if name in {".wav", ".mp3", ".flac", ".ogg", ".opus", ".webm", ".m4a", ".aac", ".mp4"}:
        return name
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype in _SUFFIX:
        return _SUFFIX[ctype]
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        return ".wav"
    if raw[:4] == b"fLaC":
        return ".flac"
    if raw[:4] == b"OggS":
        return ".ogg"
    if raw[:3] == b"ID3" or (len(raw) > 1 and raw[0] == 0xFF and (raw[1] & 0xE0) == 0xE0):
        return ".mp3"
    if len(raw) > 11 and raw[4:8] == b"ftyp":
        return ".m4a"
    return ".audio"


def resample_mono(mono: np.ndarray, src_sr: int, dst_sr: int = SAMPLE_RATE) -> np.ndarray:
    audio = np.asarray(mono, dtype=np.float32).reshape(-1)
    if int(src_sr) == int(dst_sr) or audio.size == 0:
        return audio
    from math import gcd

    from scipy.signal import resample_poly

    g = gcd(int(src_sr), int(dst_sr))
    return resample_poly(audio, int(dst_sr) // g, int(src_sr) // g).astype(np.float32)


def _read_soundfile(path: Path) -> tuple[np.ndarray, int]:
    import soundfile as sf

    data, sr = sf.read(str(path), always_2d=True, dtype="float32")
    return data.mean(axis=1).astype(np.float32), int(sr)


def load_bytes(raw: bytes, filename: str = "", content_type: str = "") -> tuple[np.ndarray, int]:
    if not raw:
        raise ValueError("bo'sh audio")
    suffix = guess_suffix(raw, content_type, filename)
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(raw)
        path = Path(tmp.name)
    try:
        try:
            return _read_soundfile(path)
        except Exception:
            wav = path.with_suffix(".wav")
            cmd = [
                "ffmpeg", "-y", "-i", str(path),
                "-ac", "1", "-ar", str(SAMPLE_RATE),
                "-f", "wav", str(wav),
            ]
            proc = subprocess.run(cmd, capture_output=True, timeout=600)
            if proc.returncode != 0 or not wav.is_file():
                err = (proc.stderr or b"")[-400:].decode("utf-8", "replace")
                raise RuntimeError(f"audioni o'qib bo'lmadi: {err}") from None
            try:
                return _read_soundfile(wav)
            finally:
                wav.unlink(missing_ok=True)
    finally:
        path.unlink(missing_ok=True)


def wav_bytes(audio: np.ndarray, sample_rate: int = SAMPLE_RATE) -> bytes:
    import soundfile as sf

    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
    peak = float(np.max(np.abs(arr))) if arr.size else 0.0
    if peak > 1.0:
        arr = (arr / peak).astype(np.float32)
    buf = io.BytesIO()
    sf.write(buf, arr, int(sample_rate), format="WAV", subtype="PCM_16")
    return buf.getvalue()
