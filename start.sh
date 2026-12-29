#!/bin/sh
# Chạy bot tại http://127.0.0.1:8788. caffeinate giữ máy Mac không tự ngủ khi bot đang chạy.
cd "$(dirname "$0")" || exit 1
export BOT_DATA_DIR="${BOT_DATA_DIR:-data-1m}"
KEEP=""
command -v caffeinate >/dev/null && KEEP="caffeinate -i"
exec $KEEP uv run uvicorn app.main:app --host 127.0.0.1 --port "${PORT:-8788}" --no-access-log
