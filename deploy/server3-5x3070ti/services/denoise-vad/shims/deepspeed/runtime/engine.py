class DeepSpeedEngine:
    """resemble_enhance.utils.engine.Engine faqat subclass qiladi; inference ishlatmaydi."""

    def __init__(self, *_args, **_kwargs):
        raise RuntimeError("deepspeed shim: DeepSpeedEngine faqat training uchun.")
