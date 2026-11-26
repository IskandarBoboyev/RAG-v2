#!/usr/bin/env bash
set -euo pipefail

TARGET="${1:-ubuntu@192.168.1.90}"
COMPOSE_DIR="${2:-./deploy/server3-5x3070ti}"
REMOTE_DIR="/opt/lingvo-s3"

echo "=== [1/6] Target: $TARGET | Compose dir: $COMPOSE_DIR ==="
test -f "$COMPOSE_DIR/docker-compose.yml" || { echo "XATO: $COMPOSE_DIR/docker-compose.yml topilmadi"; exit 1; }

echo "=== [2/6] Server 3 da kataloglarni tayyorlash ==="
ssh "$TARGET" "sudo mkdir -p $REMOTE_DIR /srv/ai-models /srv/qdrant-s3 && sudo chown -R \$USER:\$USER $REMOTE_DIR /srv/ai-models /srv/qdrant-s3"

echo "=== [3/6] Deploy fayllarini Server 3 ga ko'chirish ==="
rsync -av --progress "$COMPOSE_DIR/" "$TARGET:$REMOTE_DIR/"

echo "=== [4/6] Server 3 da .env ni tayyorlash va Docker Compose ni ko'tarish ==="
ssh "$TARGET" "cd $REMOTE_DIR && ([ -f .env ] || [ ! -f .env.example ] || cp .env.example .env) && (docker compose up -d --build || docker-compose up -d --build)"

echo "=== [5/6] Konteynerlar holati ==="
ssh "$TARGET" "docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'"

echo "=== [6/6] Keraksiz image va build keshini tozalash ==="
ssh "$TARGET" "docker image prune -f && docker builder prune -f --keep-storage 10GB"
