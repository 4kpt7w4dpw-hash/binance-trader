#!/bin/bash
# Đưa bot lên server bằng Docker Compose, hoặc cập nhật bản mới.
#   ./deploy/push.sh USER@IP_SERVER [đường/dẫn/tới/khóa.pem]      USER là root hoặc user có sudo, ví dụ ubuntu
# API key và dữ liệu trên máy này KHÔNG được gửi đi. Dữ liệu và key đã có trên server được giữ nguyên.
set -euo pipefail
TARGET=${1:?"Cách dùng: ./deploy/push.sh USER@IP_SERVER [khóa.pem]"}
# shellcheck disable=SC2206
SSH=(ssh ${SSH_OPTS:-})
[ -z "${2:-}" ] || SSH+=(-i "$(cd "$(dirname "$2")" && pwd)/$(basename "$2")")
cd "$(dirname "$0")/.."
# Địa chỉ thật của server, kể cả khi TARGET là tên đặt trong ~/.ssh/config.
HOST=${PUBLIC_HOST:-$("${SSH[@]}" -G "$TARGET" | awk '$1 == "hostname" {print $2; exit}')}
[[ "$HOST" =~ ^[A-Za-z0-9.-]+$ ]] || { echo "Địa chỉ server không hợp lệ: $HOST"; exit 1; }
echo "==> Gửi mã nguồn lên $TARGET"
COPYFILE_DISABLE=1 tar czf - --exclude __pycache__ --exclude deploy/.env app deploy Dockerfile .dockerignore pyproject.toml uv.lock .python-version |
  "${SSH[@]}" "$TARGET" 'S=; [ "$(id -u)" = 0 ] || S="sudo -n"; $S bash -c "set -e; mkdir -p /opt/futures-bot; cd /opt/futures-bot; rm -rf app deploy; tar xzf - 2>/dev/null; chown -R root:root .; bash deploy/install.sh '"$HOST"'"'
echo "==> Ghi địa chỉ server vào app iPhone"
./ios/connect.sh "$TARGET" ${2:+"$2"}
if ! curl -sk -m 8 -o /dev/null "https://$HOST:8789/"; then
  echo "LƯU Ý: chưa vào được cổng 8789 từ bên ngoài. Hãy mở cổng TCP 8789 trong phần Firewall của nhà cung cấp VPS."
fi
cat <<MSG

Xong. Trong Xcode, bấm Run để cài app lên iPhone, rồi vào Cài đặt trong app để nhập API key.
Trên Binance, nhớ thêm IP của server ($HOST) vào phần giới hạn IP của key.
Muốn mở giao diện máy tính: ssh ${2:+-i $2 }-N -L 8799:127.0.0.1:8788 $TARGET, rồi vào http://localhost:8799
MSG
