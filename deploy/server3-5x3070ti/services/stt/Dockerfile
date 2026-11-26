# syntax=docker/dockerfile:1
FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential ffmpeg libsndfile1 sox \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# nemo torch ni yangilaydi. torchvision/torchaudio shu torch bilan bir xil bo'lishi kerak.
# datasets yangi pyarrow so'raydi, u esa NumPy 2 talab qiladi.
RUN pip install --no-cache-dir --upgrade torchvision torchaudio "numpy>=2,<2.2" "pyarrow>=21"

# nemo 2.2.1 NumPy 2 da olib tashlangan np.sctypes ni ishlatadi — aniq dtype ro'yxati bilan almashtiriladi.
RUN python - <<'EOF'
import pathlib, nemo
root = pathlib.Path(nemo.__file__).parent / "collections/asr/parts/preprocessing"
repl = {
    "np.sctypes['int']": "(np.int8, np.int16, np.int32, np.int64)",
    "np.sctypes['float']": "(np.float16, np.float32, np.float64, np.longdouble)",
}
for name in ("segment.py", "feature_loader.py"):
    p = root / name
    s = p.read_text()
    for a, b in repl.items():
        s = s.replace(a, b)
    p.write_text(s)
left = [str(p) for p in root.rglob("*.py") if "np.sctypes" in p.read_text()]
assert not left, left
print("nemo np.sctypes patch OK")
EOF

COPY app ./app

EXPOSE 8022
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8022"]
