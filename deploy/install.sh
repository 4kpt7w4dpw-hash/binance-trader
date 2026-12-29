#!/bin/bash
# Chạy trên server Ubuntu/Debian bằng root, push.sh tự gọi. Tham số: địa chỉ công khai của server.
set -euo pipefail
HOST=${1:?"Thiếu địa chỉ công khai của server"}
cd "$(dirname "$0")"
[ "$(id -u)" = 0 ] || { echo "Cần chạy bằng root"; exit 1; }
export DEBIAN_FRONTEND=noninteractive
command -v curl >/dev/null || { apt-get update -qq; apt-get install -y -qq curl ca-certificates >/dev/null; }

echo "==> Kiểm tra server có gọi được Binance Futures không"
code=$(curl -s -m 15 -o /dev/null -w '%{http_code}' https://fapi.binance.com/fapi/v1/time || true)
if [ "$code" = 451 ] || [ "$code" = 403 ]; then
  echo "Binance chặn vị trí của server này (HTTP $code). Hãy đổi sang khu vực khác, ví dụ Tokyo."; exit 1
elif [ "$code" != 200 ]; then
  echo "Không kết nối được Binance (HTTP $code). Kiểm tra mạng của server rồi chạy lại."; exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
  if command -v docker >/dev/null; then
    echo "Server đã có Docker nhưng thiếu Docker Compose v2. Hãy cài plugin compose rồi chạy lại."; exit 1
  fi
  echo "==> Cài Docker"
  apt-get update -qq; apt-get install -y -qq docker.io docker-compose-v2 docker-buildx >/dev/null
  systemctl enable --now docker >/dev/null 2>&1
fi

echo "==> Chạy bot"
# tunnel.env do deploy/tunnel.sh tạo, nằm ngoài deploy/ nên còn nguyên khi cập nhật.
umask 077
{ echo "PUBLIC_HOST=$HOST"; cat ../tunnel.env 2>/dev/null || true; } > .env
# --force-recreate: có lúc compose build xong bản mới nhưng vẫn để container cũ chạy tiếp.
docker compose up -d --build --force-recreate --quiet-pull 2>&1 | tail -3
if [ "$(docker inspect futures-bot --format '{{.Image}}')" != "$(docker image inspect futures-bot --format '{{.Id}}')" ]; then
  echo "Container vẫn đang chạy bản cũ. Hãy chạy lại lệnh cập nhật."; exit 1
fi
for _ in $(seq 1 40); do
  if curl -s -m 3 -o /dev/null http://127.0.0.1:8788/api/phone; then echo "==> Bot đã chạy trên server"; exit 0; fi
  sleep 1
done
echo "Bot chưa khởi động được. Nhật ký:"; docker compose logs --tail 30; exit 1
