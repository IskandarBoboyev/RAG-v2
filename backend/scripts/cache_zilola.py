"""Qisqa Zilola iboralarini bir marta sintez qilib frontend keshiga yozadi.

ai-tts-s3 javob bermasa fayl yozilmaydi.
"""

from __future__ import annotations

import base64
import os
import sys
from pathlib import Path

import httpx

from app.services.uz_tts_normalizer import normalize_for_tts

TTS_URL = os.getenv("TTS_URL", "http://192.168.1.90:8024/tts/synthesize")
OUT = Path(__file__).resolve().parents[2] / "frontend" / "public" / "audio" / "zilola"

PHRASES = {
    "greet.wav": "Assalomu alaykum, eshitaman. Qanday ma'lumot olishni xohlaysiz?",
    "again-1.wav": "Eshitaman, marhamat",
    "again-2.wav": "Yana qanday savolingiz bor?",
    "again-3.wav": "Labbay, davom eting",
    "silence-1.wav": "Kechirasiz, ovozingiz eshitilmadi. Savolingizni qayta ayta olasizmi?",
    "silence-2.wav": "Hozircha kutish rejimiga o'tdim. Kerak bo'lsam 'Agent' deb chaqiring",
    "unclear.wav": "Uzr, aniq tushuna olmadim. Yana bir marta sekinroq ayta olasizmi?",
}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    failed = False
    with httpx.Client(timeout=60) as client:
        for name, text in PHRASES.items():
            try:
                res = client.post(TTS_URL, json={"text": normalize_for_tts(text), "voice": "Zilola"})
                body = res.json() if "json" in res.headers.get("content-type", "") else {}
            except Exception as exc:
                print(f"{name}: {type(exc).__name__}: {exc}")
                failed = True
                continue
            audio = body.get("audio_wav_base64") if isinstance(body, dict) else None
            if res.status_code >= 300 or not isinstance(audio, str) or not audio:
                detail = body.get("detail") if isinstance(body, dict) else res.status_code
                print(f"{name}: sintez boʻlmadi ({detail})")
                failed = True
                continue
            raw = base64.b64decode(audio)
            if len(raw) < 44 or raw[:4] != b"RIFF":
                print(f"{name}: WAV emas")
                failed = True
                continue
            (OUT / name).write_bytes(raw)
            print(f"{name}: {len(raw)} bayt")
    if failed:
        print("Zilola keshi toʻliq emas. ai-tts-s3 ulanmagan boʻlishi mumkin:", TTS_URL)
        return 1
    print("Kesh tayyor:", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
