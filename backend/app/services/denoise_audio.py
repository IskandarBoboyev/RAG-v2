"""Loyihadagi mavjud Denoise (:8021 resemble-enhance) — STT oldidan avtomatik.

DeepFilterNet3 ISHLATILMAYDI. Manba: DENOISE_URL → S3 ai-denoise-vad-s3.
"""

from __future__ import annotations

import base64
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

import httpx

logger = logging.getLogger("denoise_audio")

DENOISE_URL = os.getenv("DENOISE_URL", "http://192.168.1.90:8021/process")
AUDIO_EXT = {".wav", ".mp3", ".ogg", ".m4a", ".flac", ".aac", ".webm", ".mp4", ".mkv", ".mov", ".avi", ".m4v"}


def _ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    for candidate in (
        os.getenv("LINGVO_FFMPEG", ""),
        str(Path.home() / "lingvo" / "bin" / "ffmpeg"),
        "/home/admin1/lingvo/bin/ffmpeg",
    ):
        if candidate and Path(candidate).is_file():
            return candidate
    return ""


def to_pcm16_mono_16k(src: Path, dest: Path) -> Path:
    """Har qanday audio/video → 16 kHz mono 16-bit PCM WAV."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.resolve() == dest.resolve() and src.suffix.lower() == ".wav":
        # allaqachon wav bo‘lsa ham 16k mono ga keltiramiz
        pass
    ffmpeg = _ffmpeg()
    if not ffmpeg:
        if src.is_file() and src.suffix.lower() == ".wav":
            if src.resolve() != dest.resolve():
                shutil.copy2(src, dest)
            return dest
        raise RuntimeError("ffmpeg topilmadi")
    proc = subprocess.run(
        [ffmpeg, "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dest)],
        capture_output=True,
        timeout=180,
        check=False,
    )
    if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size < 44:
        err = (proc.stderr or b"").decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(err[-1][:180] if err else "16k WAV ga aylantirilmadi")
    return dest


def denoise_for_stt(audio_path: Path | str, *, cache_dir: Path | None = None) -> tuple[Path, dict]:
    """STT oldidan mavjud :8021 Denoise.

    Qaytaradi: (denoised_or_fallback_wav, meta)
    meta: {ok, ms, backend, warning, source}
    Asl fayl o‘zgarmaydi; tozalangan .clean.wav / cache ga yoziladi.
    Denoise javob bermasa — 16 kHz mono WAV bilan davom (pipeline to‘xtamaydi).
    """
    src = Path(audio_path)
    meta: dict = {"ok": False, "ms": 0, "backend": "", "warning": "", "source": str(src)}
    if not src.is_file():
        meta["warning"] = "audio topilmadi"
        return src, meta

    work = Path(cache_dir) if cache_dir else src.parent
    work.mkdir(parents=True, exist_ok=True)
    pcm = work / (src.stem + ".stt16k.wav")
    clean = work / (src.stem + ".clean.wav")

    try:
        to_pcm16_mono_16k(src, pcm)
    except Exception as exc:  # noqa: BLE001
        meta["warning"] = "16k tayyorlash: " + str(exc)[:160]
        logger.warning("denoise_for_stt pcm: %s", exc)
        return src, meta

    url = os.getenv("DENOISE_URL", DENOISE_URL)
    t0 = time.perf_counter()
    try:
        with pcm.open("rb") as handle:
            with httpx.Client(timeout=httpx.Timeout(connect=3.0, read=120.0, write=60.0, pool=3.0)) as client:
                res = client.post(url, files={"file": (pcm.name, handle, "audio/wav")})
        meta["ms"] = int((time.perf_counter() - t0) * 1000)
        if res.status_code != 200:
            meta["warning"] = "Denoise HTTP " + str(res.status_code)
            return pcm, meta
        body = res.json() if "json" in res.headers.get("content-type", "") else {}
        info = body.get("denoise") if isinstance(body, dict) else None
        backend = str(info.get("backend") or "") if isinstance(info, dict) else ""
        if backend and backend != "resemble-denoise":
            meta["warning"] = "Denoise backend mos emas: " + backend
            return pcm, meta
        raw = body.get("audio_wav_base64") if isinstance(body, dict) else ""
        if not isinstance(raw, str) or not raw:
            meta["warning"] = "Denoise audio qaytarmadi"
            return pcm, meta
        wav = base64.b64decode(raw)
        if len(wav) < 44 or wav[:4] != b"RIFF":
            meta["warning"] = "Denoise WAV yaroqsiz"
            return pcm, meta
        clean.write_bytes(wav)
        # natijani yana 16k mono PCM ga barqarorlashtirish
        try:
            to_pcm16_mono_16k(clean, clean)
        except Exception:
            pass
        meta["ok"] = True
        meta["backend"] = backend or "resemble-denoise"
        return clean, meta
    except Exception as exc:  # noqa: BLE001
        meta["ms"] = int((time.perf_counter() - t0) * 1000)
        meta["warning"] = "Denoise xato: " + str(exc)[:160]
        logger.warning("denoise_for_stt: %s", exc)
        return pcm, meta
