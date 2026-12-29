#!/bin/bash
# Chạy bot bằng Docker: ./docker.sh | ./docker.sh stop | ./docker.sh logs
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-start}" in
  start)
    docker info >/dev/null 2>&1 || { echo "Hãy mở Docker Desktop trước."; exit 1; }
    [ -f .env ] || install -m 600 .env.example .env
    mkdir -p data-1m
    if ! docker ps --format '{{.Names}}' | grep -qx futures-bot && curl -s -m 2 -o /dev/null http://127.0.0.1:8788/; then
      echo "Cổng 8788 đang có bot khác chạy. Hãy tắt nó trước: hai bot không được dùng chung dữ liệu và tài khoản."; exit 1
    fi
    # Địa chỉ để iPhone tìm thấy máy này: tên Bonjour (không đổi khi IP đổi), rồi tới IP hiện tại.
    PHONE_HOSTS="$(scutil --get LocalHostName 2>/dev/null | sed 's/$/.local/') $(ipconfig getifaddr en0 2>/dev/null || true)"
    export PHONE_HOSTS
    docker build -q -t futures-bot . >/dev/null   # compose --build lỗi với một số builder của buildx
    docker compose up -d --no-build
    # Giữ máy Mac không tự ngủ chừng nào bot còn chạy (không có tác dụng khi gập nắp).
    if command -v caffeinate >/dev/null && ! pgrep -f "docker wait futures-bot" >/dev/null; then
      nohup caffeinate -i docker wait futures-bot >/dev/null 2>&1 &
    fi
    echo "Bot chạy tại http://localhost:8788" ;;
  stop) docker compose down ;;
  logs) docker compose logs --tail 50 ;;
  *) echo "Cách dùng: ./docker.sh [start|stop|logs]"; exit 1 ;;
esac
