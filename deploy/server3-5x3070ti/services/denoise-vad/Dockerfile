FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime

ENV DEBIAN_FRONTEND=noninteractive \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8021

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libsndfile1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
# resemble-enhance 0.0.1 torch==2.1.1 / deepspeed ni pin qiladi — base image torch (2.5.1 cu124)
# saqlanishi uchun --no-deps. Uning inference bog'liqliklari requirements.txt da.
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir --no-deps resemble-enhance==0.0.1

# deepspeed nvcc siz qurilmaydi; resemble_enhance uni faqat import qiladi.
COPY shims /opt/shims
ENV PYTHONPATH=/opt/shims
COPY app ./app

EXPOSE 8021
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8021"]
