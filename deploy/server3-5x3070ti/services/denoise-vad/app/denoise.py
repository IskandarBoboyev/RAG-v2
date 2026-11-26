"""Resemble-Enhance sof denoise(). DeepFilterNet3 bu zanjirda ishlatilmaydi.

Manba: resemble_enhance_service.py + studio_audio_pipeline.py
(mode=denoise, generative enhance o'chiq).
8 GB 3070 Ti uchun to'liq fayl DENOISE_CHUNK_SEC bo'laklarda yuradi.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path

import numpy as np

from app.config import DENOISE_CHUNK_SEC, RESEMBLE_DEVICE, RESEMBLE_ENHANCE_DIR, RESEMBLE_MODE

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

logger = logging.getLogger(__name__)


def resemble_disk_ready(root: Path | None = None) -> bool:
    base = Path(root or RESEMBLE_ENHANCE_DIR)
    if not base.is_dir():
        return False
    direct = [
        base / "ds" / "G" / "default" / "mp_rank_00_model_states.pt",
        base / "enhancer_stage2" / "ds" / "G" / "default" / "mp_rank_00_model_states.pt",
    ]
    if any(p.is_file() and p.stat().st_size > 1_000_000 for p in direct):
        return True
    return any(
        p.is_file() and p.stat().st_size > 1_000_000
        for p in base.rglob("mp_rank_00_model_states.pt")
    )


def resolve_run_dir(root: Path | None = None) -> Path:
    base = Path(root or RESEMBLE_ENHANCE_DIR)
    direct = base / "ds" / "G" / "default" / "mp_rank_00_model_states.pt"
    if direct.is_file():
        return base
    stage2 = base / "enhancer_stage2"
    if (stage2 / "ds" / "G" / "default" / "mp_rank_00_model_states.pt").is_file():
        return stage2
    for weight in sorted(base.rglob("mp_rank_00_model_states.pt")):
        try:
            run_dir = weight.parents[3]
        except IndexError:
            continue
        if (run_dir / "ds" / "G" / "default" / "mp_rank_00_model_states.pt").is_file():
            return run_dir
    raise FileNotFoundError(f"Resemble og'irligi yo'q: {base}")


def _patch_inference_imports() -> None:
    """resemble-enhance inference.py train orqali deepspeed tortadi — oflayn patch."""
    patches = (
        (
            "resemble_enhance.enhancer.inference",
            "from .train import Enhancer, HParams",
            "from .enhancer import Enhancer\nfrom .hparams import HParams",
        ),
        (
            "resemble_enhance.denoiser.inference",
            "from .train import Denoiser, HParams",
            "from .denoiser import Denoiser\nfrom .hparams import HParams",
        ),
    )
    try:
        import resemble_enhance
    except ImportError:
        return
    root = Path(resemble_enhance.__file__).resolve().parent
    for mod_name, old, new in patches:
        rel = Path(*mod_name.split(".")[1:]).with_suffix(".py")
        path = root / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if old not in text:
            continue
        try:
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            logger.info("resemble-enhance patch: %s", path)
        except OSError as exc:
            logger.warning("resemble-enhance patch yozilmadi: %s", exc)


class ResembleDenoiser:
    def __init__(self) -> None:
        self.model_dir = RESEMBLE_ENHANCE_DIR
        self.device = RESEMBLE_DEVICE
        self.mode = RESEMBLE_MODE
        self._lock = threading.Lock()
        self._run_dir: Path | None = None
        self._ready = False
        self._error: str | None = None

    @property
    def ready(self) -> bool:
        return self._ready

    def status(self) -> dict:
        return {
            "ready": self.ready,
            "disk_ready": resemble_disk_ready(self.model_dir),
            "model_dir": str(self.model_dir),
            "run_dir": str(self._run_dir) if self._run_dir else None,
            "device": self.device,
            "mode": self.mode,
            "chunk_sec": DENOISE_CHUNK_SEC,
            "error": self._error,
        }

    def ensure_loaded(self) -> None:
        if self.ready:
            return
        with self._lock:
            if self.ready:
                return
            self._run_dir = resolve_run_dir(self.model_dir)
            self._resolve_device()
            _patch_inference_imports()
            import torch
            from resemble_enhance.enhancer.inference import load_enhancer

            load_enhancer(Path(self._run_dir), torch.device(self.device))
            self._ready = True
            self._error = None

    def denoise(self, audio: np.ndarray, sample_rate: int) -> tuple[np.ndarray, str]:
        mono = np.asarray(audio, dtype=np.float32).reshape(-1)
        try:
            self.ensure_loaded()
        except Exception as exc:
            self._error = str(exc)[:500]
            logger.warning("Resemble yo'q (%s) — bandpass natijasi qaytadi", exc)
            return mono, "bandpass-only"
        chunk = max(int(sample_rate * 3), int(DENOISE_CHUNK_SEC * sample_rate))
        overlap = int(0.25 * sample_rate)
        if mono.size <= chunk:
            cleaned = self._one(mono, sample_rate)
        else:
            cleaned = self._chunked(mono, sample_rate, chunk, overlap)
        return cleaned[: mono.size], "resemble-denoise"

    def _one(self, piece: np.ndarray, sample_rate: int) -> np.ndarray:
        import torch
        from resemble_enhance.enhancer.inference import denoise

        from app.audio_io import resample_mono

        src = np.asarray(piece, dtype=np.float32).reshape(-1)
        dwav = torch.from_numpy(src).float()
        with self._lock:
            out, out_sr = denoise(
                dwav,
                int(sample_rate),
                device=self.device,
                run_dir=self._run_dir,
            )
        arr = np.asarray(out.detach().cpu().numpy(), dtype=np.float32).reshape(-1)
        if int(out_sr) != int(sample_rate):
            arr = resample_mono(arr, int(out_sr), int(sample_rate))
        if arr.size > src.size:
            arr = arr[: src.size]
        elif arr.size < src.size:
            arr = np.pad(arr, (0, src.size - arr.size))
        return arr

    def _chunked(self, mono: np.ndarray, sample_rate: int, chunk: int, overlap: int) -> np.ndarray:
        hop = max(1, chunk - overlap)
        parts: list[np.ndarray] = []
        for start in range(0, mono.size, hop):
            end = min(start + chunk, mono.size)
            arr = self._one(mono[start:end], sample_rate)
            if not parts:
                parts.append(arr)
            else:
                fade = min(overlap, len(parts[-1]), len(arr))
                if fade > 0:
                    w = np.linspace(0.0, 1.0, fade, dtype=np.float32)
                    parts[-1][-fade:] = parts[-1][-fade:] * (1.0 - w) + arr[:fade] * w
                    parts.append(arr[fade:])
                else:
                    parts.append(arr)
            if end >= mono.size:
                break
        return np.concatenate(parts).astype(np.float32)

    def _resolve_device(self) -> None:
        try:
            import torch
        except ImportError:
            self.device = "cpu"
            return
        raw = self.device
        if raw == "cpu" or not torch.cuda.is_available():
            self.device = "cpu"
            return
        if raw.isdigit():
            self.device = f"cuda:{raw}"
        elif not raw.startswith("cuda"):
            self.device = "cuda:0"


resemble_denoiser = ResembleDenoiser()
