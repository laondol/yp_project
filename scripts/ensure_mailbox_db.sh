#!/bin/bash
# 관리자 메일함 테이블/컬럼 보장 (서버에서 실행)
# - email_log / mail_seen / mail_archive 테이블 생성
# - mail_archive.kind 컬럼 추가 (없을 때)
set -Eeuo pipefail
cd "$(dirname "$0")/.."

echo "[MAIL-DB] 관리자 메일함 DB 반영"
docker exec -i -w /yp_project yp_flask python - <<'PY'
from run import app
from models import db
from sqlalchemy import inspect, text

with app.app_context():
    db.create_all()
    insp = inspect(db.engine)
    tables = set(insp.get_table_names())
    ok = True
    for t in ('email_log', 'mail_seen', 'mail_archive'):
        exists = t in tables
        ok = ok and exists
        print(f"  - {t}: {'OK' if exists else 'MISSING'}")
    if 'mail_archive' in tables:
        cols = {c['name'] for c in insp.get_columns('mail_archive')}
        if 'kind' not in cols:
            db.session.execute(text(
                "ALTER TABLE mail_archive ADD COLUMN kind VARCHAR(20) DEFAULT 'deleted'"))
            db.session.commit()
            print("  - mail_archive.kind: 추가됨")
        else:
            print("  - mail_archive.kind: OK")
    print("  DB 반영 완료" if ok else "  ⚠ 일부 테이블 누락 — 로그 확인")
PY
