#!/bin/bash
# ============================================================
# 관리자 메일함 원클릭 배포 (서버에서 실행)
#
# 이 스크립트는 nginx를 전혀 다루지 않습니다.
# (/etc/nginx 읽기·쓰기 없음 — nginx는 서버에서 직접 관리)
#
# 사용법:
#   bash deploy_mailbox.sh                 # 배포 + DB + 동작 점검
#   bash deploy_mailbox.sh --no-build      # 프론트 빌드 생략
#   bash deploy_mailbox.sh --force        # 변경 없어도 강제 배포(프론트 빌드 포함)
# ============================================================
set -Eeuo pipefail
cd "$(dirname "$0")"

ARGS=()
for a in "$@"; do
  case "$a" in
    --no-build|--force|--dry-run|--skip-db) ARGS+=("$a") ;;
    *) echo "알 수 없는 옵션: $a"; exit 1 ;;
  esac
done

echo "============================================================"
echo " 관리자 메일함 배포   $(date '+%Y-%m-%d %H:%M:%S')"
echo " nginx는 다루지 않습니다. (서버에서 직접 관리)"
echo "============================================================"

echo "[1/3] 안전 배포 (git pull origin/dev · 프론트 빌드 · 재기동 · 롤백)"
bash deploy_server.sh ${ARGS[@]+"${ARGS[@]}"}

echo "[2/3] 메일함 DB 반영 (테이블/컬럼)"
bash scripts/ensure_mailbox_db.sh

echo "[3/3] 메일함 동작 점검"
docker exec -i -w /yp_project yp_flask python - <<'PY' || echo "  ⚠ 점검 실패 — docker logs yp_flask 확인"
from run import app
from models import db, User
from services import mailbox_pop3

c = app.test_client()
with app.app_context():
    row = db.session.query(User.id).filter(User.role.in_(['admin', 'leader'])).first()
    uid = row[0] if row else None
    cfg = app.config

    print("  POP3:", cfg.get('POP3_USER'), "@", cfg.get('POP3_HOST'), cfg.get('POP3_PORT'))
    if not cfg.get('POP3_PASSWORD') or not cfg.get('POP3_USER'):
        print("  ⚠ POP3 계정 미설정 — 서버 .env 에 POP3_USER / POP3_PASSWORD 추가 필요")
    else:
        uids = mailbox_pop3.uid_list()
        print("  POP3 수신함:", len(uids), "통")

    if uid:
        with c.session_transaction() as s:
            s['user_id'] = uid
            s['role'] = 'admin'
        for path in ('/admin/mailbox', '/api/admin/inbox?limit=1', '/api/admin/inbox/status'):
            r = c.get(path)
            print(f"  {path:34s} {r.status_code}")
        if c.get('/admin/mailbox').status_code != 200:
            raise SystemExit('메일함 페이지 응답 이상')
    else:
        print("  ⚠ admin/leader 계정이 없어 로그인 점검 생략")
PY

echo ""
echo "=== 최종 확인 ==="
curl -s -o /dev/null -w "  /              -> %{http_code}\n" http://127.0.0.1:5000/ || true
curl -s -o /dev/null -w "  /admin/mailbox -> %{http_code}\n" http://127.0.0.1:5000/admin/mailbox || true
echo ""
echo "✅ 완료"
echo "   - 관리자 페이지: https://unocum.kr/admin"
echo "   - 메일함:        https://unocum.kr/admin/mailbox"
echo "   - 로그:          logs/deploy_*.log"
echo ""
echo "※ /admin/mailbox 가 302/403 이면 로그인/권한 때문이며 정상입니다."
echo "※ nginx는 변경하지 않았습니다. 수동 절차는 nginx/README.md 참고."
