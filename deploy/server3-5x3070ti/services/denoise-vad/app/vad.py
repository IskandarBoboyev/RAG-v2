"""Silero VAD. Yuklash tartibi summarizatsiya-v2 vad_cascade.py bilan bir xil:
jit → lokal torch.hub → silero_vad paketi. Model yo'q bo'lsa energiya VAD.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

import numpy as np

from app.config import (
    SAMPLE_RATE,
    SILERO_VAD_DIR,
    VAD_MIN_SILENCE_MS,
    VAD_SPEECH_PAD_MS,
    VAD_THRESHOLD,
)

logger = logging.getLogger(__name__)


def silero_disk_ready(root: Path | None = None) -> bool:
    base = Path(root or SILERO_VAD_DIR)
    if not base.is_dir():
        return False
    names = ("silero_vad.jit", "silero_vad.onnx", "hubconf.py", "model.jit")
    if any((base / name).exists() for name in names):
        return True
    return any(base.rglob("silero_vad.jit")) or any(base.rglob("hubconf.py"))


class SileroVad:
    def __init__(self) -> None:
        self.model_dir = SILERO_VAD_DIR
        self.device = "cpu"
        self._lock = threading.Lock()
        self._model = None
        self._get_speech_timestamps = None
        self._backend: str | None = None
        self._error: str | None = None

    @property
    def ready(self) -> bool:
        return self._model is not None and self._get_speech_timestamps is not None

    def status(self) -> dict:
        return {
            "ready": self.ready,
            "disk_ready": silero_disk_ready(self.model_dir),
            "model_dir": str(self.model_dir),
            "backend": self._backend,
            "sample_rate": SAMPLE_RATE,
            "min_silence_ms": VAD_MIN_SILENCE_MS,
            "speech_pad_ms": VAD_SPEECH_PAD_MS,
            "threshold": VAD_THRESHOLD,
            "error": self._error,
        }

    def ensure_loaded(self) -> None:
        if self.ready:
            return
        with self._lock:
            if self.ready:
                return
            errors: list[str] = []
            for loader in (self._load_jit, self._load_hub, self._load_package):
                try:
                    if loader():
                        logger.info("Silero VAD tayyor: %s", self._backend)
                        return
                except Exception as exc:
                    errors.append(f"{loader.__name__}: {exc}")
            self._error = "; ".join(errors)[:500] or "Silero VAD topilmadi"
            raise FileNotFoundError(self._error)

    def segments(self, audio: np.ndarray) -> tuple[list[dict[str, float]], str]:
        mono = np.asarray(audio, dtype=np.float32).reshape(-1)
        try:
            self.ensure_loaded()
        except Exception as exc:
            logger.warning("Silero VAD yo'q (%s) — energiya VAD", exc)
            return energy_segments(mono), "energy"
        import torch

        wav = torch.from_numpy(mono).float()
        with self._lock:
            raw = self._get_speech_timestamps(
                wav,
                self._model,
                sampling_rate=SAMPLE_RATE,
                threshold=VAD_THRESHOLD,
                min_silence_duration_ms=VAD_MIN_SILENCE_MS,
                speech_pad_ms=VAD_SPEECH_PAD_MS,
                return_seconds=False,
            )
        out: list[dict[str, float]] = []
        for item in raw or []:
            start, end = int(item["start"]), int(item["end"])
            if end <= start:
                continue
            out.append({
                "start": round(start / SAMPLE_RATE, 3),
                "end": round(end / SAMPLE_RATE, 3),
            })
        return out, self._backend or "silero"

    def _load_jit(self) -> bool:
        import torch

        candidates = [
            self.model_dir / "silero_vad.jit",
            self.model_dir / "model.jit",
            *sorted(self.model_dir.glob("*.jit")),
        ]
        path = next((p for p in candidates if p.is_file()), None)
        if path is None:
            return False
        model = torch.jit.load(str(path), map_location=self.device)
        model.eval()
        self._model = model
        self._get_speech_timestamps = self._timestamps_from_jit
        self._backend = f"jit:{path.name}"
        return True

    def _load_hub(self) -> bool:
        import torch

        hub_root = self.model_dir
        if not (hub_root / "hubconf.py").is_file():
            nested = list(hub_root.glob("**/hubconf.py"))
            if not nested:
                return False
            hub_root = nested[0].parent
        model, utils = torch.hub.load(
            repo_or_dir=str(hub_root),
            model="silero_vad",
            source="local",
            force_reload=False,
            onnx=False,
            trust_repo=True,
        )
        getter = utils[0] if isinstance(utils, (tuple, list)) else utils.get_speech_timestamps
        self._model = model
        self._get_speech_timestamps = getter
        self._backend = f"hub:{hub_root.name}"
        return True

    def _load_package(self) -> bool:
        try:
            from silero_vad import get_speech_timestamps, load_silero_vad
        except ImportError:
            return False
        self._model = load_silero_vad()
        self._get_speech_timestamps = get_speech_timestamps
        self._backend = "silero_vad_package"
        return True

    def _timestamps_from_jit(self, wav, model, **kwargs):
        import torch

        sampling_rate = int(kwargs.get("sampling_rate") or SAMPLE_RATE)
        threshold = float(kwargs.get("threshold") or VAD_THRESHOLD)
        min_silence = int(kwargs.get("min_silence_duration_ms") or VAD_MIN_SILENCE_MS)
        pad_ms = int(kwargs.get("speech_pad_ms") or VAD_SPEECH_PAD_MS)
        window = 512 if sampling_rate == 16000 else 256
        audio = wav.squeeze().float() if isinstance(wav, torch.Tensor) else torch.as_tensor(wav).squeeze().float()
        if audio.numel() < window:
            return []
        probs: list[float] = []
        with torch.inference_mode():
            for i in range(0, audio.numel() - window + 1, window):
                chunk = audio[i : i + window]
                try:
                    out = model(chunk, sampling_rate)
                except TypeError:
                    out = model(chunk.unsqueeze(0), torch.tensor(sampling_rate))
                if isinstance(out, (tuple, list)):
                    out = out[0]
                probs.append(float(torch.as_tensor(out).reshape(-1)[0]))
        speech = [p >= threshold for p in probs]
        min_silence_windows = max(1, int(min_silence / (1000 * window / sampling_rate)))
        pad_samples = int(pad_ms * sampling_rate / 1000)
        segments: list[dict[str, int]] = []
        start_i: int | None = None
        silence_run = 0
        for i, is_speech in enumerate(speech):
            if is_speech:
                if start_i is None:
                    start_i = i
                silence_run = 0
            elif start_i is not None:
                silence_run += 1
                if silence_run >= min_silence_windows:
                    end_i = i - silence_run + 1
                    segments.append({
                        "start": max(0, start_i * window - pad_samples),
                        "end": min(int(audio.numel()), end_i * window + pad_samples),
                    })
                    start_i = None
                    silence_run = 0
        if start_i is not None:
            segments.append({
                "start": max(0, start_i * window - pad_samples),
                "end": min(int(audio.numel()), len(speech) * window + pad_samples),
            })
        return segments


def energy_segments(audio: np.ndarray, frame_ms: int = 30, threshold_db: float = -40.0) -> list[dict[str, float]]:
    """Silero yo'q bo'lsa — studio_audio_pipeline._energy_vad_trim bilan bir xil chegara."""
    mono = np.asarray(audio, dtype=np.float32).reshape(-1)
    if mono.size == 0:
        return []
    frame = max(1, int(SAMPLE_RATE * frame_ms / 1000))
    energies: list[float] = []
    for i in range(0, mono.size, frame):
        chunk = mono[i : i + frame]
        if chunk.size == 0:
            continue
        rms = float(np.sqrt(np.mean(np.square(chunk)) + 1e-12))
        energies.append(20.0 * np.log10(rms))
    if not energies:
        return []
    peak = float(np.max(energies))
    p20 = float(np.percentile(energies, 20))
    adaptive = max(threshold_db, peak - 18.0, p20 + 6.0)
    thr = min(adaptive, peak - 3.0) if peak > threshold_db else threshold_db
    flags = [e >= thr for e in energies]
    min_sil = max(1, int(VAD_MIN_SILENCE_MS / frame_ms))
    pad = int(VAD_SPEECH_PAD_MS * SAMPLE_RATE / 1000)
    spans: list[tuple[int, int]] = []
    start_i: int | None = None
    sil_run = 0
    for i, is_speech in enumerate(flags):
        if is_speech:
            if start_i is None:
                start_i = i
            sil_run = 0
        elif start_i is not None:
            sil_run += 1
            if sil_run >= min_sil:
                end_i = i - sil_run + 1
                s0 = max(0, start_i * frame - pad)
                s1 = min(mono.size, end_i * frame + pad)
                if s1 > s0:
                    spans.append((s0, s1))
                start_i = None
                sil_run = 0
    if start_i is not None:
        s0 = max(0, start_i * frame - pad)
        s1 = min(mono.size, len(flags) * frame + pad)
        if s1 > s0:
            spans.append((s0, s1))
    return [{"start": round(a / SAMPLE_RATE, 3), "end": round(b / SAMPLE_RATE, 3)} for a, b in spans]


silero_vad = SileroVad()
