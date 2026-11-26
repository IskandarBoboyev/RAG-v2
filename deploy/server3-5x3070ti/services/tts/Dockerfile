FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/opt/CosyVoice:/opt/CosyVoice/third_party/Matcha-TTS \
    COSYVOICE_ROOT=/opt/CosyVoice \
    LD_LIBRARY_PATH=/opt/conda/lib/python3.11/site-packages/nvidia/cudnn/lib:/opt/conda/lib/python3.11/site-packages/nvidia/cublas/lib:/opt/conda/lib/python3.11/site-packages/nvidia/cuda_runtime/lib:/opt/conda/lib/python3.11/site-packages/nvidia/cufft/lib:/opt/conda/lib/python3.11/site-packages/nvidia/curand/lib:/opt/conda/lib/python3.11/site-packages/nvidia/cuda_nvrtc/lib

# build-essential: pyworld (CosyVoice yaml importi) faqat sdist.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libsndfile1 git build-essential \
    && rm -rf /var/lib/apt/lists/* \
    && git clone --depth 1 https://github.com/FunAudioLLM/CosyVoice.git /opt/CosyVoice \
    && git -C /opt/CosyVoice submodule update --init --recursive

WORKDIR /app
COPY requirements.txt .
# openai-whisper 20240930 faqat sdist. setup.py pkg_resources chaqiradi;
# yangi setuptools uni olib tashlagan, shuning uchun izolyatsiyasiz o'rnatiladi.
RUN pip install --no-cache-dir "setuptools<81" wheel \
    && pip install --no-cache-dir --no-build-isolation openai-whisper==20240930 \
    && pip install --no-cache-dir -r requirements.txt
COPY app ./app

EXPOSE 8024
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8024"]
