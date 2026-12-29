import os
from datetime import datetime
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'))
from flask import current_app, Flask, send_file, send_from_directory, request, jsonify, session
from flask_migrate import Migrate
from config import Config
from models import db, User
from tongbot_routes import tongbot_bp
from route_modules.construction_bp import construction_bp
from route_modules.share_bp import share_bp
from route_modules.legal_bp import legal_bp
from route_modules.village_bp import village_bp
from route_modules.friends_bp import friends_bp
from route_modules.user_bp import user_bp
from route_modules.board_bp import board_bp
from route_modules.admin_bp import admin_bp
from route_modules.news_bp import news_bp

from route_modules.search_bp import search_bp
from route_modules.message_bp import message_bp
from route_modules.service_bp import service_bp
from route_modules.auth_bp import auth_bp
from route_modules.page_bp import page_bp
from route_modules.psycho_bp import psycho_bp
from route_modules.epub_bp import epub_bp
from route_modules.guide_bp import guide_bp
from route_modules.did_bp import did_bp
from route_modules.note_bp import note_bp
from route_modules.yard_bp import yard_bp
from route_modules.discussion_bp import discussion_bp
from route_modules.sso_bp import sso_bp
try:
    from route_modules.app_bp import app_bp
except Exception as _app_bp_err:  # 선택 기능(모바일 앱 API) 미설치 시에도 서버는 기동
    app_bp = None
    print(f'[WARN] 모바일 앱 API 비활성화: {_app_bp_err}')
from werkzeug.security import generate_password_hash
import sys
import os
import time

# 한국 시간 (KST, UTC+9) 사용
os.environ['TZ'] = 'Asia/Seoul'
try:
    time.tzset()
except AttributeError:
    pass  # Windows는 tzset() 미지원
        
# 🎯 [경로 패치]: 이 파일(run.py)이 있는 폴더를 파이썬 탐색 경로 1순위로 강제 지정합니다.
# 이 코드가 있으면 이중 폴더 구조에서도 절대 에러가 나지 않습니다.
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, current_dir)

def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    
    # DB 초기화 (순환 참조 원천 해결)
    db.init_app(app)
    Migrate(app, db)

    # OAuth2 초기화 (Google/Kakao/Naver)
    from services.oauth import init_oauth
    init_oauth(app)
    
    # Jinja2 커스텀 필터 등록
    import json as _json
    app.jinja_env.filters['fromjson'] = lambda s: _json.loads(s) if s else []
    app.jinja_env.filters['comma'] = lambda v: f'{int(v or 0):,}'
    from markupsafe import Markup
    app.jinja_env.globals['nip'] = lambda: '닢'

    # 웹 경로 등록
    app.register_blueprint(tongbot_bp)
    app.register_blueprint(construction_bp)
    app.register_blueprint(share_bp)
    app.register_blueprint(legal_bp)
    app.register_blueprint(village_bp)
    app.register_blueprint(friends_bp)
    app.register_blueprint(user_bp)
    app.register_blueprint(board_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(news_bp)
    app.register_blueprint(yard_bp)

    app.register_blueprint(search_bp)
    app.register_blueprint(message_bp)
    app.register_blueprint(service_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(page_bp)
    app.register_blueprint(psycho_bp)
    app.register_blueprint(epub_bp)
    app.register_blueprint(guide_bp)
    app.register_blueprint(did_bp)
    app.register_blueprint(note_bp)
    app.register_blueprint(discussion_bp)
    app.register_blueprint(sso_bp)
    if app_bp is not None:
        app.register_blueprint(app_bp)
    
    # gunicorn에서도 실행되도록 초기화 보장
    with app.app_context():
        # 워커 동시 부팅 시 create_all 경합 방지: 실패 시 재시도 (다른 워커가 테이블 생성 완료 후 통과)
        import time as _time
        for _attempt in range(4):
            try:
                db.create_all()
                break
            except Exception as _ce:
                if _attempt >= 3:
                    raise
                print(f'[create_all] race retry {_attempt + 1}/3: {type(_ce).__name__}')
                _time.sleep(1.5)
        # 신규 컬럼 자동 추가 (기존 DB 마이그레이션)
        from sqlalchemy import inspect as _sa_inspect, text as _sa_text
        try:
            _inspector = _sa_inspect(db.engine)
            _tbls = _inspector.get_table_names()
            if 'tong_bot_memo' in _tbls:
                _cols = [c['name'] for c in _inspector.get_columns('tong_bot_memo')]
                if 'end_date' not in _cols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text('ALTER TABLE tong_bot_memo ADD COLUMN end_date TIMESTAMP'))
                        _conn.commit()
                if 'reminder_at' not in _cols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text('ALTER TABLE tong_bot_memo ADD COLUMN reminder_at TIMESTAMP'))
                        _conn.commit()
            if 'schedule_reminder_log' in _tbls:
                _cols = [c['name'] for c in _inspector.get_columns('schedule_reminder_log')]
                if 'kind' not in _cols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text("ALTER TABLE schedule_reminder_log ADD COLUMN kind VARCHAR(10) DEFAULT 'schedule'"))
                        _conn.commit()
                if 'memo_id' not in _cols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text('ALTER TABLE schedule_reminder_log ADD COLUMN memo_id INT'))
                        _conn.commit()
            if 'tong_bot_schedule' in _tbls:
                _cols = [c['name'] for c in _inspector.get_columns('tong_bot_schedule')]
                if 'repeat_lastday' not in _cols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text('ALTER TABLE tong_bot_schedule ADD COLUMN repeat_lastday BOOLEAN DEFAULT FALSE'))
                        _conn.commit()
                if 'route_dirty' not in _cols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text('ALTER TABLE tong_bot_schedule ADD COLUMN route_dirty BOOLEAN DEFAULT FALSE'))
                        _conn.commit()
                    # 초기 마이그레이션(컬럼 최초 추가 시에만): 기존 모든 모일정에 dirty 표시 → 다음 스케줄러 주기에서 전체 재생성
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text(
                            "UPDATE tong_bot_schedule SET route_dirty = TRUE WHERE "
                            "location IS NOT NULL AND location != '' AND "
                            "(kind IS NULL OR kind IN ('base','occurrence')) AND "
                            "title NOT LIKE '%이동%' AND title NOT LIKE '%귀가%'"))
                        _conn.commit()
            # 블록 순서 필드 (인트로페이지)
            if 'user' in _tbls:
                _ucols = [c['name'] for c in _inspector.get_columns('user')]
                if 'block_order_profile' not in _ucols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text("ALTER TABLE \"user\" ADD COLUMN block_order_profile TEXT"))
                        _conn.commit()
                if 'block_order_intro' not in _ucols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text("ALTER TABLE \"user\" ADD COLUMN block_order_intro TEXT"))
                        _conn.commit()
                if 'intro_page_enabled' not in _ucols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text("ALTER TABLE \"user\" ADD COLUMN intro_page_enabled BOOLEAN DEFAULT FALSE"))
                        _conn.commit()
                if 'password_v2' not in _ucols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text("ALTER TABLE \"user\" ADD COLUMN password_v2 BOOLEAN DEFAULT FALSE"))
                        _conn.commit()
# 공유마당·자동 발송·반려 보관 컬럼
            if 'share_report' in _tbls:
                _scols = [c['name'] for c in _inspector.get_columns('share_report')]
                if 'auto_sent' not in _scols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text('ALTER TABLE share_report ADD COLUMN auto_sent BOOLEAN DEFAULT FALSE'))
                        _conn.commit()
                if 'rejected_at' not in _scols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text('ALTER TABLE share_report ADD COLUMN rejected_at TIMESTAMP'))
                        _conn.commit()
            if 'post' in _tbls:
                _pcols = [c['name'] for c in _inspector.get_columns('post')]
                if 'latitude' not in _pcols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text('ALTER TABLE post ADD COLUMN latitude FLOAT'))
                        _conn.commit()
                if 'longitude' not in _pcols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text('ALTER TABLE post ADD COLUMN longitude FLOAT'))
                        _conn.commit()
                if 'address' not in _pcols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text('ALTER TABLE post ADD COLUMN address VARCHAR(300)'))
                        _conn.commit()
            # 건축공사 도로명 주소 컬럼
            if 'construction_notice' in _tbls:
                _cncols = [c['name'] for c in _inspector.get_columns('construction_notice')]
                if 'address' not in _cncols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text('ALTER TABLE construction_notice ADD COLUMN address VARCHAR(300)'))
                        _conn.commit()
                        # 건축공사 id 시퀀스 보장 (프로덕션에서 seq 누락 시 싱크 NotNullViolation 방지)
            if 'construction_notice' in _tbls:
                _cn_id = next((c for c in _inspector.get_columns('construction_notice') if c['name'] == 'id'), None)
                if _cn_id is not None and not _cn_id.get('default'):
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text('CREATE SEQUENCE IF NOT EXISTS construction_notice_id_seq INCREMENT 1 START 1'))
                        _max = _conn.execute(_sa_text('SELECT COALESCE(MAX(id), 0) FROM construction_notice')).scalar() or 0
                        _conn.execute(_sa_text('SELECT setval("construction_notice_id_seq", ' + str(int(_max)) + ')'))
                        _conn.execute(_sa_text('ALTER TABLE construction_notice ALTER COLUMN id SET DEFAULT nextval("construction_notice_id_seq")'))
                        _conn.execute(_sa_text('ALTER SEQUENCE construction_notice_id_seq OWNED BY construction_notice.id'))
                        _conn.commit()
            # 뉴스 published_at (122ee23 추가분: 프로덕션에 누락 시 자동 보완)
            if 'news_article' in _tbls:
                _ncols = [c['name'] for c in _inspector.get_columns('news_article')]
                if 'published_at' not in _ncols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text('ALTER TABLE news_article ADD COLUMN published_at TIMESTAMP WITH TIME ZONE'))
                        _conn.commit()
            # 노동뉴스(labor_news_article) 테이블: 없으면 생성, 있으면 누락 컬럼 자동 보완
            _labor_news_ddl = (
                "CREATE TABLE IF NOT EXISTS labor_news_article ("
                "id SERIAL PRIMARY KEY, title VARCHAR(300) NOT NULL, summary TEXT, content TEXT, "
                "source_url TEXT, source_name VARCHAR(200), category VARCHAR(50) DEFAULT '정책정보', "
                "is_selected BOOLEAN DEFAULT FALSE, is_ai_generated BOOLEAN DEFAULT FALSE, "
                "ai_reason TEXT, created_by INTEGER, created_at TIMESTAMP, updated_at TIMESTAMP)"
            )
            with db.engine.connect() as _conn:
                _conn.execute(_sa_text(_labor_news_ddl))
                _conn.commit()
            if 'labor_news_article' in _tbls:
                _lcols = [c['name'] for c in _inspector.get_columns('labor_news_article')]
                for _col_def in [
                    ('source_url', 'TEXT'),
                    ('source_name', "VARCHAR(200)"),
                    ('category', "VARCHAR(50) DEFAULT '정책정보'"),
                    ('is_selected', 'BOOLEAN DEFAULT FALSE'),
                    ('is_ai_generated', 'BOOLEAN DEFAULT FALSE'),
                    ('ai_reason', 'TEXT'),
                    ('created_by', 'INTEGER'),
                    ('created_at', 'TIMESTAMP'),
                    ('updated_at', 'TIMESTAMP'),
                ]:
                    if _col_def[0] not in _lcols:
                        with db.engine.connect() as _conn:
                            _conn.execute(_sa_text(f'ALTER TABLE labor_news_article ADD COLUMN {_col_def[0]} {_col_def[1]}'))
                            _conn.commit()
                # like_count, dislike_count 컬럼 추가
                for _col_def in [
                    ('like_count', 'INTEGER DEFAULT 0'),
                    ('dislike_count', 'INTEGER DEFAULT 0'),
                ]:
                    if _col_def[0] not in _lcols:
                        with db.engine.connect() as _conn:
                            _conn.execute(_sa_text(f'ALTER TABLE labor_news_article ADD COLUMN {_col_def[0]} {_col_def[1]}'))
                            _conn.commit()
            # labor_news_vote 테이블 (노동뉴스 투표 기록)
            _vote_ddl = (
                "CREATE TABLE IF NOT EXISTS labor_news_vote ("
                "id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL, labor_news_id INTEGER NOT NULL, "
                "vote VARCHAR(10) DEFAULT 'like', cost INTEGER DEFAULT 1, created_at TIMESTAMP)"
            )
            with db.engine.connect() as _conn:
                _conn.execute(_sa_text(_vote_ddl))
                _conn.commit()
            # 공유마당 투표 테이블 (share_vote)
            _share_vote_ddl = (
                "CREATE TABLE IF NOT EXISTS share_vote ("
                "id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL, share_id INTEGER NOT NULL, "
                "vote VARCHAR(10) DEFAULT 'like', cost INTEGER DEFAULT 1, created_at TIMESTAMP)"
            )
            with db.engine.connect() as _conn:
                _conn.execute(_sa_text(_share_vote_ddl))
                _conn.commit()
            # 마을지기 홍보 지도 테이블 (신규: village_place_category / village_place / village_place_report)
            _place_ddl = [
                ("CREATE TABLE IF NOT EXISTS village_place_category ("
                 "id SERIAL PRIMARY KEY, myeon VARCHAR(20), ri VARCHAR(20), name VARCHAR(100) NOT NULL, "
                 "icon VARCHAR(10) DEFAULT '📍', color VARCHAR(20) DEFAULT '#6c757d', sort_order INTEGER DEFAULT 0, "
                 "created_by INTEGER, created_at TIMESTAMP)"),
                ("CREATE TABLE IF NOT EXISTS village_place ("
                 "id SERIAL PRIMARY KEY, myeon VARCHAR(20), ri VARCHAR(20), category_id INTEGER, name VARCHAR(200) NOT NULL, "
                 "address VARCHAR(300), latitude FLOAT, longitude FLOAT, description TEXT, story TEXT, "
                 "open_hr VARCHAR(100), tel VARCHAR(30), website VARCHAR(300), media TEXT DEFAULT '[]', "
                 "tags VARCHAR(300) DEFAULT '', status VARCHAR(20) DEFAULT 'pending', submitted_by INTEGER, "
                 "approved_by INTEGER, created_at TIMESTAMP, updated_at TIMESTAMP, "
                 "FOREIGN KEY(category_id) REFERENCES village_place_category(id))"),
                ("CREATE TABLE IF NOT EXISTS village_place_report ("
                 "id SERIAL PRIMARY KEY, place_id INTEGER NOT NULL, user_id INTEGER NOT NULL, "
                 "report_type VARCHAR(20) NOT NULL, comment TEXT, created_at TIMESTAMP, "
                 "FOREIGN KEY(place_id) REFERENCES village_place(id))"),
            ]
            for _ddl in _place_ddl:
                with db.engine.connect() as _conn:
                    _conn.execute(_sa_text(_ddl))
                    _conn.commit()
            # 편지 공지성 플래그 (시스템·관리메뉴 발신 표시)
            if 'message' in _tbls:
                _mcols = [c['name'] for c in _inspector.get_columns('message')]
                if 'is_notice' not in _mcols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text(
                            'ALTER TABLE message ADD COLUMN is_notice BOOLEAN NOT NULL DEFAULT FALSE'))
                        # 최초 추가 시에만 기존 데이터 백필: 편지보내기 외 발송(시스템 자동알림 등) → 공지
                        # - 시스템명/무발신자, 법률상담(private), 벗 신청 알림, 토론 요약
                        # - 공직자 발신 중 수신자와 비벗 (벗끼리 개인 편지는 제외)
                        _conn.execute(_sa_text(
                            "UPDATE message SET is_notice = TRUE "
                            "WHERE sender_id IS NULL "
                            "OR sender_name = '함께사는양평' "
                            "OR letter_type = 'private' "
                            "OR subject IN ('👋 벗 신청', '✅ 벗 신청 수락', '❌ 벗 신청 거절') "
                            "OR subject LIKE '[토론 요약]%' "
                            "OR (sender_role IN ('admin','leader') "
                            "  AND NOT EXISTS (SELECT 1 FROM friend f WHERE f.status = 'accepted' "
                            "    AND ((f.requester_id = message.sender_id AND f.receiver_id = message.receiver_id) "
                            "      OR (f.requester_id = message.receiver_id AND f.receiver_id = message.sender_id)))"))
                        _conn.commit()
                    print("[OK] message.is_notice 컬럼 추가 + 기존 공지 데이터 백필")
                if 'sender_archived' not in _mcols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text(
                            'ALTER TABLE message ADD COLUMN sender_archived BOOLEAN NOT NULL DEFAULT FALSE'))
                        _conn.commit()
                    print("[OK] message.sender_archived 컬럼 추가")
                if 'receiver_deleted' not in _mcols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text(
                            'ALTER TABLE message ADD COLUMN receiver_deleted BOOLEAN NOT NULL DEFAULT FALSE'))
                        _conn.commit()
                    print("[OK] message.receiver_deleted 컬럼 추가")
                if 'view_count' not in _mcols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text(
                            'ALTER TABLE message ADD COLUMN view_count INTEGER NOT NULL DEFAULT 0'))
                        _conn.commit()
                    print("[OK] message.view_count 컬럼 추가")
            # 삭제한 뉴스 URL 블랙리스트 (자동 수집 재등록 영구 차단)
            with db.engine.connect() as _conn:
                _conn.execute(_sa_text(
                    "CREATE TABLE IF NOT EXISTS news_deleted_url ("
                    "id SERIAL PRIMARY KEY, url TEXT NOT NULL UNIQUE, deleted_at TIMESTAMP)"))
                _conn.commit()
            # 마당 공지 분류 정리: 제목 기준 입찰/공지 판별 (전 플랫폼 공통)
            # ※ 승인된 글(is_approved=true)은 관리자 분류 우선 — 자동 재분류하지 않음
            with db.engine.connect() as _conn:
                # 0) 게시판 아이콘 텍스트 '새글' 제거 (제목 끝에 붙는 스크레이핑 잔재)
                _conn.execute(_sa_text(
                    "UPDATE yard_post SET title = trim(regexp_replace(title, '새글$', '')) "
                    "WHERE title LIKE '%새글'"))
                # 1) 입찰성(입찰/개찰) 제목 → 입찰
                _conn.execute(_sa_text(
                    "UPDATE yard_post SET category='bid', "
                    "title='[입찰] ' || regexp_replace(title, '^\\[[^]]+\\]\\s*', '') "
                    "WHERE is_approved = false AND category IN ('event','notice') "
                    "AND (regexp_replace(title, '^\\[[^]]+\\]\\s*', '') LIKE '%입찰%' "
                    "OR regexp_replace(title, '^\\[[^]]+\\]\\s*', '') LIKE '%개찰%')"))
                # 2) 공지·공고·알림 제목 → 공지
                _conn.execute(_sa_text(
                    "UPDATE yard_post SET category='notice' "
                    "WHERE is_approved = false AND category='event' "
                    "AND regexp_replace(title, '^\\[[^]]+\\]\\s*', '') ~ '공지|공고|알림'"))
                # 3) 행사 조건(장소+일정) 미충족인 미승인 공식게시판 글 → 공지 + 게시판 prefix
                #    (구 규칙: 무키워드 공지→행사 복원은 폐지 — 행사 기준은 장소와 일정 유무로 판별)
                _conn.execute(_sa_text(
                    "UPDATE yard_post SET category='notice', "
                    "title = CASE platform "
                    "WHEN 'yp21_gonggo' THEN '[군청공고] ' "
                    "WHEN 'ypedu' THEN '[평생학습공지] ' "
                    "WHEN 'ypedu_notice' THEN '[평생학습공지] ' "
                    "WHEN 'tour_yp21' THEN '[관광] ' "
                    "ELSE '[군청공지] ' END || "
                    "regexp_replace(title, '^\\[[^]]+\\]\\s*', '') "
                    "WHERE is_approved = false AND category='event' "
                    "AND platform IN ('yp21','yp21_gonggo','ypedu','ypedu_notice','tour_yp21') "
                    "AND (event_date IS NULL OR event_place IS NULL) "
                    "AND title NOT LIKE '[입찰]%'"))
                _conn.commit()
            print("[OK] yard 공지 category 정리")
            # 과거 건 중 미승인 건 즉시 삭제 (승인 건은 후기로 유지, 연관 일정 먼저 삭제)
            # ① 일정이 있고 지난 건 ② 일정 없는 건은 어제 이전 수집분 — 일정이 미래인 건 유지
            with db.engine.connect() as _conn:
                _conn.execute(_sa_text(
                    "CREATE TABLE IF NOT EXISTS yard_deleted_url ("
                    "id SERIAL PRIMARY KEY, url TEXT NOT NULL UNIQUE, deleted_at TIMESTAMP)"))
                _conn.execute(_sa_text(
                    "INSERT INTO yard_deleted_url (url, deleted_at) "
                    "SELECT source_url, now() FROM yard_post "
                    "WHERE is_approved = false AND source_url IS NOT NULL AND source_url <> '' AND ("
                    "(COALESCE(event_end, event_date) IS NOT NULL AND COALESCE(event_end, event_date)::date < CURRENT_DATE)"
                    " OR (COALESCE(event_end, event_date) IS NULL AND created_at::date < CURRENT_DATE)) "
                    "ON CONFLICT (url) DO NOTHING"))
                _conn.execute(_sa_text(
                    "DELETE FROM yard_schedule WHERE post_id IN ("
                    "SELECT id FROM yard_post WHERE is_approved = false AND ("
                    "(COALESCE(event_end, event_date) IS NOT NULL AND COALESCE(event_end, event_date)::date < CURRENT_DATE)"
                    " OR (COALESCE(event_end, event_date) IS NULL AND created_at::date < CURRENT_DATE)))"))
                _conn.execute(_sa_text(
                    "DELETE FROM yard_post WHERE is_approved = false AND ("
                    "(COALESCE(event_end, event_date) IS NOT NULL AND COALESCE(event_end, event_date)::date < CURRENT_DATE)"
                    " OR (COALESCE(event_end, event_date) IS NULL AND created_at::date < CURRENT_DATE))"))
                _conn.commit()
            # 노트: 공개 뷰 댓글 허용 옵션
            if 'note' in _tbls:
                _ncols = [c['name'] for c in _inspector.get_columns('note')]
                if 'allow_comments' not in _ncols:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text(
                            'ALTER TABLE note ADD COLUMN allow_comments BOOLEAN DEFAULT TRUE'))
                        _conn.commit()
                    print("[OK] note.allow_comments 컬럼 추가")
            # bot_knowledge.id 시퀀스 복구 (시퀀스 누락 시 id null → NotNullViolation → 세션 오염 유발)
            if 'bot_knowledge' in _tbls:
                _seq_sql = [
                    "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM information_schema.sequences WHERE sequence_name='bot_knowledge_id_seq') THEN "
                    "CREATE SEQUENCE bot_knowledge_id_seq; END IF; END $$;",
                    "ALTER TABLE bot_knowledge ALTER COLUMN id SET DEFAULT nextval('bot_knowledge_id_seq')",
                    "SELECT setval('bot_knowledge_id_seq', GREATEST(COALESCE((SELECT MAX(id) FROM bot_knowledge), 1), 1))",
                ]
                for _sql in _seq_sql:
                    with db.engine.connect() as _conn:
                        _conn.execute(_sa_text(_sql))
                        _conn.commit()
            if 'mail_seen' in _tbls:
                _mcols = [c['name'] for c in _inspector.get_columns('mail_seen')]
                for _col, _def in [
                    ('ai_verdict', "VARCHAR(20) DEFAULT ''"),
                    ('ai_score', 'INTEGER DEFAULT 0'),
                    ('ai_reason', 'TEXT'),
                    ('ai_checked_at', 'TIMESTAMP'),
                ]:
                    if _col not in _mcols:
                        with db.engine.connect() as _conn:
                            _conn.execute(_sa_text(f'ALTER TABLE mail_seen ADD COLUMN {_col} {_def}'))
                            _conn.commit()
            print("[OK] 신규 컬럼 마이그레이션 완료")
        except Exception as e:
            print(f"[SKIP] 컬럼 마이그레이션: {e}")
        if not User.query.first():
            hashed_pw = generate_password_hash('pw1234')
            demo_users = [
                User(username='admin1', email='admin@unocum.kr', password=hashed_pw, role='admin', real_name="홍길동", phone="010-1111-2222", town="양평읍", village="양근리", is_verified_resident=True),
                User(username='leader1', email='eou@kakao.com', password=hashed_pw, role='leader', real_name="이순신", phone="010-3333-4444", town="강상면", village="병산리", is_verified_resident=True, managed_pages='legal,psycho,village,ramp'),
                User(username='user1', email='user@test.com', password=hashed_pw, role='user', real_name="강감찬", phone="010-5555-6666", town="용문면", village="다문리", is_verified_resident=False)
            ]
            for u in demo_users:
                db.session.add(u)
            db.session.commit()
            print("[OK] Demo accounts created (pw: pw1234)")

    return app

app = create_app()

@app.before_request
def block_legacy_attachment_paths():
    # 일반 첨부파일은 /files/ 다운로드 라우트로만 제공한다.
    if request.path.startswith('/static/uploads/general_files'):
        return 'Not Found', 404


@app.before_request
def nas_static_upload_fallback():
    """로컬에 없는 업로드 파일은 NAS에서 스트리밍 제공 (큰 파일 NAS-only 대응)."""
    if request.method not in ('GET', 'HEAD') or not request.path.startswith('/static/uploads/'):
        return None
    try:
        from services.nas_storage import static_fallback_response
        resp = static_fallback_response(request.path)
        if resp is not None:
            return resp
    except Exception as e:
        try:
            current_app.logger.warning('[NAS] 정적 파일 폴백 실패 %s: %s', request.path, e)
        except Exception:
            pass
    return None

_APP_STARTED_AT = datetime.now().isoformat(timespec='seconds')


def _current_commit():
    """실행 중 코드의 커밋 (git 바이너리 없이 .git에서 읽음)"""
    try:
        root = os.path.dirname(os.path.abspath(__file__))
        head_path = os.path.join(root, '.git', 'HEAD')
        with open(head_path, 'r', encoding='utf-8') as f:
            head = f.read().strip()
        if head.startswith('ref: '):
            ref_path = os.path.join(root, '.git', head[5:].strip())
            if os.path.exists(ref_path):
                with open(ref_path, 'r', encoding='utf-8') as f:
                    return f.read().strip()[:7]
            packed = os.path.join(root, '.git', 'packed-refs')
            if os.path.exists(packed):
                ref = head[5:].strip()
                with open(packed, 'r', encoding='utf-8') as f:
                    for line in f:
                        parts = line.strip().split(' ')
                        if len(parts) == 2 and parts[1] == ref:
                            return parts[0][:7]
        return head[:7] or 'unknown'
    except Exception:
        return 'unknown'


@app.route('/api/version')
def api_version():
    """실행 중인 코드 버전 (배포 검증용)"""
    return jsonify({"commit": _current_commit(), "started_at": _APP_STARTED_AT})


@app.route('/robots.txt')
def robots_txt():
    return send_from_directory('static', 'robots.txt', mimetype='text/plain')

@app.route('/sitemap.xml')
def sitemap_xml():
    return send_from_directory('static', 'sitemap.xml', mimetype='application/xml')

@app.route('/', defaults={'path': ''})
@app.route('/<path:path>')
def spa_fallback(path):
    # SPA 클라이언트 라우트 직접접속/새로고침 지원 (API·정적자산은 개별 라우트가 우선)
    if path.startswith('api/'):
        return 'Not Found', 404
    # 마당은 회원 전용: 비로그인 직접 접근(검색·링크 공유) 차단
    if path == 'yard' or path.startswith('yard/'):
        from flask import session as _fs, redirect as _fr
        if not _fs.get('user_id'):
            return _fr('/login?next=/%s' % path, code=302)
    _dist = os.path.join(app.root_path, 'frontend', 'dist')
    _file = os.path.normpath(os.path.join(_dist, path))
    # dist 내부 실제 파일이면 우선 서빙 (경로 탈출 방지)
    if path and _file.startswith(_dist) and os.path.isfile(_file):
        resp = send_file(_file)
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        return resp
    _idx = os.path.join(_dist, 'index.html')
    if os.path.exists(_idx):
        resp = send_file(_idx)
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        return resp
    return 'Not Found', 404

@app.route('/healthz')
def healthz():
    return 'ok', 200


_ACCESS_SKIP = (
    '/static', '/assets', '/favicon', '/robots.txt', '/manifest',
    '/api/user/notification-summary', '/api/bot/schedule/reminders',
    '/api/admin/usage', '/health', '/healthz', '/api/health', '/favicon.ico',
)


@app.after_request
def log_app_access(resp):
    """관리자 사용량 모니터링용 접속 로그 (정적/폴링 제외)"""
    try:
        if request.method == 'OPTIONS':
            return resp
        path = request.path or ''
        if path.startswith(_ACCESS_SKIP):
            return resp
        fwd = request.headers.get('X-Forwarded-For') or ''
        ip = fwd.split(',')[0].strip() or (request.remote_addr or '')
        uid = session.get('user_id')
        ua = (request.headers.get('User-Agent') or '')[:300]
        from sqlalchemy import text as _sa_text
        with db.engine.begin() as conn:
            conn.execute(_sa_text(
                'INSERT INTO app_access_log (user_id, ip, method, path, status, ua, created_at) '
                'VALUES (:u, :i, :m, :p, :s, :a, now())'),
                {'u': uid, 'i': ip[:64], 'm': request.method[:8],
                 'p': path[:200], 's': resp.status_code, 'a': ua})
    except Exception as e:
        try:
            print('[ACCESS LOG]', e)
        except Exception:
            pass
    return resp


@app.after_request
def security_headers(resp):
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['X-Frame-Options'] = 'SAMEORIGIN'
    resp.headers['X-XSS-Protection'] = '1; mode=block'
    resp.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    if request.path.startswith('/yard') or request.path.startswith('/api/yard'):
        resp.headers['X-Robots-Tag'] = 'noindex, nofollow, noarchive'
    if resp.mimetype == 'text/html':
        resp.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        resp.headers['Pragma'] = 'no-cache'
        resp.headers['Expires'] = '0'
    return resp

if __name__ == '__main__':
    print("[함께사는양평] 통합 관제 서버가 켜졌습니다. http://127.0.0.1:5000")
    app.run(host='0.0.0.0', port=5000, debug=True)

# generic auto-add missing model columns (for DBs initialized via db.create_all)
with app.app_context():
    try:
        from sqlalchemy import inspect as _sa_insp2, text as _sa_text
        _insp2 = _sa_insp2(db.engine)
        _tables2 = set(_insp2.get_table_names())
        for _model in db.metadata.tables.values():
            _t = _model.name
            if _t not in _tables2:
                continue
            _existing2 = {c['name'] for c in _insp2.get_columns(_t)}
            for _col in _model.columns:
                if _col.name in _existing2:
                    continue
                try:
                    _ctype = _col.type.compile(dialect=db.engine.dialect)
                except Exception:
                    _ctype = 'TEXT'
                _alter = 'ALTER TABLE %s ADD COLUMN %s %s' % (_t, _col.name, _ctype)
                try:
                    with db.engine.connect() as _c:
                        _c.execute(_sa_text(_alter))
                        _c.commit()
                    print('[auto-add] %s.%s added' % (_t, _col.name))
                except Exception as _ae:
                    print('[auto-add] %s.%s failed: %s' % (_t, _col.name, _ae))
        try:
            with db.engine.connect() as _c:
                _c.execute(_sa_text('CREATE UNIQUE INDEX IF NOT EXISTS uq_schedule_source_source_id ON tong_bot_schedule (source, source_id)'))
                _c.commit()
        except Exception as _ie:
            print('[auto-index] uq_schedule_source_source_id: %s' % _ie)
    except Exception as _e:
        print('[SKIP] generic auto-add: %s' % _e)
