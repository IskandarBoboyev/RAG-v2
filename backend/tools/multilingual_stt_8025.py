#!/usr/bin/env python3
"""Multilingual STT mikroservisi (:8025) — oflayn.

1) WHISPER_MODEL_DIR da model.bin bo‘lsa → faster-whisper (int8)
2) Aks holda → 192.168.1.90:8022 kop-tilli-v1 (GigaAM) LAN ko‘prigi
"""

from __future__ import annotations

import json
import os
import tempfile
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib import error, parse, request

PORT = int(os.environ.get("STT8025_PORT", "8025"))
UPSTREAM = os.environ.get("STT8025_UPSTREAM", "http://192.168.1.90:8022/stt/transcribe").rstrip("/")
UPSTREAM_MODEL = os.environ.get("STT8025_UPSTREAM_MODEL", "kop-tilli-v1")
MODEL_CANDIDATES = [
    os.environ.get("WHISPER_MODEL_DIR", "").strip(),
    "/mnt/lexar-data/models/whisper-tg-ct2",
    "/mnt/lexar-data/models/faster-whisper-large-v3",
    "/mnt/lexar-data/models/faster-whisper",
    "/mnt/lexar-data/summarizatsiya-v2/summarizatsiya-v2/models/ASR modellar/whisper-tg-ct2",
    "/mnt/lexar-data/summarizatsiya-v2/summarizatsiya-v2/models/ASR modellar/faster-whisper-large-v3",
]

_whisper = None
_whisper_dir = ""
_whisper_err = ""
_mode = "upstream"


def _find_whisper_dir() -> Path | None:
    for raw in MODEL_CANDIDATES:
        if not raw:
            continue
        path = Path(raw)
        if path.is_dir() and any(path.glob("model.bin*")):
            return path
    return None


def _try_load_whisper() -> None:
    global _whisper, _whisper_dir, _whisper_err, _mode
    found = _find_whisper_dir()
    if not found:
        _mode = "upstream"
        _whisper_err = "model.bin topilmadi · kop-tilli-v1 upstream"
        return
    try:
        from faster_whisper import WhisperModel  # type: ignore

        _whisper = WhisperModel(
            str(found),
            device=os.environ.get("WHISPER_DEVICE", "cuda"),
            device_index=int(os.environ.get("WHISPER_DEVICE_INDEX", "0")),
            compute_type=os.environ.get("WHISPER_COMPUTE_TYPE", "int8"),
            local_files_only=True,
        )
        _whisper_dir = str(found)
        _mode = "faster-whisper"
        _whisper_err = ""
    except Exception as exc:  # noqa: BLE001
        _whisper = None
        _whisper_dir = str(found)
        _mode = "upstream"
        _whisper_err = str(exc)[:240]


def _wav_duration(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as handle:
            frames = handle.getnframes()
            rate = handle.getframerate() or 1
            return max(0.1, frames / float(rate))
    except Exception:
        return 0.0


def _map_lang(raw: str) -> str:
    value = (raw or "auto").strip().lower()
    aliases = {
        "tg": "tg", "tgk": "tg", "tj": "tg", "tajik": "tg", "tojik": "tg",
        "fa": "fa", "fas": "fa", "pes": "fa", "dari": "fa", "per": "fa",
        "ru": "ru", "kk": "kk", "ky": "ky", "tk": "tk", "uz": "uz",
        "auto": "auto", "": "auto",
    }
    return aliases.get(value, value if len(value) == 2 else "auto")


def _upstream_once(path: Path, language: str, model: str) -> dict:
    boundary = "----stt8025"
    lang = language if language != "auto" else ""
    fields = [(b"model", model.encode())]
    if lang:
        fields.append((b"language", lang.encode()))
    body = bytearray()
    for name, value in fields:
        body.extend(b"--" + boundary.encode() + b"\r\n")
        body.extend(b'Content-Disposition: form-data; name="' + name + b'"\r\n\r\n')
        body.extend(value + b"\r\n")
    data = path.read_bytes()
    body.extend(b"--" + boundary.encode() + b"\r\n")
    body.extend(
        b'Content-Disposition: form-data; name="file"; filename="'
        + path.name.encode()
        + b'"\r\nContent-Type: audio/wav\r\n\r\n'
    )
    body.extend(data)
    body.extend(b"\r\n--" + boundary.encode() + b"--\r\n")
    req = request.Request(
        UPSTREAM,
        data=bytes(body),
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
        method="POST",
    )
    with request.urlopen(req, timeout=180) as response:
        payload = json.loads(response.read().decode())
    text = str(payload.get("text") or "").strip()
    detected = _map_lang(str(payload.get("detected_language") or payload.get("language") or language or "tg"))
    duration = _wav_duration(path)
    segments = payload.get("segments")
    if not isinstance(segments, list) or not segments:
        segments = [{"start": 0.0, "end": round(duration or 4.0, 2), "text": text}] if text else []
    return {
        "text": text,
        "detected_language": detected if detected != "auto" else "tg",
        "segments": segments,
        "model": model,
        "backend": "upstream:" + UPSTREAM,
    }


def _upstream(path: Path, language: str) -> dict:
    models = [UPSTREAM_MODEL, "muqobil-v9", "kop-tilli-v1", "standart-v9"]
    # unique preserve order
    seen = set()
    ordered = []
    for item in models:
        if item and item not in seen:
            seen.add(item)
            ordered.append(item)
    best = {"text": "", "detected_language": language or "tg", "segments": [], "model": UPSTREAM_MODEL, "backend": "upstream:" + UPSTREAM}
    for model in ordered:
        try:
            cand = _upstream_once(path, language, model)
        except Exception:
            continue
        if len(cand.get("text") or "") > len(best.get("text") or ""):
            best = cand
        if len(best.get("text") or "") >= 40:
            break
    return best


def _whisper_transcribe(path: Path, language: str) -> dict:
    assert _whisper is not None
    lang = None if language in {"", "auto"} else language
    # Whisper uses fa for Tajik when tg unsupported on some builds
    if lang == "tg":
        lang_try = ["tg", "fa"]
    else:
        lang_try = [lang]
    best = None
    for item in lang_try:
        segments_iter, info = _whisper.transcribe(
            str(path),
            beam_size=1,
            temperature=0.0,
            vad_filter=True,
            language=item,
            condition_on_previous_text=False,
        )
        segments = [
            {"start": round(seg.start, 3), "end": round(seg.end, 3), "text": (seg.text or "").strip()}
            for seg in segments_iter
            if (seg.text or "").strip()
        ]
        text = " ".join(seg["text"] for seg in segments).strip()
        cand = {
            "text": text,
            "detected_language": getattr(info, "language", item) or item or "tg",
            "segments": segments,
            "model": "faster-whisper",
            "backend": _whisper_dir,
            "language_probability": float(getattr(info, "language_probability", 0) or 0),
        }
        if best is None or len(cand["text"]) > len(best["text"]):
            best = cand
    return best or {"text": "", "detected_language": language or "tg", "segments": [], "model": "faster-whisper"}


def _parse_multipart(handler: BaseHTTPRequestHandler) -> tuple[bytes, str, str]:
    ctype = handler.headers.get("Content-Type", "")
    length = int(handler.headers.get("Content-Length") or 0)
    raw = handler.rfile.read(length) if length else b""
    if "boundary=" not in ctype:
        return raw, "audio.wav", "auto"
    boundary = ctype.split("boundary=", 1)[1].strip().encode()
    language = "auto"
    filename = "audio.wav"
    file_bytes = b""
    for part in raw.split(b"--" + boundary):
        if b"Content-Disposition:" not in part:
            continue
        head, _, body = part.partition(b"\r\n\r\n")
        body = body.rstrip(b"\r\n")
        if body.endswith(b"--"):
            body = body[:-2]
        header = head.decode("utf-8", "ignore")
        if 'name="language"' in header:
            language = body.decode("utf-8", "ignore").strip() or "auto"
        elif 'name="file"' in header:
            if "filename=" in header:
                filename = header.split("filename=", 1)[1].strip().strip('"') or "audio.wav"
            file_bytes = body
    return file_bytes, filename, language


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        return

    def _send(self, code: int, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = parse.urlparse(self.path)
        if parsed.path != "/health":
            self._send(404, {"detail": "Topilmadi"})
            return
        self._send(200, {
            "ok": True,
            "port": PORT,
            "mode": _mode,
            "model_dir": _whisper_dir,
            "upstream": UPSTREAM if _mode == "upstream" else "",
            "detail": _whisper_err or None,
        })

    def do_POST(self) -> None:
        parsed = parse.urlparse(self.path)
        if parsed.path not in {"/transcribe", "/stt/transcribe"}:
            self._send(404, {"detail": "Topilmadi"})
            return
        try:
            payload, filename, language = _parse_multipart(self)
        except Exception as exc:  # noqa: BLE001
            self._send(400, {"detail": "Multipart o‘qilmadi: " + str(exc)[:160]})
            return
        if not payload:
            self._send(400, {"detail": "Audio yo‘q"})
            return
        language = _map_lang(language)
        suffix = Path(filename).suffix or ".wav"
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
        try:
            tmp.write(payload)
            tmp.close()
            path = Path(tmp.name)
            if _whisper is not None:
                result = _whisper_transcribe(path, language)
            else:
                result = _upstream(path, language)
        except error.URLError as exc:
            self._send(502, {"detail": "Upstream ochilmadi: " + str(exc.reason)[:180]})
            return
        except Exception as exc:  # noqa: BLE001
            self._send(500, {"detail": str(exc)[:240]})
            return
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        self._send(200, result)


if __name__ == "__main__":
    _try_load_whisper()
    print(json.dumps({"listening": "0.0.0.0:" + str(PORT), "mode": _mode, "model_dir": _whisper_dir, "err": _whisper_err}, ensure_ascii=False))
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
