#!/usr/bin/env bash
# Asosiy profil. Tarjima konteynerlari bilan bir vaqtda ko'tarilmaydi.
# Tartib: Silero, Resemble, Qdrant, denoise GPU0, STT GPU1, RAG GPU2, TTS GPU3.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -f .env ]]; then
  cp .env.example .env
fi
mkdir -p data/qdrant data/telemetry models

busy="$(docker ps --format '{{.Names}}' | grep -E '^(mt-hymt|mt-niutrans|mt-madlad|mt-ocr|mt-stt)$' || true)"
if [[ -n "$busy" ]]; then
  echo "Tarjima profili ishlayapti. Avval to'xtating:" >&2
  echo "$busy" >&2
  exit 1
fi

export EXTRA_MODELS_ROOT="${ROOT}/models"
export PIPELINE_ROOT="${ROOT}/models"
bash "${ROOT}/scripts/download_extra_models.sh"

wait_url() {
  local url="$1"
  local i
  for i in $(seq 1 180); do
    if curl -sf --max-time 3 "$url" >/dev/null; then
      echo "tayyor  ${url}"
      return 0
    fi
    sleep 5
  done
  echo "Tayyor bo'lmadi: ${url}" >&2
  docker compose ps >&2 || true
  return 1
}

up_one() {
  local service="$1"
  local url="$2"
  echo "==== ${service} ===="
  docker compose up -d --build --no-deps "$service"
  wait_url "$url"
}

up_one ai-qdrant-s3 "http://127.0.0.1:6333/healthz"
up_one ai-denoise-vad-s3 "http://127.0.0.1:8021/health"
up_one ai-stt-s3 "http://127.0.0.1:8022/health"
up_one ai-rag-s3 "http://127.0.0.1:8023/health"
up_one ai-tts-s3 "http://127.0.0.1:8024/health"

bash "${ROOT}/scripts/check_lingvo_s3.sh"

echo "==== keraksiz image va build keshi ===="
docker image prune -f
docker builder prune -f --keep-storage 10GB
