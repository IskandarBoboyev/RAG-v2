"""NeMo FastConformer va GigaAM (ckpt + HF CTC) — lazy-load, bitta GPU kesh."""

from __future__ import annotations

import importlib.util
import logging
import os
import sys
import threading
from pathlib import Path

logger = logging.getLogger("stt.engines")

_LOAD_LOCK = threading.Lock()
_INFER_LOCK = threading.Lock()
_CACHE: dict[str, object] = {}
_GIGAAM_MOD = None


def _device(requested: str) -> str:
    import torch

    if requested == "cpu" or not torch.cuda.is_available():
        return "cpu"
    if requested.startswith("cuda"):
        return requested
    return "cuda:0"


def _empty_cache() -> None:
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        logger.debug("cuda cache tozalanmadi", exc_info=True)


def _gigaam_module(model_dir: Path):
    global _GIGAAM_MOD
    if _GIGAAM_MOD is not None:
        return _GIGAAM_MOD
    path = model_dir / "modeling_gigaam.py"
    if not path.is_file():
        raise FileNotFoundError(f"modeling_gigaam.py yo'q: {path}")
    spec = importlib.util.spec_from_file_location("modeling_gigaam", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"modeling_gigaam yuklanmadi: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["modeling_gigaam"] = module
    spec.loader.exec_module(module)
    _GIGAAM_MOD = module
    return module


def _retarget(node) -> None:
    from omegaconf import DictConfig

    if not isinstance(node, DictConfig):
        return
    target = node.get("_target_")
    if isinstance(target, str) and target.startswith("gigaam."):
        node._target_ = (
            target.replace("gigaam.preprocess.", "modeling_gigaam.")
            .replace("gigaam.encoder.", "modeling_gigaam.")
            .replace("gigaam.decoder.", "modeling_gigaam.")
            .replace("gigaam.decoding.", "modeling_gigaam.")
        )
    model_path = node.get("model_path")
    if isinstance(model_path, str) and model_path and not Path(model_path).is_file():
        node.model_path = None
    for key in list(node.keys()):
        _retarget(node[key])


def load_nemo(path: Path, device: str):
    import nemo.collections.asr as nemo_asr

    model = nemo_asr.models.ASRModel.restore_from(restore_path=str(path), map_location="cpu")
    model.eval()
    model.to(_device(device))
    if hasattr(model, "change_decoding_strategy"):
        try:
            model.change_decoding_strategy(decoder_type="ctc")
            logger.info("standart-v9 CTC dekod: %s", path)
        except Exception as exc:
            logger.warning("CTC dekod o'rnatilmadi, joriy dekod qoladi: %s", exc)
    return model


def load_gigaam_hf(model_dir: Path, device: str):
    _gigaam_module(model_dir)
    from transformers import AutoModel

    model = AutoModel.from_pretrained(
        str(model_dir),
        trust_remote_code=True,
        local_files_only=True,
    )
    model.eval()
    model.to(_device(device))
    return model


def load_gigaam_ckpt(ckpt_path: Path, code_dir: Path, device: str):
    import torch
    from omegaconf import OmegaConf

    module = _gigaam_module(code_dir)
    try:
        ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    except TypeError:
        ckpt = torch.load(ckpt_path, map_location="cpu")
    cfg = OmegaConf.create(ckpt["hyper_parameters"]["model_cfg"])
    _retarget(cfg)
    model = module.GigaAMASR(cfg)
    state = ckpt["state_dict"]
    if any(key.startswith("model.") for key in state) and not any(
        key.startswith("encoder.") for key in state
    ):
        state = {key.removeprefix("model."): value for key, value in state.items() if key.startswith("model.")}
    missing, unexpected = model.load_state_dict(state, strict=False)
    encoder_missing = [key for key in missing if key.startswith(("encoder.", "head.", "preprocessor."))]
    if encoder_missing:
        raise RuntimeError(f"GigaAM ckpt to'liq tushmadi, yetishmaydi: {encoder_missing[:8]}")
    if unexpected:
        logger.info("GigaAM ckpt ortiqcha kalitlar: %s", len(unexpected))
    model.eval()
    model.to(_device(device))
    return model


def get_model(key: str, spec: dict, device: str):
    with _LOAD_LOCK:
        if os.environ.get("STT_KEEP_ONE", "1") == "1":
            stale = [name for name in _CACHE if name != key]
            for name in stale:
                del _CACHE[name]
            if stale:
                _empty_cache()
        cached = _CACHE.get(key)
        if cached is not None:
            return cached
        try:
            model = _build(key, spec, device)
        except Exception as exc:
            if "out of memory" not in str(exc).lower():
                raise
            logger.warning("VRAM to'ldi (%s) — kesh tozalanib qayta yuklanadi", key)
            _CACHE.clear()
            _empty_cache()
            model = _build(key, spec, device)
        _CACHE[key] = model
        return model


def _build(key: str, spec: dict, device: str):
    root: Path = spec["dir"]
    entry = spec["entry"]
    if spec["adapter"] == "nemo":
        return load_nemo(root / entry, device)
    if entry == ".":
        return load_gigaam_hf(root, device)
    code_dir = spec.get("code_dir") or (root.parent / "kop-tilli-v1")
    return load_gigaam_ckpt(root / entry, Path(code_dir), device)


def _as_text(item) -> str:
    if item is None:
        return ""
    if isinstance(item, str):
        return item
    text = getattr(item, "text", None)
    if isinstance(text, str):
        return text
    if isinstance(item, (list, tuple)):
        parts: list[str] = []
        for part in item:
            if isinstance(part, str) or getattr(part, "text", None) is not None:
                parts.append(_as_text(part))
            elif isinstance(part, (list, tuple)):
                parts.append(_as_text(part))
        return " ".join(part for part in parts if part).strip()
    return ""


def _wav_duration(path: Path) -> float:
    import soundfile as sf

    info = sf.info(str(path))
    if not info.samplerate:
        return 0.0
    return float(info.frames) / float(info.samplerate)


def _chunk_wavs(path: Path, chunk_sec: float = 20.0) -> list[Path]:
    import numpy as np
    import soundfile as sf

    audio, sr = sf.read(str(path), dtype="float32", always_2d=False)
    if getattr(audio, "ndim", 1) > 1:
        audio = np.mean(audio, axis=1)
    step = max(1, int(chunk_sec * sr))
    pieces: list[Path] = []
    for start in range(0, len(audio), step):
        part = path.with_name(f"{path.stem}-{start}{path.suffix}")
        sf.write(str(part), audio[start : start + step], sr, subtype="PCM_16")
        pieces.append(part)
    return pieces


def _gigaam_text(model, wav_path: Path) -> str:
    duration = _wav_duration(wav_path)
    if duration <= 24.0:
        return _as_text(model.transcribe(str(wav_path)))
    parts = _chunk_wavs(wav_path)
    texts: list[str] = []
    try:
        for part in parts:
            piece = _as_text(model.transcribe(str(part))).strip()
            if piece:
                texts.append(piece)
    finally:
        for part in parts:
            part.unlink(missing_ok=True)
    return " ".join(texts)


def transcribe(key: str, spec: dict, wav_path: Path, device: str) -> str:
    model = get_model(key, spec, device)
    with _INFER_LOCK:
        if spec["adapter"] == "nemo":
            try:
                result = model.transcribe(
                    [str(wav_path)], batch_size=1, num_workers=0, verbose=False
                )
            except TypeError:
                result = model.transcribe([str(wav_path)], batch_size=1)
            return _as_text(result).strip()
        return _gigaam_text(model, wav_path).strip()
