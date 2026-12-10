#!/bin/bash
# ============================================================
# nginx 점검 스크립트 (기본: 읽기 전용 · 설정을 절대 수정하지 않음)
#
# 배경: 과거 nginx 설정을 자동 교체했다가 서비스 장애가 발생한 이력이 있어
#       기본 동작을 "점검만" 으로 제한합니다.
#
# 기본 실행:
#   bash scripts/setup_nginx.sh          # 읽기 전용 점검만
#
# 설정 파일을 실제로 "새로 만들기"는 아래 두 조건을 모두 줬을 때만:
#   MAIL_NGINX_WRITE=1 MAIL_NGINX_NEW_ONLY=1 bash scripts/setup_nginx.sh
#   - 해당 도메인 설정이 nginx에 전혀 없을 때만 생성
#   - 기존 파일은 덮어쓰지 않음 (다른 파일명 사용)
#   - nginx -t 실패 시 생성한 파일만 제거하고 원상복구
#
# 기존 설정 교체/덮어쓰기 기능은 제공하지 않습니다.
# ============================================================
set -Eeuo pipefail
cd "$(dirname "$0")/.."

DOMAIN="${MAIL_DOMAIN:-unocum.kr}"
ALT_DOMAIN="${MAIL_ALT_DOMAIN:-www.$DOMAIN}"
UPSTREAM="${MAIL_UPSTREAM:-}"
WRITE="${MAIL_NGINX_WRITE:-0}"
NEW_ONLY="${MAIL_NGINX_NEW_ONLY:-0}"
SUDO=""
if [ "$(id -u)" -ne 0 ]; then SUDO="sudo"; fi

if ! command -v nginx >/dev/null 2>&1; then
  echo "[NGINX] 호스트 nginx 없음 → 점검 건너뜀 (기존 리버스 프록시 사용 중)"
  exit 0
fi

if [ -z "$UPSTREAM" ]; then
  if curl -sf -m 3 http://127.0.0.1:5000/api/version >/dev/null 2>&1; then
    UPSTREAM="127.0.0.1:5000"
  elif curl -sf -m 3 http://127.0.0.1:8000/api/version >/dev/null 2>&1; then
    UPSTREAM="127.0.0.1:8000"
  else
    UPSTREAM="127.0.0.1:5000"
  fi
fi

echo "[NGINX] 모드: 점검(읽기 전용) · domain=$DOMAIN · upstream=$UPSTREAM"

CONF_TEST_OK=0
if $SUDO nginx -t 2>/tmp/nginx_test.$$; then
  CONF_TEST_OK=1
  echo "[NGINX] nginx -t: OK"
else
  echo "[NGINX] nginx -t: 실패 (기존 설정에 문제가 있을 수 있음)"
  sed -n '1,5p' /tmp/nginx_test.$$ | sed 's/^/        /'
fi
rm -f /tmp/nginx_test.$$

EXISTING="$($SUDO grep -rlE "server_name[^;]*\b${DOMAIN//./\\.}\b" \
  /etc/nginx/sites-enabled /etc/nginx/conf.d 2>/dev/null | head -3 || true)"
if [ -n "$EXISTING" ]; then
  echo "[NGINX] 기존 설정 사용 중:"
  echo "$EXISTING" | sed 's/^/        /'
else
  echo "[NGINX] '${DOMAIN}' server_name 설정을 찾지 못했습니다."
fi

echo "[NGINX] /admin/mailbox 접근 점검 (Host: $DOMAIN)"
CODE="$(curl -s -o /dev/null -m 5 -w '%{http_code}' -H "Host: $DOMAIN" http://127.0.0.1/admin/mailbox || true)"
echo "        -> HTTP $CODE (302/403 은 로그인·권한 때문이며 정상)"

if [ "$WRITE" != "1" ] || [ "$NEW_ONLY" != "1" ]; then
  echo "[NGINX] 설정 파일을 수정하지 않았습니다. (기본: 점검만)"
  exit 0
fi

# ----- 이하: 명시적으로 요청한 경우에만, 그리고 기존 설정이 전혀 없을 때만 -----
if [ -n "$EXISTING" ]; then
  echo "[NGINX] 이미 설정이 있어 새로 만들지 않습니다. (기존 설정은 그대로 유지)"
  exit 0
fi

CONFIG="/etc/nginx/sites-available/yp_project_mailbox.conf"
ENABLED="/etc/nginx/sites-enabled/yp_project_mailbox.conf"
if $SUDO test -e "$CONFIG" || $SUDO test -e "$ENABLED"; then
  echo "[NGINX] $CONFIG 가 이미 존재합니다. 덮어쓰지 않고 종료합니다."
  exit 0
fi

echo "[NGINX] 새 설정 생성 (기존 파일과 충돌 없음): $CONFIG"
$SUDO tee "$CONFIG" >/dev/null <<EOF
server {
    listen 80;
    server_name $DOMAIN $ALT_DOMAIN;
    client_max_body_size 55m;

    location / {
        proxy_pass http://$UPSTREAM;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
}
EOF

$SUDO ln -sf "$CONFIG" "$ENABLED"
if $SUDO nginx -t; then
  $SUDO systemctl reload nginx 2>/dev/null || $SUDO nginx -s reload
  echo "[NGINX] 적용 완료 (domain=$DOMAIN, upstream=$UPSTREAM)"
else
  echo "[NGINX] 설정 오류 → 생성한 파일만 제거"
  $SUDO rm -f "$ENABLED" "$CONFIG"
  $SUDO nginx -t || true
  exit 1
fi
