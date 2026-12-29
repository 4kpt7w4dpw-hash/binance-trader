#!/bin/bash
# Ghi địa chỉ server và khóa truy cập vào app iPhone.
#   ./ios/connect.sh USER@IP_SERVER [khóa.pem]   bot chạy trên VPS
#   ./ios/connect.sh                            bot chạy trên máy này, iPhone phải cùng mạng
set -euo pipefail
# shellcheck disable=SC2206
SSH=(ssh ${SSH_OPTS:-})
[ -z "${2:-}" ] || SSH+=(-i "$(cd "$(dirname "$2")" && pwd)/$(basename "$2")")
cd "$(dirname "$0")"
GET="curl -s -m 10 http://127.0.0.1:8788/api/phone"
# shellcheck disable=SC2029
if [ -n "${1:-}" ]; then JSON=$("${SSH[@]}" "$1" "$GET"); else JSON=$($GET); fi
LINK=$(printf '%s' "$JSON" | sed -nE 's/.*"links":\["(https:[^"]+)".*/\1/p')
[ -n "$LINK" ] || { echo "Chưa lấy được địa chỉ. Kiểm tra bot đang chạy trên ${1:-máy này}."; exit 1; }
umask 077
cat > FuturesBot/Server.swift <<SWIFT
// Do ios/connect.sh tạo ra. Chứa khóa điều khiển bot: đừng đưa file này hoặc app đã build cho người khác.
let serverLink = "$LINK"
SWIFT
chmod 600 FuturesBot/Server.swift
echo "App sẽ kết nối tới ${LINK%%/#*}. Giờ mở ios/FuturesBot.xcodeproj và bấm Run để cài lên iPhone."
