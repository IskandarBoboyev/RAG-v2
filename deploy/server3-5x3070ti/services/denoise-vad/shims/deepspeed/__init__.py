"""Inference-only deepspeed shim for resemble-enhance (offline image).

resemble_enhance.utils deepspeed ni faqat import qiladi; denoise()/load_enhancer()
uni chaqirmaydi. Haqiqiy deepspeed CUDA toolkit (nvcc) siz runtime image'da
qurilmaydi. Training funksiyalari chaqirilsa aniq xato beradi.
"""

__version__ = "0.0.0+inference-shim"
IS_SHIM = True


def _training_only(*_args, **_kwargs):
    raise RuntimeError("deepspeed shim: faqat inference. Training bu image'da yo'q.")


init_distributed = _training_only
initialize = _training_only


class DeepSpeedConfig:
    def __init__(self, *_args, **_kwargs):
        _training_only()
