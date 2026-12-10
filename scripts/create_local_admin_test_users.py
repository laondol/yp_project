"""로컬 확인용 관리자 테스트 계정 생성/삭제.

⚠ 서버에서는 실행하지 마세요. (로컬 DB 전용)

실행 (로컬):
  docker exec -e YP_LOCAL_TEST_USERS=1 -i -w /yp_project yp_flask \
    python scripts/create_local_admin_test_users.py

삭제:
  docker exec -e YP_LOCAL_TEST_USERS=1 -i -w /yp_project yp_flask \
    python scripts/create_local_admin_test_users.py --delete

계정 (비밀번호 공통: Test1234!)
  test_leader@local.test  leader  (전체)
  test_yard@local.test    admin   yard        (마당 담당)
  test_news@local.test    admin   admin_news  (소식 담당)
  test_user@local.test    user    (일반회원)
"""
import os
import sys
from hashlib import sha256

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if os.environ.get('YP_LOCAL_TEST_USERS') != '1':
    print("중단: 로컬 전용 스크립트입니다. YP_LOCAL_TEST_USERS=1 을 지정하세요.")
    sys.exit(1)

from werkzeug.security import generate_password_hash  # noqa: E402

from run import app  # noqa: E402
from models import db, User  # noqa: E402

PASSWORD = 'Test1234!'
SALT = 'ypsite_2026_client_hash'

ACCOUNTS = [
    ('test_leader@local.test', '테스트-책임자', 'leader', ''),
    ('test_yard@local.test', '테스트-마당', 'admin', 'yard'),
    ('test_news@local.test', '테스트-소식', 'admin', 'admin_news'),
    ('test_share@local.test', '테스트-공유', 'admin', 'admin_share'),
    ('test_constr@local.test', '테스트-공사', 'admin', 'admin_construction'),
    ('test_user@local.test', '테스트-일반', 'user', ''),
]


def client_hash(password: str) -> str:
    """프론트(login)와 동일한 클라이언트 해시."""
    return sha256((SALT + password).encode('utf-8')).hexdigest()


def main():
    delete = '--delete' in sys.argv

    with app.app_context():
        if delete:
            for email, _, _, _ in ACCOUNTS:
                u = User.query.filter_by(email=email).first()
                if u:
                    db.session.delete(u)
                    print(f"삭제: {email}")
            db.session.commit()
            print("완료")
            return

        pw_hash = generate_password_hash(client_hash(PASSWORD))
        for email, name, role, pages in ACCOUNTS:
            u = User.query.filter_by(email=email).first()
            if not u:
                u = User(email=email)
                db.session.add(u)
            u.username = name
            u.real_name = name
            u.password = pw_hash
            u.password_v2 = True
            u.role = role
            u.managed_pages = pages
            u.email_verified = True
            u.is_verified_resident = True
        db.session.commit()

        print("로컬 테스트 계정 준비 완료 (비밀번호: %s)" % PASSWORD)
        print("-" * 78)
        for email, name, role, pages in ACCOUNTS:
            print(f"  {email:26s} role={role:7s} 담당={pages or '(없음)'}")
        print("-" * 78)
        print("로그인 후 상단 '관리' 메뉴와 /admin 좌측 메뉴를 확인하세요.")


if __name__ == '__main__':
    main()
