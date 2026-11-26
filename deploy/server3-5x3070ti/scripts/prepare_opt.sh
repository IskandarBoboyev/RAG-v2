#!/usr/bin/env bash
# /home/ubuntu/lingvo-s3 ni /opt/lingvo-s3 ga o'tkazadi. Parolni o'zingiz kiriting.
#   sudo bash scripts/prepare_opt.sh
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Skript parol so'ramaydi. Qayta ishga tushiring: sudo bash $0" >&2
  exit 1
fi

src="/home/ubuntu/lingvo-s3"
dest="/opt/lingvo-s3"

if [[ -d "$src" && ! -e "$dest" ]]; then
  mv "$src" "$dest"
elif [[ -d "$src" ]]; then
  mkdir -p "$dest"
  rsync -a "$src"/ "$dest"/
fi

mkdir -p "$dest/data/qdrant" "$dest/data/telemetry" "$dest/models"
if id ubuntu >/dev/null 2>&1; then
  chown -R ubuntu:ubuntu "$dest"
fi
echo "Tayyor: $dest"
echo "Keyingi: cd $dest && bash scripts/up_lingvo_s3.sh"
