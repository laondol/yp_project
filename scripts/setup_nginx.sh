#!/bin/bash
# ============================================================
# nginx 설정 자동 생성/적용 (서버에서 실행)
#
# 동작 원칙 (운영 설정 보호):
#   1) 이미 해당 도메인의 nginx 설정(server_name)이 있으면 → 그대로 두고 건너뜀
#      (location / 가 Flask로 프록시되므로 /admin/mailbox 도 자동 포함됨)
#   2) 설정이 전혀 없을 때만 새로 생성 (기존 파일은 백업)
#   3) nginx -t 실패 시 백업으로 자동 복원
#
# 사용법:
#   bash scripts/setup_nginx.sh
#   MAIL_DOMAIN=unocum.kr MAIL_ALT_DOMAIN=www.unocum.kr bash scripts/setup_nginx.sh
#   MAIL_NGINX_FORCE=1 bash scripts/setup_nginx.sh   # 기존 설정이 있어도 재생성
# ============================================================
set -Eeuo pipefail
cd "$(dirname "$0")/.."
PROJECT_DIR="$(pwd)"

DOMAIN="${MAIL_DOMAIN:-unocum.kr}"
ALT_DOMAIN="${MAIL_ALT_DOMAIN:-www.$DOMAIN}"
UPSTREAM="${MAIL_UPSTREAM:-}"
FORCE="${MAIL_NGINX_FORCE:-0}"
SUDO=""
if [ "$(id -u)" -ne 0 ]; then SUDO="sudo"; fi

if ! command -v nginx >/dev/null 2>&1; then
  echo "[NGINX] 호스트 nginx 없음 → 자동 생성 건너뜀 (기존 리버스 프록시 사용)"
  exit 0
fi

NGINX_ROOT="$($SUDO nginx -T 2>/dev/null | grep -m1 -E '^# configuration file /etc/nginx/nginx.conf' >/dev/null && echo /etc/nginx || echo /etc/nginx)"
SITES_AVAILABLE="$NGINX_ROOT/sites-available"
SITES_ENABLED="$NGINX_ROOT/sites-enabled"
if $SUDO test -d "$SITES_ENABLED"; then :; else
  echo "[NGINX] sites-enabled 디렉터리 없음 → 자동 생성 건너뜀"
  exit 0
fi

# 1) 이미 이 도메인을 서비스하는 설정이 있는지 확인
EXISTING="$($SUDO grep -rlE "server_name[^;]*[[:space:]]${DOMAIN//./\\.}([[:space:];]|$)" \
  "$SITES_ENABLED" 2>/dev/null | head -1 || true)"
if [ -n "$EXISTING" ] && [ "$FORCE" != "1" ]; then
  echo "[NGINX] 기존 설정 발견: $EXISTING"
  echo "        → 설정을 변경하지 않고 건너뜁니다. (/admin/mailbox 는 기존 location / 로 프록시됨)"
  echo "        강제 재생성: MAIL_NGINX_FORCE=1 bash scripts/setup_nginx.sh"
  exit 0
fi

# 2) 업스트림 자동 감지
if [ -z "$UPSTREAM" ]; then
  if curl -sf -m 3 http://127.0.0.1:5000/api/version >/dev/null 2>&1; then
    UPSTREAM="127.0.0.1:5000"
  elif curl -sf -m 3 http://127.0.0.1:8000/api/version >/dev/null 2>&1; then
    UPSTREAM="127.0.0.1:8000"
  else
    UPSTREAM="127.0.0.1:5000"
  fi
fi

CERT="/etc/letsencrypt/live/$DOMAIN/fullchain.pem"
KEY="/etc/letsencrypt/live/$DOMAIN/privkey.pem"
HTTPS=0
if $SUDO test -f "$CERT" && $SUDO test -f "$KEY"; then HTTPS=1; fi

CONFIG="$SITES_AVAILABLE/yp_project"
ENABLED="$SITES_ENABLED/yp_project"
BACKUP=""
if $SUDO test -f "$CONFIG"; then
  BACKUP="$CONFIG.bak.$(date +%Y%m%d_%H%M%S)"
  $SUDO cp -a "$CONFIG" "$BACKUP"
  echo "[NGINX] 기존 설정 백업: $BACKUP"
fi

if [ "$HTTPS" = "1" ]; then
  echo "[NGINX] HTTPS 설정 생성 (domain=$DOMAIN, upstream=$UPSTREAM)"
  $SUDO tee "$CONFIG" >/dev/null <<EOF
server {
    listen 80;
    server_name $DOMAIN $ALT_DOMAIN;
    return 301 https://\$host\$request_uri;
}

server {
    listen 443 ssl;
    server_name $DOMAIN $ALT_DOMAIN;

    ssl_certificate $CERT;
    ssl_certificate_key $KEY;
    include /etc/letsencrypt/options-ssl-nginx.conf;
    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;

    client_max_body_size 55m;

    location = /api/upload/file {
        proxy_pass http://$UPSTREAM;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
    location ^~ /static/uploads/general_files/ { return 404; }
    location ^~ /uploads/general_files/ { return 404; }
    location ~* \.(php|phtml|phar)\$ { return 404; }

    location /static/ { alias $PROJECT_DIR/static/; }
    location /uploads/ { alias $PROJECT_DIR/uploads/; }

    location / {
        proxy_pass http://$UPSTREAM;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
}
EOF
else
  echo "[NGINX] 인증서 없음 → HTTP 설정만 생성 (domain=$DOMAIN, upstream=$UPSTREAM)"
  $SUDO tee "$CONFIG" >/dev/null <<EOF
server {
    listen 80;
    server_name $DOMAIN $ALT_DOMAIN;
    client_max_body_size 55m;

    location = /api/upload/file {
        proxy_pass http://$UPSTREAM;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
    location ^~ /static/uploads/general_files/ { return 404; }
    location ^~ /uploads/general_files/ { return 404; }
    location ~* \.(php|phtml|phar)\$ { return 404; }

    location /static/ { alias $PROJECT_DIR/static/; }
    location /uploads/ { alias $PROJECT_DIR/uploads/; }

    location / {
        proxy_pass http://$UPSTREAM;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
}
EOF
fi

$SUDO ln -sf "$CONFIG" "$ENABLED"
if $SUDO nginx -t; then
  $SUDO systemctl reload nginx 2>/dev/null || $SUDO nginx -s reload
  echo "[NGINX] 적용 완료 (domain=$DOMAIN, upstream=$UPSTREAM)"
else
  echo "[NGINX] 설정 오류 → 기존 설정 복원"
  if [ -n "$BACKUP" ]; then
    $SUDO cp -a "$BACKUP" "$CONFIG"
    $SUDO nginx -t || true
  else
    $SUDO rm -f "$CONFIG" "$ENABLED"
  fi
  exit 1
fi
