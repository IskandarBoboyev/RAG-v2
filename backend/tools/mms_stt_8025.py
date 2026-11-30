#!/usr/bin/env python3
"""Oflayn Multilingual STT (:8025) — facebook/mms-1b-all (CTC).

DeepFilterNet3 YO‘Q. Internetdan model tortilmaydi (local_files_only=True).
MMS_MODEL_DIR da vazn yo‘q bo‘lsa — yuklashga urinmasdan missing_files qaytaradi.
"""

from __future__ import annotations

import array
import glob
import json
import math
import os
import struct
import tempfile
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib import parse

# NVIDIA wheel libs (cu13) — torch importidan OLDIN
_sp = Path(os.environ.get("MMS_VENV", "/mnt/lexar-data/models/mms-stt-venv")) / "lib" / "python3.11" / "site-packages"
_libs = glob.glob(str(_sp / "nvidia" / "*" / "lib"))
if _libs:
    os.environ["LD_LIBRARY_PATH"] = ":".join(_libs) + ":" + os.environ.get("LD_LIBRARY_PATH", "")

PORT = int(os.environ.get("STT8025_PORT", "8025"))
MMS_MODEL_DIR = Path(os.environ.get("MMS_MODEL_DIR", "/mnt/lexar-data/models/mms-1b-all"))
SILERO_VAD = Path(
    os.environ.get(
        "SILERO_VAD_PATH",
        "/mnt/lexar-data/Projects/Tarjimon/TArjimon/models/extra-s3-models/vad/silero/silero_vad.jit",
    )
)
MIN_SPEECH_MS = 350
MIN_PAUSE_MS = 400
TARGET_CHUNK_SEC = (5.0, 12.0)
MEAN_PROB_MIN = 0.35

# HF facebook/mms-1b-all adapter id lari (pes→fas, uzn→uzb-script_latin)
LANG_TO_ADAPTER = {
    "tg": "tgk", "tgk": "tgk", "tj": "tgk", "tajik": "tgk", "tojik": "tgk",
    "fa": "fas", "fas": "fas", "pes": "fas", "prs": "fas", "dari": "fas", "per": "fas",
    "kk": "kaz", "kaz": "kaz",
    "ky": "kir", "kir": "kir",
    "tk": "tuk-script_latin", "tuk": "tuk-script_latin", "tuk-script_latin": "tuk-script_latin",
    "ru": "rus", "rus": "rus",
    "uz": "uzb-script_latin", "uzn": "uzb-script_latin", "uzb": "uzb-script_latin",
    "uzb-script_latin": "uzb-script_latin",
    "auto": "tgk", "": "tgk",
}
ADAPTERS_READY = ("tgk", "fas", "kaz", "kir", "tuk-script_latin", "rus", "uzb-script_latin")

REQUIRED_CORE = (
    "config.json",
    "preprocessor_config.json",
    "tokenizer_config.json",
)

_lock = threading.Lock()
_model = None
_processor = None
_current_lang = ""
_device = "cpu"
_load_error = ""
_missing: list[str] = []
_vad_model = None


def _find_root(root: Path) -> Path | None:
    if not root.is_dir():
        return None
    if (root / "config.json").is_file():
        return root
    snaps = sorted(root.glob("snapshots/*/config.json"))
    if snaps:
        return snaps[-1].parent
    nested = list(root.rglob("config.json"))
    return nested[0].parent if nested else None


def _inventory(root: Path | None) -> list[str]:
    missing: list[str] = []
    base = root if root is not None else MMS_MODEL_DIR
    if not MMS_MODEL_DIR.is_dir():
        missing.append("MMS_MODEL_DIR papkasi yo‘q: " + str(MMS_MODEL_DIR))
    scan = root if root is not None and root.is_dir() else (MMS_MODEL_DIR if MMS_MODEL_DIR.is_dir() else None)
    if scan is None:
        missing.extend([
            "config.json",
            "preprocessor_config.json",
            "tokenizer_config.json",
            "pytorch_model.bin|model.safetensors",
            "adapter:tgk", "adapter:pes", "adapter:kaz", "adapter:kir",
            "adapter:tuk", "adapter:rus", "adapter:uzn-script_latin",
        ])
        return missing
    for name in REQUIRED_CORE:
        if not (scan / name).is_file() and not any(scan.rglob(name)):
            missing.append(str(scan / name))
    has_weight = (
        any(scan.glob("pytorch_model.bin*"))
        or any(scan.glob("model.safetensors*"))
        or any(scan.rglob("pytorch_model.bin"))
        or any(scan.rglob("model.safetensors"))
    )
    if not has_weight:
        missing.append(str(scan / "pytorch_model.bin") + " | " + str(scan / "model.safetensors"))
    for adapter in ADAPTERS_READY:
        if not (scan / f"adapter.{adapter}.safetensors").is_file() and not (scan / f"adapter.{adapter}.bin").is_file():
            hits = list(scan.glob(f"**/*{adapter}*"))
            if not hits:
                missing.append(str(scan / f"adapter.{adapter}.safetensors"))
    return missing

def _vram_mb() -> int | None:
    try:
        import torch

        if not torch.cuda.is_available():
            return None
        free, total = torch.cuda.mem_get_info(0)
        return int((total - free) / (1024 * 1024))
    except Exception:
        try:
            import subprocess

            out = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                text=True,
                timeout=3,
            )
            return int(out.strip().splitlines()[0])
        except Exception:
            return None


def _map_lang(raw: str) -> tuple[str, str]:
    key = (raw or "tg").strip().lower()
    adapter = LANG_TO_ADAPTER.get(key, LANG_TO_ADAPTER.get(key[:2], "tgk"))
    # detected language iso-ish
    rev = {
        "tgk": "tg", "fas": "fa", "pes": "fa", "kaz": "kk", "kir": "ky",
        "tuk": "tk", "tuk-script_latin": "tk", "rus": "ru",
        "uzn-script_latin": "uz", "uzb-script_latin": "uz",
    }
    return rev.get(adapter, "tg"), adapter


def refresh_missing() -> list[str]:
    global _missing
    root = _find_root(MMS_MODEL_DIR)
    _missing = _inventory(root)
    return _missing


def model_ready() -> bool:
    return not refresh_missing()


def _ensure_model(adapter: str) -> None:
    global _model, _processor, _current_lang, _device, _load_error
    if _missing:
        raise FileNotFoundError("MMS vaznlari yetishmayapti: " + ", ".join(_missing[:8]))
    import torch
    from transformers import AutoProcessor, Wav2Vec2ForCTC

    root = _find_root(MMS_MODEL_DIR)
    assert root is not None
    with _lock:
        if _model is not None and _current_lang == adapter:
            return
        _device = "cuda" if torch.cuda.is_available() else "cpu"
        dtype = torch.float16 if _device == "cuda" else torch.float32
        if _model is not None and _current_lang != adapter:
            try:
                _processor = AutoProcessor.from_pretrained(str(root), target_lang=adapter, local_files_only=True)
                _model.load_adapter(adapter)
                try:
                    _processor.tokenizer.set_target_lang(adapter)
                except Exception:
                    pass
                # load_adapter ba’zan float32 qaytaradi — Half/Float xatosini yopamiz
                _model.to(device=_device, dtype=dtype)
                _current_lang = adapter
                return
            except Exception as exc:
                _load_error = str(exc)[:200]
                _model = None
                _processor = None
        processor = AutoProcessor.from_pretrained(str(root), target_lang=adapter, local_files_only=True)
        model = Wav2Vec2ForCTC.from_pretrained(
            str(root),
            target_lang=adapter,
            ignore_mismatched_sizes=True,
            local_files_only=True,
            torch_dtype=dtype,
        )
        try:
            model.load_adapter(adapter)
        except Exception:
            pass
        try:
            processor.tokenizer.set_target_lang(adapter)
        except Exception:
            pass
        model.eval()
        model.to(device=_device, dtype=dtype)
        _processor = processor
        _model = model
        _current_lang = adapter
        _load_error = ""

def _read_wav_mono16k(path: Path) -> tuple[list[float], int]:
    with wave.open(str(path), "rb") as handle:
        rate = handle.getframerate() or 16000
        channels = handle.getnchannels() or 1
        width = handle.getsampwidth() or 2
        frames = handle.readframes(handle.getnframes())
    if width == 2:
        raw = array.array("h")
        raw.frombytes(frames)
        samples = [s / 32768.0 for s in raw]
    else:
        # fallback: treat as unsigned 8-bit
        samples = [(b - 128) / 128.0 for b in frames]
    if channels > 1:
        mono = []
        for i in range(0, len(samples), channels):
            chunk = samples[i:i + channels]
            mono.append(sum(chunk) / max(1, len(chunk)))
        samples = mono
    if rate != 16000 and samples:
        # linear resample
        ratio = 16000 / float(rate)
        out_len = max(1, int(len(samples) * ratio))
        resampled = []
        for i in range(out_len):
            src = i / ratio
            left = int(src)
            right = min(left + 1, len(samples) - 1)
            frac = src - left
            resampled.append(samples[left] * (1 - frac) + samples[right] * frac)
        samples = resampled
        rate = 16000
    return samples, rate


def _rms_vad(samples: list[float], rate: int = 16000) -> list[tuple[float, float]]:
    """Adaptiv energiya VAD → 5–12 s nutq bo‘laklari. Jimlik modelga yuborilmaydi."""
    if not samples:
        return []
    win = max(1, int(rate * 0.03))
    energies = []
    for i in range(0, len(samples), win):
        chunk = samples[i:i + win]
        if not chunk:
            continue
        energies.append(math.sqrt(sum(x * x for x in chunk) / len(chunk)))
    if not energies:
        return []
    sorted_e = sorted(energies)
    noise = sorted_e[max(0, int(len(sorted_e) * 0.2))] or 1e-6
    thr = max(0.01, noise * 2.5)
    min_speech = max(1, int((MIN_SPEECH_MS / 1000.0) * rate / win))
    min_pause = max(1, int((MIN_PAUSE_MS / 1000.0) * rate / win))
    regions: list[tuple[int, int]] = []
    start = None
    silence = 0
    for idx, e in enumerate(energies):
        if e >= thr:
            if start is None:
                start = idx
            silence = 0
        elif start is not None:
            silence += 1
            if silence >= min_pause:
                end = idx - silence + 1
                if end - start >= min_speech:
                    regions.append((start, end))
                start = None
                silence = 0
    if start is not None and len(energies) - start >= min_speech:
        regions.append((start, len(energies)))

    # merge into 5–12s chunks
    sec_per = win / float(rate)
    spans: list[tuple[float, float]] = []
    for a, b in regions:
        s = a * sec_per
        e = b * sec_per
        if spans and s - spans[-1][1] < 0.35 and (e - spans[-1][0]) <= TARGET_CHUNK_SEC[1]:
            spans[-1] = (spans[-1][0], e)
        else:
            spans.append((s, e))
    # split overlong
    final: list[tuple[float, float]] = []
    for s, e in spans:
        dur = e - s
        if dur <= TARGET_CHUNK_SEC[1]:
            if dur >= TARGET_CHUNK_SEC[0] * 0.5 or dur >= MIN_SPEECH_MS / 1000.0:
                final.append((round(s, 3), round(e, 3)))
            continue
        step = TARGET_CHUNK_SEC[1]
        t = s
        while t < e:
            final.append((round(t, 3), round(min(e, t + step), 3)))
            t += step
    return final


def _silero_or_rms(samples: list[float], rate: int) -> list[tuple[float, float]]:
    """Silero JIT mavjud bo‘lsa urinadi; aks holda adaptiv RMS VAD (oflayn)."""
    global _vad_model
    if SILERO_VAD.is_file():
        try:
            import torch

            if _vad_model is None:
                _vad_model = torch.jit.load(str(SILERO_VAD), map_location="cpu")
                _vad_model.eval()
            # JIT API versiyaga bog‘liq — barqarorlik uchun RMS asosiy
            _ = (_vad_model, torch, samples, rate)
        except Exception:
            pass
    return _rms_vad(samples, rate)

def _decode_segment(samples: list[float], start: float, end: float, rate: int = 16000) -> dict:
    import torch

    assert _model is not None and _processor is not None
    i0 = max(0, int(start * rate))
    i1 = min(len(samples), int(end * rate))
    piece = samples[i0:i1]
    if len(piece) < int(0.2 * rate):
        return {"start": start, "end": end, "text": "", "confidence": 0.0}
    peak = max(abs(x) for x in piece) or 1.0
    if peak > 1.0:
        piece = [x / peak for x in piece]
    inputs = _processor(piece, sampling_rate=rate, return_tensors="pt", padding=True)
    dtype = next(_model.parameters()).dtype
    device = next(_model.parameters()).device
    values = inputs.input_values.to(device=device, dtype=dtype)
    mask = getattr(inputs, "attention_mask", None)
    with torch.inference_mode():
        if mask is not None:
            logits = _model(values, attention_mask=mask.to(device=device)).logits
        else:
            logits = _model(values).logits
        probs = torch.nn.functional.softmax(logits, dim=-1)
        pred = torch.argmax(logits, dim=-1)
        # mean non-blank confidence
        blank = 0
        try:
            blank = int(getattr(_processor.tokenizer, "pad_token_id", 0) or 0)
        except Exception:
            blank = 0
        token_probs = probs[0].max(dim=-1).values
        ids = pred[0]
        non_blank = token_probs[ids != blank]
        mean_prob = float(non_blank.mean().item()) if non_blank.numel() else 0.0
        text = _processor.batch_decode(pred)[0]
    text = (text or "").strip()
    # Anti-garbage: 1–2 random chars / low confidence → drop
    letters = [c for c in text if c.isalnum()]
    if not text or len(letters) <= 2 or mean_prob < MEAN_PROB_MIN:
        return {"start": start, "end": end, "text": "", "confidence": round(mean_prob, 4)}
    return {"start": start, "end": end, "text": text, "confidence": round(mean_prob, 4)}


def transcribe_file(path: Path, language: str) -> dict:
    detected, adapter = _map_lang(language)
    if _missing:
        return {
            "text": "",
            "detected_language": detected,
            "adapter": adapter,
            "confidence": 0.0,
            "segments": [],
            "low_confidence": True,
            "missing_files": list(_missing),
            "model": "mms-1b-all",
        }
    _ensure_model(adapter)
    samples, rate = _read_wav_mono16k(path)
    spans = _silero_or_rms(samples, rate)
    if not spans and samples:
        # butun audio juda qisqa nutq — bitta bo‘lak sifatida urin
        dur = len(samples) / float(rate or 16000)
        if dur >= MIN_SPEECH_MS / 1000.0:
            spans = [(0.0, round(dur, 3))]
    segments = []
    with _lock:
        for start, end in spans:
            seg = _decode_segment(samples, start, end, rate)
            if seg.get("text"):
                segments.append(seg)
    text = " ".join(s["text"] for s in segments).strip()
    confs = [float(s.get("confidence") or 0) for s in segments]
    mean_c = sum(confs) / len(confs) if confs else 0.0
    low = not text
    return {
        "text": text,
        "detected_language": detected,
        "adapter": adapter,
        "confidence": round(mean_c, 4),
        "segments": segments,
        "low_confidence": low,
        "model": "mms-1b-all",
        "device": _device,
    }


def _parse_multipart(handler: BaseHTTPRequestHandler) -> tuple[bytes, str, str, bool]:
    ctype = handler.headers.get("Content-Type", "")
    length = int(handler.headers.get("Content-Length") or 0)
    raw = handler.rfile.read(length) if length else b""
    language = "tg"
    filename = "audio.wav"
    auto_denoise = False
    file_bytes = b""
    if "boundary=" not in ctype:
        return raw, filename, language, auto_denoise
    boundary = ctype.split("boundary=", 1)[1].strip().encode()
    for part in raw.split(b"--" + boundary):
        if b"Content-Disposition:" not in part:
            continue
        head, _, body = part.partition(b"\r\n\r\n")
        body = body.rstrip(b"\r\n")
        if body.endswith(b"--"):
            body = body[:-2]
        header = head.decode("utf-8", "ignore")
        if 'name="language"' in header:
            language = body.decode("utf-8", "ignore").strip() or "tg"
        elif 'name="auto_denoise"' in header:
            auto_denoise = body.decode("utf-8", "ignore").strip().lower() in {"1", "true", "yes", "on"}
        elif 'name="file"' in header:
            if "filename=" in header:
                filename = header.split("filename=", 1)[1].strip().strip('"') or "audio.wav"
            file_bytes = body
    return file_bytes, filename, language, auto_denoise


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
        if parse.urlparse(self.path).path != "/health":
            self._send(404, {"detail": "Topilmadi"})
            return
        missing = refresh_missing()
        ready = not missing
        self._send(200, {
            "status": "ok" if ready else "degraded",
            "model": "mms-1b-all",
            "device": _device if (_device and ready) else ("cuda" if Path("/dev/nvidia0").exists() else "cpu"),
            "vram_mb": _vram_mb(),
            "model_dir": str(MMS_MODEL_DIR),
            "ready": ready,
            "adapters": list(ADAPTERS_READY),
            "missing_files": missing,
            "load_error": _load_error or None,
            "adapter": _current_lang or None,
        })

    def do_POST(self) -> None:
        path = parse.urlparse(self.path).path
        if path not in {"/transcribe", "/stt/transcribe"}:
            self._send(404, {"detail": "Topilmadi"})
            return
        try:
            payload, filename, language, _auto_denoise = _parse_multipart(self)
        except Exception as exc:  # noqa: BLE001
            self._send(400, {"detail": "Multipart o‘qilmadi: " + str(exc)[:160]})
            return
        if not payload:
            self._send(400, {"detail": "Audio yo‘q"})
            return
        refresh_missing()
        suffix = Path(filename).suffix or ".wav"
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
        try:
            tmp.write(payload)
            tmp.close()
            result = transcribe_file(Path(tmp.name), language)
        except FileNotFoundError as exc:
            detected, adapter = _map_lang(language)
            self._send(503, {
                "text": "",
                "detected_language": detected,
                "adapter": adapter,
                "confidence": 0.0,
                "segments": [],
                "low_confidence": True,
                "missing_files": list(_missing),
                "detail": str(exc)[:300],
                "model": "mms-1b-all",
            })
            return
        except Exception as exc:  # noqa: BLE001
            self._send(500, {"detail": str(exc)[:240], "model": "mms-1b-all"})
            return
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        self._send(200, result)


if __name__ == "__main__":
    missing = refresh_missing()
    print(json.dumps({
        "listening": "0.0.0.0:" + str(PORT),
        "model": "mms-1b-all",
        "model_dir": str(MMS_MODEL_DIR),
        "ready": not missing,
        "missing_files": missing,
    }, ensure_ascii=False))
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
