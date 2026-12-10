"""관리자 권한 점검 (로컬, 읽기 전용).

실행:
  docker exec -i -w /yp_project yp_flask python scripts/check_admin_permissions.py

각 테스트 계정으로:
  - 담당 페이지별 API 접근 여부
  - 화면에 보여야 하는 관리 메뉴(예상값)
를 출력합니다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from run import app
from models import User

ACCOUNTS = [
    ('test_leader@local.test', 'leader', ''),
    ('test_yard@local.test', 'admin', 'yard'),
    ('test_news@local.test', 'admin', 'admin_news'),
    ('test_share@local.test', 'admin', 'admin_share'),
    ('test_constr@local.test', 'admin', 'admin_construction'),
    ('test_user@local.test', 'user', ''),
]

ALIASES = {
    'admin_proposals': ['admin_proposals', 'all_proposals', 'proposals'],
    'admin_users': ['admin_users'],
    'admin_news': ['admin_news', 'kr_news', 'world_news'],
    'admin_share': ['admin_share', 'share'],
    'admin_stores': ['admin_stores', 'stores'],
    'admin_alerts': ['admin_alerts'],
    'admin_construction': ['admin_construction', 'construction'],
    'admin_ai_train': ['admin_ai_train'],
    'yard': ['yard'],
    'ramp': ['ramp'],
}

# (메뉴명, 페이지키들, 모든 관리자 공통 여부, 책임자 전용)
MENUS = [
    ('대시보드', ['admin_proposals', 'all_proposals'], False, False),
    ('사용분석', [], True, False),
    ('회원관리', ['admin_users'], False, False),
    ('소식관리', ['admin_news'], False, False),
    ('공유관리', ['admin_share'], False, False),
    ('가게관리', ['admin_stores'], False, False),
    ('알림관리', ['admin_alerts'], False, False),
    ('공사알림관리', ['admin_construction'], False, False),
    ('마당관리', ['yard'], False, False),
    ('AI', ['admin_ai_train'], False, False),
    ('보류편지', ['admin_proposals', 'all_proposals'], False, False),
    ('경사로', ['ramp'], False, False),
    ('관리자 메일함', [], True, False),
    ('DB관리', [], False, True),
    ('페이지관리자', [], False, True),
    ('쪽지발송', [], False, True),
]

API_CHECKS = [
    ('마당관리', '/api/yard/admin'),
    ('회원관리', '/api/admin/users'),
    ('소식관리', '/api/admin/news'),
    ('공유관리', '/api/admin/share-reports'),
    ('AI', '/api/admin/ai-broadcasts'),
    ('공사알림', '/api/admin/construction-notices'),
]


def pages_of(mp):
    return [p.strip() for p in (mp or '').split(',') if p.strip()]


def has_page(role, pages, key):
    if role == 'leader':
        return True
    mp = pages_of(pages)
    return any(k in mp for k in ALIASES.get(key, [key]))


def visible_menus(role, mp):
    if role not in ('admin', 'leader'):
        return []
    out = []
    for label, keys, any_admin, leader_only in MENUS:
        if leader_only:
            if role == 'leader':
                out.append(label)
            continue
        if any_admin or role == 'leader' or any(has_page(role, mp, k) for k in keys):
            out.append(label)
    return out


def main():
    with app.app_context():
        missing = []
        users = {}
        for email, role, mp in ACCOUNTS:
            u = User.query.filter_by(email=email).first()
            if not u:
                missing.append(email)
            users[email] = u
        if missing:
            print("테스트 계정이 없습니다:", ', '.join(missing))
            print("먼저 생성하세요:")
            print("  docker exec -e YP_LOCAL_TEST_USERS=1 -i -w /yp_project yp_flask \\")
            print("    python scripts/create_local_admin_test_users.py")
            return

        c = app.test_client()
        for email, role, mp in ACCOUNTS:
            u = users[email]
            with c.session_transaction() as s:
                s['user_id'] = u.id
                s['role'] = u.role
                s['managed_pages'] = u.managed_pages or ''
            print("=" * 78)
            print(f"{email}  role={u.role}  담당={u.managed_pages or '(없음)'}")
            for label, path in API_CHECKS:
                code = c.get(path).status_code
                mark = 'O' if code == 200 else ('X' if code == 403 else str(code))
                print(f"  {label:8s} {path:38s} {code:3d}  {mark}")
            menus = visible_menus(u.role, u.managed_pages or '')
            print("  보여야 하는 관리 메뉴:", ', '.join(menus) if menus else '(없음)')


if __name__ == '__main__':
    main()
