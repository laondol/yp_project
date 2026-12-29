import os
import time
import threading
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env'))

from flask import Flask
from flask_migrate import Migrate
from config import Config
from models import db, User, PointHistory, Post, Message, Friend, TongBotSchedule, LegalPost, PsychoPost
from werkzeug.security import generate_password_hash

import sys
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, current_dir)


def create_scheduler_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    db.init_app(app)
    Migrate(app, db)
    return app


def run_cache_scheduler(app):
    time.sleep(10)
    while True:
        try:
            with app.app_context():
                from services.cache_refresh import refresh_all_caches
                refresh_all_caches()
        except Exception as e:
            print(f"[CACHE] error: {e}")
        time.sleep(600)


def run_notification_scheduler(app):
    time.sleep(5)
    while True:
        try:
            with app.app_context():
                from tongbot_routes import run_notification_check
                run_notification_check()
        except Exception as e:
            print(f'[NOTI] error: {e}')
        time.sleep(30)


def _check_admin_mail(app):
    from datetime import datetime
    from urllib.parse import quote
    from models import db, MailSeen, User, PushSubscription
    from services import mailbox_pop3 as mb
    from services.push import send_push

    uids = mb.uid_list()
    if not uids:
        return
    rows = mb.list_inbox(limit=min(100, len(uids)))
    baseline = MailSeen.query.filter_by(uid='__baseline__').first()
    if not baseline:
        known0 = {row[0] for row in MailSeen.query.with_entities(MailSeen.uid).all()}
        for r in rows:
            if r['uid'] in known0:
                continue
            db.session.add(MailSeen(
                uid=r['uid'], from_addr=r.get('from_addr'),
                subject=r.get('subject'), received_at=r.get('date'),
                priority=False, seen=True, notified_at=datetime.now()))
        db.session.add(MailSeen(
            uid='__baseline__', from_addr='', subject='(baseline)',
            received_at='', priority=False, seen=True,
            notified_at=datetime.now()))
        db.session.commit()
        print(f'[MAIL] baseline {len(rows)} messages')
        return

    known = {row[0] for row in MailSeen.query.with_entities(MailSeen.uid).all()}
    new = [r for r in rows if r['uid'] not in known]
    if not new:
        return

    kw = [k.strip() for k in (app.config.get('MAIL_ADMIN_KEYWORDS') or '').split(',') if k.strip()]
    priority_any = False
    new_rows = []
    for r in new:
        pr = mb.classify_priority(r.get('from_addr'), r.get('subject'), kw)
        priority_any = priority_any or pr
        row = MailSeen(
            uid=r['uid'], from_addr=r.get('from_addr'),
            subject=r.get('subject'), received_at=r.get('date'),
            priority=pr, seen=False, notified_at=datetime.now())
        db.session.add(row)
        new_rows.append((row, r))
    db.session.commit()

    # 새 메일 AI 피싱 판별 (가볍게 표시·숨김용, 자동 삭제 없음)
    ai_results = {}
    if app.config.get('MAIL_AI_FILTER_ENABLED', True):
        try:
            from services.mail_phishing import analyze_detail, result_reason
        except Exception as _e:  # noqa: BLE001
            print(f'[MAIL-AI] import 오류: {_e}')
            analyze_detail = None
        if analyze_detail:
            for row, _r in new_rows[:20]:
                try:
                    d = mb.fetch_by_uid(row.uid)
                    if not d:
                        continue
                    res = analyze_detail(d)
                    row.ai_verdict = res.get('verdict') or ''
                    row.ai_score = int(res.get('score') or 0)
                    row.ai_reason = result_reason(res)
                    row.ai_checked_at = datetime.now()
                    ai_results[row.uid] = res
                except Exception as e:  # noqa: BLE001
                    db.session.rollback()
                    print(f'[MAIL-AI] {row.uid}: {e}')
                    continue
                db.session.commit()

    self_addr = (app.config.get('POP3_USER') or app.config.get('SMTP_USERNAME') or '').lower()
    notify = []
    for r in new:
        frm = (r.get('from_addr') or '').lower()
        subj = r.get('subject') or ''
        if frm == self_addr:
            continue
        if subj.startswith('[함께사는양평]') or subj.startswith('[심리상담]') or subj.startswith('[관리자]'):
            continue
        notify.append(r)
    if not notify:
        return

    admins = User.query.filter(User.role.in_(['admin', 'leader'])).all()
    if not admins:
        return
    subs = PushSubscription.query.filter(
        PushSubscription.user_id.in_([a.id for a in admins])).all()
    if not subs:
        print(f'[MAIL] new {len(notify)} but no push subscriptions')
        return

    phish = [r for r in notify if (ai_results.get(r.get('uid')) or {}).get('verdict') == 'phishing']
    first = phish[0] if phish else notify[0]
    if phish:
        title = '🚨 피싱 의심 새 관리자 메일'
        body = f"[피싱 의심] {first.get('from')}: {first.get('subject')}"
    else:
        title = '[중요] 새 관리자 메일' if priority_any else '새 관리자 메일'
        body = f"{first.get('from')}: {first.get('subject')}"
    if len(notify) > 1:
        body += f" 외 {len(notify) - 1}통"
    url = '/admin/mailbox?uid=' + quote(first.get('uid') or '')
    ok = 0
    for sub in subs:
        if send_push(sub, title, body, url):
            ok += 1
    print(f'[MAIL] new {len(notify)} · push {ok}/{len(subs)}')


def run_admin_mail_scheduler(app):
    time.sleep(20)
    while True:
        try:
            with app.app_context():
                _check_admin_mail(app)
        except Exception as e:
            print(f'[MAIL] error: {e}')
        try:
            interval = int(app.config.get('MAIL_ALERT_INTERVAL', 180))
        except Exception:
            interval = 180
        time.sleep(max(60, interval))


def run_route_recalc_scheduler(app):
    time.sleep(60)
    while True:
        try:
            with app.app_context():
                for u in User.query.all():
                    try:
                        from services.route_recalc import recalc_user_routes
                        recalc_user_routes(u.id)
                    except Exception as e:
                        print(f'[ROUTE] user {u.id} recalc error: {e}')
        except Exception as e:
            print(f'[ROUTE] scheduler error: {e}')
        time.sleep(600)


def run_rag_rebuild_scheduler(app):
    """매일 새벽 1시 30분에 RAG 인덱스를 재구축하여 삭제된 내용이 검색에 노출되지 않게 함"""
    while True:
        try:
            now = datetime.now()
            target = now.replace(hour=1, minute=30, second=0, microsecond=0)
            if now >= target:
                from datetime import timedelta
                target += timedelta(days=1)
            wait_sec = (target - now).total_seconds()
            print(f"[RAG_REBUILD] 다음 인덱스 재구축까지 {wait_sec/3600:.1f}시간 대기")
            time.sleep(wait_sec)
            with app.app_context():
                from services.rag import rebuild_index
                rebuild_index(app)
                print("[RAG_REBUILD] 인덱스 재구축 완료 (삭제 내용 검색에서 제거)")
        except Exception as e:
            print(f"[RAG_REBUILD] 오류: {e}")
            time.sleep(3600)


def run_construction_extract_scheduler(app):
    """매일 새벽 5시에 최근 기사에서 공사현안을 AI로 추출하여 위치기반안내에 등록"""
    time.sleep(120)  # 기동 직후 1회 선실행 (배포 즉시 반영)
    while True:
        try:
            with app.app_context():
                from services.news_construction import process_recent_articles
                process_recent_articles(app, days=3)
        except Exception as e:
            print(f"[CONSTRUCTION_EXTRACT] 오류: {e}")
        try:
            now = datetime.now()
            target = now.replace(hour=5, minute=0, second=0, microsecond=0)
            if now >= target:
                from datetime import timedelta
                target += timedelta(days=1)
            wait_sec = (target - now).total_seconds()
            print(f"[CONSTRUCTION_EXTRACT] 다음 실행까지 {wait_sec/3600:.1f}시간 대기")
            time.sleep(wait_sec)
        except Exception as e:
            print(f"[CONSTRUCTION_EXTRACT] 대기 오류: {e}")
            time.sleep(3600)


def run_yard_collect_scheduler(app):
    """마당 소식 자동 수집 (네이버 블로그/카페 양평 단체 공지) - 기동 2분 후 1회, 이후 매일 08:00"""
    time.sleep(120)
    while True:
        try:
            with app.app_context():
                from services.yard_collector import collect_yard_notices
                n = collect_yard_notices()
                print(f"[YARD_COLLECT] 마당 소식 수집: {n}건")
        except Exception as e:
            print(f"[YARD_COLLECT] 오류: {e}")
        try:
            now = datetime.now()
            target = now.replace(hour=8, minute=0, second=0, microsecond=0)
            if now >= target:
                from datetime import timedelta
                target += timedelta(days=1)
            wait_sec = (target - now).total_seconds()
            print(f"[YARD_COLLECT] 다음 수집까지 {wait_sec/3600:.1f}시간 대기")
            time.sleep(wait_sec)
        except Exception:
            time.sleep(3600)


def run_monthly_payout(app):
    time.sleep(30)
    while True:
        try:
            with app.app_context():
                from models import User
                from services.point_service import add_points
                now = datetime.now(timezone.utc)
                granted = 0
                for u in User.query.all():
                    base = u.last_payout or u.created_at
                    if base:
                        if base.tzinfo is None:
                            base = base.replace(tzinfo=timezone.utc)
                        if (now - base).days >= 30:
                            # 이웃인증 안 된 회원: 월간 닢 지급 제외
                            loc_updated = getattr(u, 'location_updated_at', None)
                            if loc_updated:
                                if loc_updated.tzinfo is None:
                                    loc_updated = loc_updated.replace(tzinfo=timezone.utc)
                                days_since_verify = (now - loc_updated).days
                            else:
                                days_since_verify = 999
                            if not u.is_neighbor or days_since_verify > 30:
                                continue
                            add_points(u.id, 1000, 'monthly', '30일 주기 물맑은머니 지급 (이웃인증 30일 이내)')
                            if 'village' in (u.managed_pages or ''):
                                add_points(u.id, 10000, 'village_monthly', '마을지기 활동지원금')
                            u.last_payout = now
                            granted += 1
                if granted:
                    db.session.commit()
                    print(f'[PAYOUT] monthly points granted to {granted} user(s)')
        except Exception as e:
            print(f'[PAYOUT] error: {e}')
        time.sleep(86400)


def run_proposal_review_scheduler(app):
    """누구의 꿈 제안 리뷰 스케줄러
    - 4일 경과: 관리자/책임자가 미점수 시 매일 리마인더 편지
    - 7일 경과: AI 30점 이상이면 자동 게시"""
    time.sleep(60)
    while True:
        try:
            with app.app_context():
                from models import Post, User, Message, db
                from datetime import timedelta
                now = datetime.now(timezone.utc)
                today = now.date()

                unreviewed = Post.query.filter(
                    Post.is_forced_approved == False,
                    Post.ai_score >= 30,
                    Post.created_at.isnot(None),
                ).all()

                for p in unreviewed:
                    created = p.created_at
                    if created.tzinfo is None:
                        created = created.replace(tzinfo=timezone.utc)
                    days = (now - created).days

                    # 7일 경과 → 자동 게시
                    if days >= 7:
                        p.is_forced_approved = True
                        author = User.query.get(p.user_id) if p.user_id else None
                        if author:
                            msg = Message(
                                sender_id=None,
                                sender_name='함께사는양평',
                                sender_role='admin',
                                receiver_id=author.id,
                                subject='📢 제안이 자동으로 게시되었습니다',
                                content=f'「{p.title}」 제안이 7일간 관리자/책임자 리뷰 없이 자동으로 게시되었습니다.',
                                is_notice=True
                            )
                            db.session.add(msg)
                        # 관리자/책임자에게도 통보
                        admins_leaders = User.query.filter(User.role.in_(['leader', 'admin'])).all()
                        for a in admins_leaders:
                            if author and a.id == author.id:
                                continue
                            msg = Message(
                                sender_id=None,
                                sender_name='함께사는양평',
                                sender_role='admin',
                                receiver_id=a.id,
                                subject='📢 제안 자동 게시 알림',
                                content=f'「{p.title}」 제안이 7일 경과로 자동 게시되었습니다. AI: {p.ai_score}점. (id={p.id})',
                                is_notice=True
                            )
                            db.session.add(msg)
                        print(f'[PROPOSAL] auto-published: {p.title} (id={p.id})')
                        continue

                    # 4일~6일: 미점수 리마인더
                    if days >= 4:
                        scored_admins = set()
                        if p.admin_score and p.admin_score > 0:
                            scored_admins.add('admin')
                        if p.leader_score and p.leader_score > 0:
                            scored_admins.add('leader')

                        leaders = User.query.filter(User.role.in_(['leader', 'admin'])).all()
                        for leader in leaders:
                            if leader.id == p.user_id:
                                continue
                            role_key = leader.role
                            if role_key in scored_admins:
                                continue

                            already_sent = Message.query.filter(
                                Message.receiver_id == leader.id,
                                Message.sender_name == '함께사는양평',
                                Message.subject.contains('리뷰 요청'),
                                Message.content.contains(f'id={p.id}'),
                                Message.created_at >= today.isoformat(),
                            ).first()
                            if already_sent:
                                continue

                            msg = Message(
                                sender_id=None,
                                sender_name='함께사는양평',
                                sender_role='admin',
                                receiver_id=leader.id,
                                subject='📋 제안 리뷰 요청',
                                content=f'「{p.title}」 제안이 {days}일째 리뷰 대기 중입니다. AI 점수: {p.ai_score}점. 7일 내 미리뷰 시 자동 게시됩니다. 관리 페이지에서 점수를 부여해 주세요. (id={p.id})',
                                is_notice=True
                            )
                            db.session.add(msg)
                            print(f'[PROPOSAL] reminder sent to {leader.username}: {p.title}')

                db.session.commit()
        except Exception as e:
            print(f'[PROPOSAL] error: {e}')
        time.sleep(86400)


def run_attachment_archive_scheduler(app):
    """큰 파일/오래된 파일의 로컬 사본을 주기적으로 NAS-only로 전환"""
    time.sleep(120)
    while True:
        try:
            with app.app_context():
                from services.attachment_storage import archive_local_attachments
                stats = archive_local_attachments()
                print(f"[ATTACHMENT-ARCHIVE] {stats}")
        except Exception as e:
            print(f"[ATTACHMENT-ARCHIVE] error: {e}")
        time.sleep(600)


def run_gbis_sync_scheduler(app):
    """GBIS 노선·정류장 데이터를 서버에서 자동 생성/보충한다.

    - 최초 배포 시: 노선 데이터가 없으면 백그라운드로 적재
    - 이후 6시간마다: 부족분만 재시도 (일일 한도 초과 시 다음 주기에 이어서)
    - 별도 수동 실행(docker exec) 불필요
    """
    import time as _t

    def _status():
        try:
            with app.app_context():
                from models import GbisRoute, GbisRouteStop
                return GbisRoute.query.count(), GbisRouteStop.query.count()
        except Exception:
            return 0, 0

    def _need():
        routes, stops = _status()
        return routes < 200 or stops < 15000

    def _sync(full=False):
        import sys
        # 1) TAGO 노선정보 (10,000/일, GBIS 한도와 별도) — 우선 적재
        try:
            from scripts.import_tago_bus import main as tago_ingest
            _argv = sys.argv
            sys.argv = ['import_tago_bus'] + (['--force-list'] if full else [])
            try:
                tago_ingest()
            finally:
                sys.argv = _argv
        except Exception as e:
            print(f'[TAGO] 자동 적재 실패: {e}')
        # 2) GBIS (1,000/일) — TAGO에 없는 노선 보충
        try:
            from scripts.ingest_gbis_routes import main as ingest
            ingest()
        except Exception as e:
            print(f'[GBIS] 자동 적재 실패: {e}')

    _t.sleep(60)  # 기동 안정화 대기
    if _need():
        _sync()

    # 30분마다 부족분 재시도 + 24시간마다 전체 보충(누락 노선 채우기)
    last_full = _t.time()
    while True:
        _t.sleep(30 * 60)
        r, st = _status()
        need = (r < 200 or st < 15000)
        full_due = (_t.time() - last_full) >= 24 * 3600
        if need or full_due:
            print(f'[GBIS] 자동 보충 {"(정기)" if full_due else "(부족)"} — 노선 {r} · 정류장 {st}')
            _sync(full=full_due)
            if full_due:
                last_full = _t.time()


def purge_app_data(app):
    """모바일 앱 보관 정책 1회 실행: trip_summary 6개월 파기 + 로그인 실패 기록 1일 정리."""
    with app.app_context():
        from models import AppLoginAttempt, AppTripSummary
        days = int(app.config.get('APP_TRIP_RETENTION_DAYS') or 180)
        cutoff = datetime.now() - timedelta(days=days)
        removed = AppTripSummary.query.filter(AppTripSummary.created_at < cutoff).delete(
            synchronize_session=False,
        )
        stale = AppLoginAttempt.query.filter(
            AppLoginAttempt.created_at < datetime.now() - timedelta(days=1),
        ).delete(synchronize_session=False)
        db.session.commit()
        return {'trips_purged': removed, 'login_attempts_purged': stale}


def run_app_data_retention_scheduler(app):
    """모바일 앱 데이터 보관 정책: trip_summary 6개월 후 파기, 로그인 실패 기록 1일 정리."""
    time.sleep(240)
    while True:
        try:
            stats = purge_app_data(app)
            print(f"[APP-RETENTION] trips_purged={stats['trips_purged']} "
                  f"login_attempts_purged={stats['login_attempts_purged']}")
        except Exception as e:
            print(f"[APP-RETENTION] error: {e}")
        time.sleep(86400)


def run_startup_tasks(app):
    for attempt in range(10):
        try:
            with app.app_context():
                db.create_all()
            break
        except Exception as e:
            print(f"[STARTUP] DB 연결 실패 (시도 {attempt+1}/10): {e}")
            time.sleep(10)
    else:
        print("[STARTUP] DB 연결 10회 실패 - startup tasks 건너뜀")

    # Friend 요청 불일치 보정
    try:
        with app.app_context():
            orphan_msgs = Message.query.filter(
                Message.subject.in_(['👋 벗 맺기 신청', '👋 벗 신청'])
            ).all()
            for m in orphan_msgs:
                existing = Friend.query.filter(
                    ((Friend.requester_id == m.sender_id) & (Friend.receiver_id == m.receiver_id)) |
                    ((Friend.requester_id == m.receiver_id) & (Friend.receiver_id == m.sender_id))
                ).first()
                if not existing:
                    f = Friend(requester_id=m.sender_id, receiver_id=m.receiver_id, status='pending')
                    db.session.add(f)
            if orphan_msgs:
                db.session.commit()
                print(f'[OK] {len(orphan_msgs)} orphaned friend request(s) fixed')
    except Exception as e:
        print(f'[SKIP] orphan friend fix: {e}')

    # PointHistory balance_after 일괄 보정
    try:
        with app.app_context():
            from sqlalchemy import inspect as sa_inspect
            inspector = sa_inspect(db.engine)
            if 'point_history' in [t for t in inspector.get_table_names()]:
                all_users = User.query.all()
                for u in all_users:
                    records = PointHistory.query.filter_by(user_id=u.id).order_by(PointHistory.created_at.asc()).all()
                    running = 0
                    for r in records:
                        running += r.amount
                        r.balance_after = running
                db.session.commit()
                print('[OK] point_history balance_after recalculated for all users')
    except Exception as e:
        print(f'[SKIP] point_history recalculation: {e}')

    # 낙제 게시물 만료 삭제
    try:
        with app.app_context():
            expired = Post.query.filter(Post.total_score <= -50, Post.deadline != None, Post.deadline < datetime.now()).all()
            for p in expired:
                db.session.delete(p)
            if expired:
                db.session.commit()
                print(f'[OK] {len(expired)} expired post(s) deleted')
    except Exception as e:
        print(f'[SKIP] expired post cleanup: {e}')

    # 상담 보류글 1일 자동 삭제
    try:
        with app.app_context():
            from sqlalchemy import or_
            cutoff = datetime.now() - timedelta(days=1)
            flagged_legal = LegalPost.query.filter(
                LegalPost.status == 'flagged',
                LegalPost.created_at < cutoff,
                or_(LegalPost.flagged_decision_at == None, LegalPost.flagged_decision_at < cutoff)
            ).all()
            for p in flagged_legal:
                db.session.delete(p)
            flagged_psycho = PsychoPost.query.filter(
                PsychoPost.status == 'flagged',
                PsychoPost.created_at < cutoff
            ).all()
            for p in flagged_psycho:
                db.session.delete(p)
            if flagged_legal or flagged_psycho:
                db.session.commit()
                print(f'[OK] {len(flagged_legal)+len(flagged_psycho)} flagged consultation post(s) auto-deleted')
    except Exception as e:
        print(f'[SKIP] flagged post cleanup: {e}')


def run_labor_news_scheduler(app):
    """매일 오전 6시에 10개 노동 뉴스 소스 자동 수집 (오전 10시까지 결과 준비)"""
    def _wait_until_4am():
        now = datetime.now()
        target = now.replace(hour=4, minute=0, second=0, microsecond=0)
        if now >= target:
            from datetime import timedelta
            target += timedelta(days=1)
        wait_sec = (target - now).total_seconds()
        print(f"[LABOR_NEWS_SCHEDULER] 다음 수집까지 {wait_sec/3600:.1f}시간 대기")
        time.sleep(wait_sec)

    _wait_until_4am()
    while True:
        try:
            with app.app_context():
                from services.labor_news_collector import collect_labor_news
                count, mode = collect_labor_news()
                print(f"[LABOR_NEWS_SCHEDULER] 수집 완료: {count}건 (경로: {mode})")
        except Exception as e:
            print(f"[LABOR_NEWS_SCHEDULER] 오류: {e}")
        time.sleep(86400)


def _wait_until_times(times, tag):
    """지정한 시각(0-23) 중 다음 시각까지 대기 (한국 시간)"""
    from datetime import timedelta
    now = datetime.now()
    for h in sorted(times):
        target = now.replace(hour=h, minute=0, second=0, microsecond=0)
        if target > now:
            wait = (target - now).total_seconds()
            print(f"[{tag}] 다음 수집까지 {wait/3600:.1f}시간 대기 ({h:02d}:00)")
            time.sleep(wait)
            return
    target = (now + timedelta(days=1)).replace(hour=min(times), minute=0, second=0, microsecond=0)
    wait = (target - now).total_seconds()
    print(f"[{tag}] 다음 수집까지 {wait/3600:.1f}시간 대기 ({min(times):02d}:00)")
    time.sleep(wait)


def _wait_until_next_slot(anchor_hour, step_hours, tag):
    """anchor_hour 기준 step_hours 간격 슬롯까지 대기 (예: 2시 기준 6시간 간격)"""
    from datetime import timedelta
    now = datetime.now()
    target = now.replace(hour=anchor_hour, minute=0, second=0, microsecond=0)
    while target <= now:
        target += timedelta(hours=step_hours)
    wait_sec = (target - now).total_seconds()
    print(f"[{tag}] 다음 수집까지 {wait_sec/3600:.1f}시간 대기 ({target.strftime('%H:%M')})")
    time.sleep(wait_sec)


def run_kr_yp_news_scheduler(app):
    """매일 06시 대한민국·양평 뉴스 수집"""
    while True:
        _wait_until_times([6], 'KR_YP_NEWS_SCHEDULER')
        try:
            with app.app_context():
                from services.labor_news_collector import collect_kr_yp_news
                count, mode = collect_kr_yp_news()
                print(f"[KR_YP_NEWS_SCHEDULER] 자동 수집 완료: {count}건 (경로: {mode})")
        except Exception as e:
            print(f"[KR_YP_NEWS_SCHEDULER] 수집 오류: {e}")


def run_world_news_scheduler(app):
    """매일 06시 세계 뉴스 수집"""
    while True:
        _wait_until_times([6], 'WORLD_NEWS_SCHEDULER')
        try:
            with app.app_context():
                from services.labor_news_collector import collect_world_news
                count = collect_world_news()
                print(f"[WORLD_NEWS_SCHEDULER] 자동 수집 완료: {count}건")
        except Exception as e:
            print(f"[WORLD_NEWS_SCHEDULER] 수집 오류: {e}")


def run_world_night_scheduler(app):
    """새벽 2시(한국): 해외 아침 지역(미국·호주·북유럽·러시아·중동) 기사 집중 수집"""
    while True:
        _wait_until_times([2], 'WORLD_NIGHT_SCHEDULER')
        try:
            with app.app_context():
                from services.labor_news_collector import collect_world_news
                count = collect_world_news(categories=['미국', '호주', '북유럽', '러시아', '중동'])
                print(f"[WORLD_NIGHT_SCHEDULER] 자동 수집 완료: {count}건")
        except Exception as e:
            print(f"[WORLD_NIGHT_SCHEDULER] 수집 오류: {e}")


def run_news_score_scheduler(app):
    """매일 08시: 수집된 기사 AI 채점 (세계 + 국내)"""
    while True:
        _wait_until_times([8], 'NEWS_SCORE_SCHEDULER')
        try:
            with app.app_context():
                from services.news_service import ai_triage_world_news, ai_triage_pending_news
                w = ai_triage_world_news()
                k = ai_triage_pending_news()
                print(f"[NEWS_SCORE_SCHEDULER] 채점 완료: 세계 {w}건 / 국내 {k}건")
        except Exception as e:
            print(f"[NEWS_SCORE_SCHEDULER] 오류: {e}")


def run_news_cleanup_scheduler(app):
    """매일 03시: 채택되지 않은 30일 경과 뉴스 삭제"""
    _wait_until_next_slot(3, 24, 'NEWS_CLEANUP')
    while True:
        try:
            with app.app_context():
                from services.news_service import cleanup_unselected_news, cleanup_no_like_news
                cleanup_unselected_news(30)
                cleanup_no_like_news(60)
        except Exception as e:
            print(f"[NEWS_CLEANUP] 오류: {e}")
        time.sleep(86400)


def main():
    print("[SCHEDULER] Starting background scheduler...")
    app = create_scheduler_app()

    try:
        with app.app_context():
            run_startup_tasks(app)
    except Exception as e:
        print(f"[SCHEDULER] startup tasks failed: {e}")

    threading.Thread(target=run_cache_scheduler, args=(app,), daemon=True).start()
    threading.Thread(target=run_notification_scheduler, args=(app,), daemon=True).start()
    threading.Thread(target=run_admin_mail_scheduler, args=(app,), daemon=True).start()
    threading.Thread(target=run_route_recalc_scheduler, args=(app,), daemon=True).start()
    # RAG 재구축은 yp_rag 서버 시작 시 자체 수행하므로 중복 제거 (타임아웃 오류 해결)
    threading.Thread(target=run_rag_rebuild_scheduler, args=(app,), daemon=True).start()
    threading.Thread(target=run_monthly_payout, args=(app,), daemon=True).start()
    threading.Thread(target=run_construction_extract_scheduler, args=(app,), daemon=True).start()
    threading.Thread(target=run_yard_collect_scheduler, args=(app,), daemon=True).start()
    threading.Thread(target=run_proposal_review_scheduler, args=(app,), daemon=True).start()
    threading.Thread(target=run_labor_news_scheduler, args=(app,), daemon=True).start()
    threading.Thread(target=run_kr_yp_news_scheduler, args=(app,), daemon=True).start()
    threading.Thread(target=run_world_news_scheduler, args=(app,), daemon=True).start()
    threading.Thread(target=run_world_night_scheduler, args=(app,), daemon=True).start()
    threading.Thread(target=run_news_score_scheduler, args=(app,), daemon=True).start()
    threading.Thread(target=run_news_cleanup_scheduler, args=(app,), daemon=True).start()
    threading.Thread(target=run_attachment_archive_scheduler, args=(app,), daemon=True).start()
    threading.Thread(target=run_app_data_retention_scheduler, args=(app,), daemon=True).start()
    threading.Thread(target=run_gbis_sync_scheduler, args=(app,), daemon=True).start()

    print("[SCHEDULER] All schedulers started. Keeping alive...")
    while True:
        time.sleep(60)


if __name__ == '__main__':
    main()
