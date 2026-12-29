#!/bin/sh
# Nhập API key và kiểm tra kết nối: ./set-key.sh (tài khoản thật) hoặc ./set-key.sh testnet
cd "$(dirname "$0")" || exit 1
exec uv run python -m app.setkey "${1:-live}"
