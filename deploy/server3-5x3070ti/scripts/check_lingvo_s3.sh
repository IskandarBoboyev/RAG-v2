#!/usr/bin/env bash
# Konteyner, VRAM va port tekshiruvi. Tarmoqni o'zgartirmaydi.
set -u

echo "==== docker ps ===="
docker ps --format 'table {{.Names}}\t{{.Status}}'

echo
echo "==== nvidia-smi ===="
nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv

probe() {
  local url="$1"
  echo
  echo "==== ${url} ===="
  curl -sf --max-time 5 "$url" || echo "javob yo'q: ${url}"
  echo
}

probe "http://127.0.0.1:8021/health"
probe "http://127.0.0.1:8022/health"
probe "http://127.0.0.1:8023/health"
probe "http://127.0.0.1:8024/health"
probe "http://127.0.0.1:6333/healthz"
