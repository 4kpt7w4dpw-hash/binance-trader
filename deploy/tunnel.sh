#!/bin/bash
# Đặt bot sau Cloudflare Tunnel rồi đóng cổng 8789 với internet.
#   ./deploy/tunnel.sh USER@IP_SERVER [khóa.pem]          cài hoặc đổi tên miền/token
#   ./deploy/tunnel.sh USER@IP_SERVER khóa.pem --off      gỡ Tunnel, quay lại dùng IP
# Trên Cloudflare, tên miền phải trỏ tới dịch vụ  http://bot:8790
set -euo pipefail
TARGET=${1:?"Cách dùng: ./deploy/tunnel.sh USER@IP_SERVER [khóa.pem] [--off]"}
# shellcheck disable=SC2206
SSH=(ssh ${SSH_OPTS:-})
[ -z "${2:-}" ] || SSH+=(-i "$(cd "$(dirname "$2")" && pwd)/$(basename "$2")")
cd "$(dirname "$0")/.."
UP='cd /opt/futures-bot/deploy; H=$(grep ^PUBLIC_HOST= .env); (umask 077; { echo "$H"; cat ../tunnel.env 2>/dev/null || true; } > .env); docker compose up -d --remove-orphans 2>&1 | tail -3'
root() { "${SSH[@]}" "$TARGET" "S=; [ \"\$(id -u)\" = 0 ] || S='sudo -n'; \$S bash -c '$1'"; }

if [ "${3:-}" = --off ]; then
  root "docker rm -f futures-bot-tunnel >/dev/null 2>&1; rm -f /opt/futures-bot/tunnel.env; $UP"
  sleep 5; ./ios/connect.sh "$TARGET" "$2"; exit 0
fi

read -rp "Tên miền cho bot (ví dụ bot.tenmien.com): " DOMAIN
[[ "$DOMAIN" =~ ^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$ ]] || { echo "Tên miền không hợp lệ, chỉ nhập dạng bot.tenmien.com."; exit 1; }
read -rsp "Dán token của Tunnel (không hiện ra màn hình), rồi bấm Enter: " TOKEN; echo
TOKEN=${TOKEN##* }   # dán cả câu lệnh của Cloudflare cũng được, token là phần cuối
[[ "$TOKEN" =~ ^[A-Za-z0-9+/_=-]{80,}$ ]] || { echo "Token không đúng định dạng. Hãy chép lại từ Cloudflare."; exit 1; }

save() { printf 'COMPOSE_PROFILES=tunnel\nTUNNEL_TOKEN=%s\nAPP_DOMAIN=%s\nAPP_BIND=%s\n' "$TOKEN" "$DOMAIN" "$1" | root "umask 077; cat > /opt/futures-bot/tunnel.env"; root "$UP"; }
echo "==> Bật Tunnel"
save 0.0.0.0
ok=
for _ in $(seq 1 30); do
  # Bot trả 401 khi thiếu khóa truy cập: đúng là đã tới được bot qua Cloudflare.
  [ "$(curl -s -m 8 -o /dev/null -w '%{http_code}' "https://$DOMAIN/api/state" || true)" = 401 ] && { ok=1; break; }
  sleep 3
done
if [ -z "$ok" ]; then
  echo "Chưa vào được https://$DOMAIN. Cổng 8789 vẫn mở như cũ nên app hiện tại vẫn dùng được."
  echo "Kiểm tra trên Cloudflare: Tunnel đang Healthy, Service URL là http://bot:8790. Rồi chạy lại lệnh này."
  root "docker logs --tail 8 futures-bot-tunnel 2>&1" || true
  exit 1
fi
echo "==> Tunnel chạy tốt, đóng cổng 8789 với internet"
save 127.0.0.1
sleep 6
./ios/connect.sh "$TARGET" ${2:+"$2"}
