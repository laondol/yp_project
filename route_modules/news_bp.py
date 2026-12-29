import os
import requests
from flask import Blueprint, render_template, request, redirect, url_for, jsonify, session, current_app, send_file
from datetime import datetime, timezone
from sqlalchemy import or_, func, case
from models import db, NewsArticle, NewsComment, NewsRecommendation, NewsVote, Post, User, Message, LaborNewsArticle, LaborNewsVote, NewsSource
from services.ai_service import call_ai_judge
from services.point_service import add_points
from route_modules.common import author_email_for as _author_email, is_legal_manager

news_bp = Blueprint('news', __name__)

def _serve_spa():
    import os
    from flask import current_app, send_file
    path = os.path.join(current_app.root_path, 'frontend', 'dist', 'index.html')
    if os.path.exists(path):
        return send_file(path)
    from flask import render_template
    return render_template('intro.html')

@news_bp.route('/api/daily-info')
def api_daily_info():
    from models import TongBotMemo, TongBotSchedule
    from sqlalchemy import and_, func
    user_id = session.get('user_id')

    town = request.args.get('town', '양평읍')
    from services.weather import get_weather, get_daily_weather_tip
    w = get_weather(town)
    weather = None
    if w:
        w["tip"] = get_daily_weather_tip(w)
        weather = w

    memos = []
    if user_id:
        today = datetime.now().date()
        items = TongBotMemo.query.filter_by(user_id=user_id, done=False).order_by(TongBotMemo.created_at.desc()).limit(5).all()
        for m in items:
            memos.append({"id": m.id, "content": (m.content or "")[:100], "created_at": m.created_at.isoformat() if m.created_at else ""})

    schedules = []
    if user_id:
        now = datetime.now()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        today_end = today_start.replace(hour=23, minute=59, second=59)
        items = TongBotSchedule.query.filter(
            and_(TongBotSchedule.user_id == user_id,
                 TongBotSchedule.event_date >= today_start,
                 TongBotSchedule.event_date <= today_end)
        ).order_by(TongBotSchedule.event_date.asc()).limit(10).all()
        for s in items:
            t = ""
            if s.event_date:
                t = s.event_date.strftime("%H:%M")
            schedules.append({"id": s.id, "title": s.title, "time": t, "location": s.location or ""})

    return jsonify({"weather": weather, "memos": memos, "schedules": schedules})

@news_bp.route('/api/weather')
def api_weather():
    town = request.args.get('town', '양평읍')
    from services.weather import get_weather, get_daily_weather_tip
    w = get_weather(town)
    if not w:
        return jsonify({"error": "날씨 정보를 불러올 수 없습니다."}), 404
    w["tip"] = get_daily_weather_tip(w)
    return jsonify(w)

@news_bp.route('/api/weather/all')
def api_weather_all():
    from services.weather import get_all_village_weather, get_daily_weather_tip
    all_w = get_all_village_weather()
    for town, w in all_w.items():
        w["tip"] = get_daily_weather_tip(w)
    return jsonify(all_w)

@news_bp.route('/admin/news')
def admin_news():
    if session.get('role') not in ['admin', 'leader']:
        return "권한 없음", 403
    return _serve_spa()

@news_bp.route('/admin/news/ai-suggest', methods=['POST'])
def admin_news_ai_suggest():
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    tab = request.form.get('tab', 'world')
    try:
        if tab == 'kr_yp':
            trending_context = '물가, 지원금, 농산물, 의료, 교육, 교통, 복지, 고용'
        else:
            trending_context = '기후변화, AI, 글로벌경제, 건강, 농업, 기술, 인권'
        from services.news_service import ai_search_news
        suggestions = ai_search_news(news_type=tab, trending_context=trending_context)
        if not suggestions:
            return jsonify({"status": "error", "msg": "AI 주제 제안 실패. Motif API 키를 확인하세요."})
        from services.naver_news import search_news
        count = 0
        for item in suggestions:
            title = item.get('title', '')
            if not title:
                continue
            search_lang = 'en' if tab == 'world' else 'ko'
            news_results, news_source = search_news(title, display=1, language=search_lang)
            if news_results:
                real = news_results[0]
                if tab == 'kr_yp':
                    from services.naver_news import _is_korean_source
                    if not _is_korean_source(real.get('url', '')):
                        continue
                _pub = real.get('pubDate', '')
                published_at = None
                if _pub:
                    try:
                        from email.utils import parsedate_to_datetime
                        _dt = parsedate_to_datetime(_pub)
                        if _dt.tzinfo:
                            _dt = _dt.replace(tzinfo=None)
                        published_at = _dt
                    except Exception:
                        published_at = None
                category = item.get('category', '세계뉴스')
                if tab == 'kr_yp' and category not in ['대한민국뉴스', '양평소식', '정책정보', '지역소식']:
                    category = '대한민국뉴스'
                elif tab == 'world' and category not in ['세계뉴스', '환경뉴스', '건강정보', '복지정보', '농업정보', '관광소식']:
                    category = '세계뉴스'
                ai_reason = item.get('reason', '')
                raw_title = real.get('title', title)
                raw_desc = real.get('description', '')
                if tab == 'world' and raw_title:
                    eng_chars = sum(1 for c in raw_title if c.isascii() and c.isalpha())
                    total_chars = max(sum(1 for c in raw_title if c.isalpha()), 1)
                    if eng_chars / total_chars > 0.3:
                        tr = None
                        for attempt in range(2):
                            try:
                                from services.news_service import ai_translate_and_format
                                tr = ai_translate_and_format(raw_title, raw_desc)
                                if tr and isinstance(tr, dict) and tr.get('title'):
                                    break
                                tr = None
                            except Exception as e:
                                print(f"[NEWS_AI_SUGGEST] 번역 시도 {attempt+1} 실패: {e}")
                                tr = None
                        if tr and isinstance(tr, dict):
                            raw_title = tr.get('title', raw_title) or raw_title
                            raw_desc = tr.get('summary', raw_desc) or raw_desc
                        else:
                            raw_title = f"[미번역] {raw_title}"
                            print(f"[NEWS_AI_SUGGEST] 번역 실패 - 원본 저장: {raw_title[:60]}")
                article = NewsArticle(
                    title=raw_title,
                    summary=(raw_desc or '')[:200],
                    content=f"<p>{(raw_desc or '')[:1000]}</p>",
                    category=category,
                    source_url=real.get('url', ''),
                    is_ai_generated=True,
                    is_selected=False,
                    ai_reason=ai_reason,
                    created_by=session.get('user_id'),
                    source_name=news_source,
                    published_at=published_at
                )
                try:
                    from services.news_service import clean_cjk_text
                    cleaned_title, cleaned_summary, cleaned_content = clean_cjk_text(article.title, article.summary, article.content)
                    article.title = cleaned_title or article.title
                    article.summary = cleaned_summary or article.summary
                    article.content = cleaned_content or article.content
                except:
                    pass
                if tab == 'world':
                    article.world_ai_approved = True
                elif tab == 'kr_yp':
                    article.kr_yp_ai_approved = True
                db.session.add(article)
                count += 1
        db.session.commit()
        tab_label = "대한민국뉴스" if tab == "kr_yp" else "세계뉴스" if tab == "world" else "뉴스"
        return jsonify({"status": "success", "count": count, "msg": f"✅ {tab_label} {count}개를 가져왔습니다{' (영문→한글 번역 완료)' if tab == 'world' else ''}."})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"status": "error", "msg": f"서버 오류: {str(e)}"}), 500

@news_bp.route('/admin/news/toggle/<int:news_id>', methods=['GET', 'POST'])
def admin_news_toggle(news_id):
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    article = NewsArticle.query.get_or_404(news_id)
    article.is_selected = not article.is_selected
    article.updated_at = datetime.now()
    db.session.commit()
    return jsonify({"status": "success", "is_selected": article.is_selected})

@news_bp.route('/admin/news/approve/<int:news_id>/<string:tab>/<string:approver>', methods=['GET', 'POST'])
def admin_news_approve(news_id, tab, approver):
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    article = NewsArticle.query.get_or_404(news_id)
    if tab == 'all':
        WORLD_SET = {'미국','중국','러시아','영국','프랑스','동남아시아','중앙아시아','일본','북유럽','서유럽','남아프리카','북아프리카','동유럽','남유럽','호주','UN','유네스코','중동','캐나다','중남미','세계뉴스','환경뉴스','건강정보','복지정보','농업정보','관광소식'}
        tab = 'world' if article.category in WORLD_SET else 'kr_yp'
    if tab == 'world':
        if approver == 'ai':
            article.world_ai_approved = not article.world_ai_approved
        elif approver == 'admin':
            article.world_admin_approved = not article.world_admin_approved
    elif tab == 'kr_yp':
        if approver == 'ai':
            article.kr_yp_ai_approved = not article.kr_yp_ai_approved
        elif approver == 'admin':
            article.kr_yp_admin_approved = not article.kr_yp_admin_approved
    article.updated_at = datetime.now()
    db.session.commit()
    resp = jsonify({"status": "success",
                    "world_admin_approved": bool(article.world_admin_approved),
                    "kr_yp_admin_approved": bool(article.kr_yp_admin_approved),
                    "is_selected": bool(article.is_selected)})
    resp.headers['Cache-Control'] = 'no-store'
    return resp

_TRANSLATE_STATE = {'running': False, 'done': 0, 'failed': 0, 'total': 0}


def _translate_worker(app):
    import re as _re
    import time as _time
    from services.news_service import ai_translate_and_format, _motif_text

    def _need(t):
        t = t or ''
        if '[미번역]' in t:
            return True
        letters = [c for c in t if c.isalpha()]
        if not letters:
            return False
        h = sum(1 for c in letters if '\uac00' <= c <= '\ud7a3')
        return h / len(letters) < 0.3

    def _translate(body, content):
        tr = ai_translate_and_format(body, content or '')
        if isinstance(tr, dict) and tr.get('title'):
            return tr
        prompt = (
            '다음 기사를 한국어 격식체로 번역해 JSON으로만 답하세요.\n'
            '출력: {"title": "번역된 제목", "summary": "한국어 요약"}\n'
            f'제목: {body}\n내용: {(content or "")[:1500]}'
        )
        r = _motif_text('당신은 전문 번역가입니다. 한국어로만 답합니다.',
                        prompt, format_json=True, provider='groq')
        return r if isinstance(r, dict) and r.get('title') else None

    with app.app_context():
        from models import db, NewsArticle
        try:
            attempted = set()
            while True:
                rows = [a for a in NewsArticle.query.order_by(NewsArticle.id.asc()).all()
                        if a.id not in attempted and (_need(a.title) or _need(a.summary))]
                if not rows:
                    break
                a = rows[0]
                attempted.add(a.id)
                m = _re.match(r'^(\[[^\]]+\]\s*)', a.title or '')
                prefix = m.group(1) if m else ''
                body = (a.title or '')[len(prefix):]
                tr = _translate(body, a.summary or '')
                if tr:
                    a.title = prefix + str(tr['title']).replace('[미번역]', '').strip()
                    if tr.get('summary'):
                        a.summary = str(tr['summary'])[:500]
                    _TRANSLATE_STATE['done'] += 1
                else:
                    # 실패 시 무한반복 방지: 제목에 표시만 남기고 다음으로
                    if '[미번역]' not in (a.title or ''):
                        a.title = '[미번역] ' + (a.title or '')
                    _TRANSLATE_STATE['failed'] += 1
                db.session.commit()
                _time.sleep(1)
        except Exception as e:
            print(f'[TRANSLATE_WORKER] 오류: {e}')
        finally:
            db.session.remove()
            _TRANSLATE_STATE['running'] = False


def _source_dict(r):
    return {
        'id': r.id, 'kind': r.kind, 'name': r.name, 'domain': r.domain or '',
        'q': r.q or '', 'lang': r.lang or 'en', 'max_items': r.max_items or 5,
        'category': r.category or '', 'enabled': bool(r.enabled),
        'region_filter': bool(r.region_filter), 'verify_date': bool(r.verify_date),
    }


@news_bp.route('/admin/news/sources', methods=['GET', 'POST'])
def admin_news_sources():
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    if request.method == 'GET':
        if NewsSource.query.count() == 0:
            try:
                from services.labor_news_collector import _seed_news_sources
                _seed_news_sources()
            except Exception as e:
                print(f'[NEWS_SOURCE] 시드 실패: {e}')
        rows = NewsSource.query.order_by(NewsSource.kind.asc(), NewsSource.id.asc()).all()
        return jsonify({"status": "success", "items": [_source_dict(r) for r in rows]})

    data = request.get_json(silent=True) or {}
    name = (str(data.get('name') or '')).strip()[:100]
    domain = (str(data.get('domain') or '')).strip()[:200]
    q = (str(data.get('q') or '')).strip()[:200]
    kind = (str(data.get('kind') or 'world')).strip()
    if not name:
        return jsonify({"status": "error", "msg": "이름을 입력하세요."}), 400
    if kind not in ('world', 'local', 'official', 'kr_yp'):
        return jsonify({"status": "error", "msg": "kind 오류"}), 400
    if not domain and not q:
        return jsonify({"status": "error", "msg": "도메인 또는 검색어가 필요합니다."}), 400
    row = NewsSource(
        kind=kind, name=name, domain=domain, q=q,
        lang=(str(data.get('lang') or 'en'))[:10],
        max_items=max(1, min(int(data.get('max_items') or 5), 10)),
        category=(str(data.get('category') or ''))[:50],
        region_filter=bool(data.get('region_filter', kind in ('local', 'kr_yp'))),
        verify_date=bool(data.get('verify_date', kind == 'official')),
        enabled=True,
    )
    db.session.add(row); db.session.commit()
    return jsonify({"status": "success", "id": row.id, "msg": "소스가 추가되었습니다."})


@news_bp.route('/admin/news/sources/<int:sid>', methods=['DELETE', 'POST'])
def admin_news_source_modify(sid):
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    row = NewsSource.query.get(sid)
    if not row:
        return jsonify({"status": "error", "msg": "없는 소스"}), 404
    if request.method == 'DELETE':
        db.session.delete(row); db.session.commit()
        return jsonify({"status": "success", "msg": "삭제되었습니다."})
    data = request.get_json(silent=True) or {}
    row.enabled = bool(data.get('enabled', not row.enabled))
    db.session.commit()
    return jsonify({"status": "success", "enabled": row.enabled})


@news_bp.route('/admin/news/<int:news_id>/published', methods=['POST'])
def admin_news_set_published(news_id):
    """관리자: 발행일 직접 수정"""
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    a = NewsArticle.query.get_or_404(news_id)
    data = request.get_json(silent=True) or {}
    raw = (str(data.get('published_at') or '')).strip()
    if raw:
        try:
            a.published_at = datetime.fromisoformat(raw)
        except Exception:
            return jsonify({"status": "error", "msg": "날짜 형식 오류"}), 400
        # 점수가 없으면 재채점 대상으로
        if not a.ai_score:
            a.ai_score = 0
        # 60점 이상이면 게재
        if (a.ai_score or 0) >= 60:
            a.is_selected = True
            WORLD = ('미국','중국','러시아','영국','프랑스','동남아시아','중앙아시아','일본','북유럽','서유럽','남아프리카','북아프리카','동유럽','남유럽','호주','UN','유네스코','중동','캐나다','중남미','세계뉴스','환경뉴스','건강정보','복지정보','농업정보','관광소식')
            if a.category in WORLD:
                a.world_admin_approved = True
            else:
                a.kr_yp_admin_approved = True
    else:
        a.published_at = None
    a.updated_at = datetime.now()
    db.session.commit()
    return jsonify({"status": "success", "published_at": a.published_at.isoformat() if a.published_at else ''})


@news_bp.route('/admin/news/translate-untranslated', methods=['POST'])
def admin_news_translate_untranslated():
    """미번역 기사 번역을 백그라운드로 시작 (즉시 응답)"""
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"status": "error", "msg": "권한 없음"}), 403

    def _need(t):
        t = t or ''
        if '[미번역]' in t:
            return True
        letters = [c for c in t if c.isalpha()]
        if not letters:
            return False
        h = sum(1 for c in letters if '\uac00' <= c <= '\ud7a3')
        return h / len(letters) < 0.3

    if _TRANSLATE_STATE['running']:
        return jsonify({"status": "success", "running": True, "msg": "이미 번역이 진행 중입니다."})

    import threading
    from flask import current_app
    target = sum(1 for a in NewsArticle.query.all() if _need(a.title) or _need(a.summary))
    _TRANSLATE_STATE.update({'running': True, 'done': 0, 'failed': 0, 'total': target})
    threading.Thread(target=_translate_worker, args=(current_app._get_current_object(),), daemon=True).start()
    return jsonify({"status": "success", "running": True, "total": target,
                    "msg": f"백그라운드 번역 시작 (대상 {target}건)"})


@news_bp.route('/admin/news/translate-status')
def admin_news_translate_status():
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"status": "error", "msg": "권한 없음"}), 403

    def _need(t):
        t = t or ''
        if '[미번역]' in t:
            return True
        letters = [c for c in t if c.isalpha()]
        if not letters:
            return False
        h = sum(1 for c in letters if '\uac00' <= c <= '\ud7a3')
        return h / len(letters) < 0.3

    remain = sum(1 for a in NewsArticle.query.all() if _need(a.title) or _need(a.summary))
    return jsonify({"status": "success", "running": _TRANSLATE_STATE['running'],
                    "done": _TRANSLATE_STATE['done'], "failed": _TRANSLATE_STATE['failed'],
                    "remaining": remain})


@news_bp.route('/admin/news/approve-all', methods=['POST'])
def admin_news_approve_all():
    """현재 탭/분류/출처 필터에 해당하는 기사를 관리자 채택 처리"""
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    data = request.get_json(silent=True) or {}
    tab = data.get('tab', 'all')
    cat = (data.get('category') or '').strip()
    src = (data.get('source') or '').strip()
    value = bool(data.get('value', True))
    approver = data.get('approver', 'admin')
    WORLD = ['미국','중국','러시아','영국','프랑스','동남아시아','중앙아시아','일본','북유럽','서유럽','남아프리카','북아프리카','동유럽','남유럽','호주','UN','유네스코','중동','캐나다','중남미','세계뉴스','환경뉴스','건강정보','복지정보','농업정보','관광소식']
    KR = ['양평','경기','정치','경제','사회','교육','환경','노동','복지','의료','문화','대한민국뉴스','양평소식','정책정보','지역소식']
    ids = data.get('ids')
    use_ids = isinstance(ids, list) and bool(ids)
    q = NewsArticle.query.filter(NewsArticle.labor_only != True)
    if use_ids:
        # 페이지 단위 체크: id가 기준 (탭/분류/출처 필터로 제외되지 않도록)
        q = q.filter(NewsArticle.id.in_(ids))
    else:
        if tab == 'world':
            q = q.filter(NewsArticle.category.in_(WORLD))
        elif tab == 'kr_yp':
            q = q.filter(or_(
                NewsArticle.category.in_(KR),
                NewsArticle.category.like('양평 %'),
                NewsArticle.category.like('그외 %'),
                NewsArticle.category.like('전체 %'),
            ))
        if cat:
            q = q.filter(NewsArticle.category == cat)
        if src:
            q = q.filter(NewsArticle.source_name == src)
    n = 0
    for a in q.all():
        is_world = a.category in WORLD
        if approver == 'ai':
            if is_world:
                a.world_ai_approved = value
            else:
                a.kr_yp_ai_approved = value
        else:
            if tab == 'world' or (tab == 'all' and is_world):
                a.world_admin_approved = value
            elif tab == 'kr_yp' or (tab == 'all' and not is_world):
                a.kr_yp_admin_approved = value
        a.updated_at = datetime.now()
        n += 1
    db.session.commit()
    resp = jsonify({"status": "success", "count": n})
    resp.headers['Cache-Control'] = 'no-store'
    return resp

@news_bp.route('/admin/news/delete/<int:news_id>', methods=['POST'])
def admin_news_delete(news_id):
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    article = NewsArticle.query.get_or_404(news_id)
    if article.image_path:
        img_path = os.path.join(current_app.root_path, article.image_path.lstrip('/'))
        try:
            if os.path.exists(img_path):
                from services.nas_storage import archive_and_remove
                archive_and_remove(img_path, category='news')
        except: pass
    # 삭제한 기사 URL 블랙리스트 기록 — 자동 수집이 다시 넣지 않도록 영구 차단
    if article.source_url:
        try:
            from models import NewsDeletedUrl
            if not NewsDeletedUrl.query.filter_by(url=article.source_url).first():
                db.session.add(NewsDeletedUrl(url=article.source_url))
        except Exception:
            pass
    db.session.delete(article)
    db.session.commit()
    return jsonify({"status": "success"})

@news_bp.route('/admin/news/create', methods=['GET', 'POST'])
def admin_news_create():
    if session.get('role') not in ['admin', 'leader']:
        return "권한 없음", 403
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        if not title:
            return "<script>alert('제목을 입력하세요.'); history.back();</script>"
        from services.security import validate_upload, secure_save
        img_path = None
        if 'image' in request.files:
            file = request.files['image']
            ok, msg = validate_upload(file)
            if ok:
                try:
                    img_dir = os.path.join(current_app.root_path, 'static', 'uploads', 'news')
                    if not os.path.exists(img_dir): os.makedirs(img_dir)
                    img_path = secure_save(file, img_dir)
                    # FTP 백업 (이중저장)
                    try:
                        from services.security import ftp_backup
                        _abs = os.path.join(current_app.root_path, img_path.lstrip('/'))
                        ftp_backup(_abs, 'news')
                    except Exception:
                        pass
                except Exception:
                    pass
        article = NewsArticle(
            title=title,
            summary=request.form.get('summary', ''),
            content=request.form.get('content', ''),
            source_url=request.form.get('source_url', ''),
            source_name=request.form.get('source_name', ''),
            image_path=img_path,
            category=request.form.get('category', '세계뉴스'),
            ai_reason=request.form.get('ai_reason', ''),
            is_selected='is_selected' in request.form,
            created_by=session.get('user_id')
        )
        try:
            ai_res = call_ai_judge(title, request.form.get('content', '')[:500])
            article.ai_score = ai_res.get('score', 0)
        except:
            article.ai_score = 0
        # 한자/일본어 정리
        try:
            from services.news_service import clean_cjk_text
            cleaned_title, cleaned_summary, cleaned_content = clean_cjk_text(article.title, article.summary, article.content)
            article.title = cleaned_title or article.title
            article.summary = cleaned_summary or article.summary
            article.content = cleaned_content or article.content
        except:
            pass
        db.session.add(article)
        db.session.commit()
        return redirect(url_for('.admin_news'))
    return _serve_spa()

@news_bp.route('/api/admin/news/<int:news_id>')
def api_admin_news_detail(news_id):
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"error": "권한 없음"}), 403
    article = NewsArticle.query.get_or_404(news_id)
    return jsonify({
        'id': article.id,
        'title': article.title or '',
        'summary': article.summary or '',
        'content': article.content or '',
        'source_url': article.source_url or '',
        'source_name': article.source_name or '',
        'category': article.category or '세계뉴스',
        'ai_reason': article.ai_reason or '',
        'published_at': article.published_at.isoformat() if article.published_at else '',
        'is_selected': article.is_selected or False,
        'image_path': article.image_path or '',
    })

@news_bp.route('/admin/news/edit/<int:news_id>', methods=['GET', 'POST'])
def admin_news_edit(news_id):
    if session.get('role') not in ['admin', 'leader']:
        return "권한 없음", 403
    article = NewsArticle.query.get_or_404(news_id)
    translated = ''
    if request.args.get('translate') == '1' and article.source_url:
        try:
            import requests as req
            r = req.get(article.source_url, headers={'User-Agent':'Mozilla/5.0'}, timeout=10)
            text = r.text[:3000]
            key = current_app.config.get('GROQ_API_KEY','')
            if key:
                prompt = f"다음 내용을 한국어 격식체(~습니다/~합니다)로 번역하세요. 반말·구어체·방언은 사용하지 마세요. 원문 그대로 상세히 번역하세요.\n\n{text}"
                rr = req.post(current_app.config.get('GROQ_BASE_URL', 'https://api.groq.com/openai/v1') + "/chat/completions",
                    headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"},
                    json={"model":current_app.config.get('GROQ_MODEL', 'openai/gpt-oss-120b'),"messages":[{"role":"user","content":prompt}],"max_tokens":1500},
                    timeout=30)
                if rr.status_code == 200:
                    translated = rr.json()["choices"][0]["message"]["content"]
        except: pass
    if request.method == 'POST':
        article.title = request.form.get('title', '').strip()
        article.summary = request.form.get('summary', '')
        article.content = request.form.get('content', '')
        article.source_url = request.form.get('source_url', '')
        article.source_name = request.form.get('source_name', '')
        article.category = request.form.get('category', '세계뉴스')
        article.ai_reason = request.form.get('ai_reason', '')
        _pub = (request.form.get('published_at') or '').strip()
        if _pub:
            try:
                article.published_at = datetime.fromisoformat(_pub)
            except Exception:
                pass
        article.is_selected = 'is_selected' in request.form
        article.updated_at = datetime.now()
        if 'image' in request.files:
            file = request.files['image']
            from services.security import validate_upload, secure_save
            ok, msg = validate_upload(file)
            if ok:
                try:
                    img_dir = os.path.join(current_app.root_path, 'static', 'uploads', 'news')
                    if not os.path.exists(img_dir): os.makedirs(img_dir)
                    article.image_path = secure_save(file, img_dir)
                    # FTP 백업 (이중저장)
                    try:
                        from services.security import ftp_backup
                        _abs = os.path.join(current_app.root_path, article.image_path.lstrip('/'))
                        ftp_backup(_abs, 'news')
                    except Exception:
                        pass
                except Exception:
                    pass
        try:
            ai_res = call_ai_judge(article.title, article.content[:500])
            article.ai_score = ai_res.get('score', 0)
        except:
            article.ai_score = 0
        # 한자/일본어 정리
        try:
            from services.news_service import clean_cjk_text
            cleaned_title, cleaned_summary, cleaned_content = clean_cjk_text(article.title, article.summary, article.content)
            article.title = cleaned_title or article.title
            article.summary = cleaned_summary or article.summary
            article.content = cleaned_content or article.content
        except:
            pass
        db.session.commit()
        return redirect(url_for('.admin_news'))
    return _serve_spa()

@news_bp.route('/admin/news/clean-cjk', methods=['POST'])
def admin_news_clean_cjk():
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    from services.news_service import clean_cjk_text
    tab = request.form.get('tab', 'all')
    query = NewsArticle.query
    if tab == 'world':
        query = query.filter(NewsArticle.category.in_(['미국','중국','러시아','영국','프랑스','동남아시아','중앙아시아','일본','북유럽','서유럽','남아프리카','북아프리카','동유럽','남유럽','호주','UN','유네스코','중동','캐나다','중남미','세계뉴스','환경뉴스','건강정보','복지정보','농업정보','관광소식']))
    elif tab == 'kr_yp':
        query = query.filter(or_(
            NewsArticle.category.in_(['양평','경기','정치','경제','사회','교육','환경','노동','복지','의료','문화','대한민국뉴스','양평소식','정책정보','지역소식']),
            NewsArticle.category.like('양평 %'),
            NewsArticle.category.like('그외 %'),
            NewsArticle.category.like('전체 %'),
        ))
    articles = query.all()
    count = 0
    for a in articles:
        try:
            cleaned_title, cleaned_summary, cleaned_content = clean_cjk_text(a.title, a.summary, a.content)
            if cleaned_title and cleaned_title != a.title:
                a.title = cleaned_title
            if cleaned_summary and cleaned_summary != a.summary:
                a.summary = cleaned_summary
            if cleaned_content and cleaned_content != a.content:
                a.content = cleaned_content
            a.updated_at = datetime.now()
            count += 1
        except:
            pass
    db.session.commit()
    return jsonify({"status": "success", "count": count, "msg": f"✅ 뉴스 {count}개 한자/일본어 정리 완료"})

@news_bp.route('/admin/news/translate-world', methods=['POST'])
def admin_news_translate_world():
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    from services.news_service import ai_translate_and_format
    articles = NewsArticle.query.filter(
        NewsArticle.id >= 194,
        NewsArticle.category == '세계뉴스'
    ).order_by(NewsArticle.id.asc()).all()
    total = len(articles)
    count = 0
    errors = []
    for a in articles:
        try:
            title_text = a.title or ''
            # [미번역] 태그가 있으면 무조건 번역 대상
            needs_translation = '[미번역]' in title_text
            if not needs_translation:
                eng_chars = sum(1 for c in title_text if c.isascii() and c.isalpha())
                total_chars = sum(1 for c in title_text if c.isalpha())
                if total_chars > 0 and eng_chars / total_chars < 0.3:
                    continue
            result = None
            for attempt in range(2):
                try:
                    result = ai_translate_and_format(a.title, a.content or a.summary or '')
                    if result and isinstance(result, dict) and result.get('title'):
                        break
                    result = None
                except Exception as e:
                    print(f"[TRANSLATE_WORLD] 시도 {attempt+1} 실패 #{a.id}: {e}")
                    result = None
            if result and isinstance(result, dict):
                new_title = result.get('title', '')
                new_summary = result.get('summary', '')
                new_content = result.get('content', '')
                if new_title:
                    # [미번역] 태그 제거 후 번역 제목으로 교체
                    a.title = new_title.replace('[미번역] ', '')
                if new_summary:
                    a.summary = new_summary
                if new_content:
                    a.content = new_content
                a.updated_at = datetime.now()
                count += 1
            else:
                errors.append(f"#{a.id}: 번역 실패")
            import time; time.sleep(1)
        except Exception as e:
            errors.append(f"#{a.id}: {str(e)[:50]}")
    db.session.commit()
    msg = f"✅ 세계뉴스 {count}/{total}건 한글 번역 완료"
    if errors:
        msg += f" (실패 {len(errors)}건)"
    return jsonify({"status": "success", "count": count, "total": total, "errors": errors[:5], "msg": msg})

@news_bp.route('/admin/news/import-url', methods=['POST'])
def admin_news_import_url():
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    url = request.form.get('url', '').strip()
    tab = request.form.get('tab', 'world')
    if not url:
        return jsonify({"status": "error", "msg": "URL을 입력하세요."})
    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        resp = requests.get(url, headers=headers, timeout=15)
        resp.encoding = 'utf-8'
        text = resp.text
    except Exception as e:
        return jsonify({"status": "error", "msg": f"페이지를 가져올 수 없습니다: {str(e)}"})
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(text, 'html.parser')
        for tag in soup(['script', 'style', 'nav', 'footer', 'header', 'aside', 'iframe', 'noscript', 'form', 'button']): tag.decompose()
        for pattern in ['gnb', 'lnb', 'menu', 'navi', 'sidebar', 'footer', 'header', 'banner', 'ad ', 'wrap_', 'search', 'comment', 'reply', 'btn_', 'link_']:
            for el in soup.find_all(class_=lambda c: c and pattern in str(c).lower()):
                el.decompose()
            for el in soup.find_all(id=lambda i: i and pattern in str(i).lower()):
                el.decompose()
        main_area = soup.find('article') or soup.find('main') or soup.find('[role="main"]')
        raw_text = main_area.get_text(separator='\n', strip=True) if main_area else soup.get_text(separator='\n', strip=True)
        ui_keywords = ['본문 바로가기', '카테고리 이동', 'MY메뉴', '검색', '공유하기', 'URL복사', '신고하기',
                       '메뉴 열기', '메뉴 닫기', '이웃추가', '폰트 크기', '폰트크기', '블로그', '카페',
                       '메일', '뉴스', '지도', '로그인', 'MY', '메뉴', '펼쳐보기', '더보기']
        lines = [l for l in raw_text.split('\n')
                 if len(l.strip()) >= 3
                 and not any(kw in l for kw in ui_keywords)]
        body_text = '\n'.join(lines)[:3000]
    except Exception as e:
        body_text = text[:2000]
    try:
        from services.news_service import ai_summarize_url
        result = ai_summarize_url(body_text[:3000])
    except Exception as e:
        result = None
    if not result:
        result = {"title": "URL에서 가져온 기사", "summary": "AI 요약 실패", "category": "세계뉴스", "is_useful": True}
    try:
        category = result.get('category', '세계뉴스')
        if tab == 'kr_yp' and category not in ['대한민국뉴스', '양평소식', '정책정보', '지역소식']:
            category = '대한민국뉴스'
        article = NewsArticle(
            title=result.get('title', '가져온 기사'),
            summary=result.get('summary', ''),
            content=f"<p>{body_text[:2000].replace(chr(10), '</p><p>')}</p>",
            source_url=url,
            category=category,
            is_selected=False,
            is_ai_generated=True,
            created_by=session.get('user_id')
        )
        try:
            from services.news_service import clean_cjk_text
            cleaned_title, cleaned_summary, cleaned_content = clean_cjk_text(article.title, article.summary, article.content)
            article.title = cleaned_title or article.title
            article.summary = cleaned_summary or article.summary
            article.content = cleaned_content or article.content
        except:
            pass
        if tab == 'world':
            article.world_ai_approved = True
        elif tab == 'kr_yp':
            article.kr_yp_ai_approved = True
        db.session.add(article)
        db.session.commit()
        return jsonify({"status": "success", "news_id": article.id})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"status": "error", "msg": f"서버 오류: {str(e)}"}), 500

@news_bp.route('/news/like/<int:news_id>', methods=['POST'])
def news_like(news_id):
    if not session.get('username'):
        return jsonify({"status": "error", "msg": "로그인이 필요합니다."}), 401
    uid = session['user_id']
    article = NewsArticle.query.get_or_404(news_id)
    existing = NewsVote.query.filter_by(user_id=uid, news_id=news_id).first()
    if existing:
        if existing.vote == 'like':
            return jsonify({"status": "success", "msg": "이미 추천했습니다.", "likes": article.like_count, "dislikes": article.dislike_count})
        existing.vote = 'like'
        article.like_count += 1
        article.dislike_count = max(0, article.dislike_count - 1)
        add_points(uid, 5, 'like', '뉴스 좋아요', news_id)
    else:
        db.session.add(NewsVote(user_id=uid, news_id=news_id, vote='like'))
        article.like_count += 1
        add_points(uid, 5, 'like', '뉴스 좋아요', news_id)
    db.session.commit()
    return jsonify({"status": "success", "likes": article.like_count, "dislikes": article.dislike_count})

@news_bp.route('/news/dislike/<int:news_id>', methods=['POST'])
def news_dislike(news_id):
    if not session.get('username'):
        return jsonify({"status": "error", "msg": "로그인이 필요합니다."}), 401
    uid = session['user_id']
    article = NewsArticle.query.get_or_404(news_id)
    existing = NewsVote.query.filter_by(user_id=uid, news_id=news_id).first()
    if existing:
        if existing.vote == 'dislike':
            return jsonify({"status": "success", "msg": "이미 싫어요했습니다.", "likes": article.like_count, "dislikes": article.dislike_count})
        existing.vote = 'dislike'
        article.dislike_count += 1
        article.like_count = max(0, article.like_count - 1)
    else:
        db.session.add(NewsVote(user_id=uid, news_id=news_id, vote='dislike'))
        article.dislike_count += 1
    db.session.commit()
    return jsonify({"status": "success", "likes": article.like_count, "dislikes": article.dislike_count})

@news_bp.route('/news/<int:news_id>')
def news_detail(news_id):
    return _serve_spa()

@news_bp.route('/news/comment', methods=['POST'])
def news_comment():
    if not session.get('username'):
        return jsonify({"status": "error", "msg": "로그인이 필요합니다."}), 401
    news_id = request.form.get('news_id', type=int)
    content = request.form.get('content', '').strip()
    parent_id = request.form.get('parent_id', type=int)
    
    if not news_id or not content:
        return jsonify({"status": "error", "msg": "내용을 입력하세요."})
    
    # AI 검토
    ai_res = call_ai_judge("", content, is_comment=True)
    is_hidden = ai_res.get('score', 0) <= -50
    
    comment = NewsComment(
        news_id=news_id,
        user_id=session.get('user_id'),
        author_name=session.get('username'),
        content=content,
        parent_id=parent_id if parent_id else None,
        ai_score=ai_res.get('score', 0),
        is_hidden=is_hidden
    )
    db.session.add(comment)
    add_points(session['user_id'], 10, 'comment', '뉴스 댓글 작성', news_id)
    db.session.commit()
    
    return jsonify({
        "status": "success",
        "ai_score": ai_res.get('score', 0),
        "is_hidden": is_hidden
    })

@news_bp.route('/news/<int:news_id>/comments')
def news_comments_fragment(news_id):
    comments = NewsComment.query.filter_by(news_id=news_id).order_by(NewsComment.created_at.asc()).all()
    return jsonify([{
        'id': c.id, 'news_id': c.news_id, 'author_name': c.author_name,
        'author_email': _author_email(c.user_id),
        'content': c.content, 'parent_id': c.parent_id,
        'ai_score': c.ai_score, 'is_hidden': c.is_hidden,
        'created_at': c.created_at.isoformat() if c.created_at else None,
    } for c in comments])

@news_bp.route('/api/news')
def api_news():
    category = request.args.get('category', '')
    page = request.args.get('page', 1, type=int)
    kr_yp_cats = ['양평','경기','정치','경제','사회','교육','환경','노동','복지','의료','문화','대한민국뉴스','양평소식','정책정보','지역소식']
    world_cats = ['미국','중국','러시아','영국','프랑스','동남아시아','중앙아시아','일본','북유럽','서유럽','남아프리카','북아프리카','동유럽','남유럽','호주','UN','유네스코','중동','캐나다','중남미','세계뉴스','환경뉴스','건강정보','복지정보','농업정보','관광소식']
    if category == 'kr_yp':
        _kr_cond = or_(
            NewsArticle.category.in_(kr_yp_cats),
            NewsArticle.category.like('양평 %'),
            NewsArticle.category.like('그외 %'),
            NewsArticle.category.like('전체 %'),
        )
        q = NewsArticle.query.filter(
            _kr_cond,
            or_(NewsArticle.is_selected == True, NewsArticle.kr_yp_admin_approved == True)
        )
    elif category == 'world':
        q = NewsArticle.query.filter(
            NewsArticle.category.in_(world_cats),
            or_(NewsArticle.is_selected == True, NewsArticle.world_admin_approved == True)
        )
    elif category:
        q = NewsArticle.query.filter(
            NewsArticle.category == category,
            or_(NewsArticle.is_selected == True, NewsArticle.world_admin_approved == True, NewsArticle.kr_yp_admin_approved == True)
        )
    else:
        q = NewsArticle.query.filter(
            NewsArticle.category.in_(kr_yp_cats + world_cats),
            or_(NewsArticle.is_selected == True, NewsArticle.world_admin_approved == True, NewsArticle.kr_yp_admin_approved == True)
        )
    from sqlalchemy import func as _f
    scope = (request.args.get('scope') or '').strip()
    topic = (request.args.get('topic') or '').strip()
    # 선택지 목록은 필터 적용 전에 계산
    _cats_all = [c for (c,) in q.with_entities(NewsArticle.category).distinct().order_by(NewsArticle.category).all()]
    _scopes = sorted({c.split(' ', 1)[0] for c in _cats_all if ' ' in c})
    from services.labor_news_collector import TOPIC_ORDER as _TOPIC_ORDER
    _topics = list(_TOPIC_ORDER)
    if category == 'kr_yp':
        if scope:
            q = q.filter(NewsArticle.category.like(scope + ' %'))
        if topic:
            q = q.filter(NewsArticle.category.like('% ' + topic))
    _cats = [c for (c,) in q.with_entities(NewsArticle.category).distinct().order_by(NewsArticle.category).all()]
    _srcs = [x for (x,) in q.with_entities(NewsArticle.source_name).distinct().order_by(NewsArticle.source_name).all() if x]
    sub = (request.args.get('sub') or '').strip()
    src = (request.args.get('source') or '').strip()
    if sub:
        q = q.filter(NewsArticle.category == sub)
    if src:
        q = q.filter(NewsArticle.source_name == src)
    _order_dt = func.coalesce(NewsArticle.published_at, NewsArticle.created_at)
    _order_day = func.date(_order_dt)

    if category == 'kr_yp':
        # 양평 → 정부/전국 정책 → 인접 지역 → 그 외 순
        _yang_title = NewsArticle.title.ilike('%양평%')
        _yang_summary = NewsArticle.summary.ilike('%양평%')
        _gov = or_(*[NewsArticle.title.ilike(f'%{k}%') for k in
                     ('정부', '국회', '부처', '장관', '전국', '정책', '지원금', '개편', '법안', '대통령실')] +
                   [NewsArticle.summary.ilike(f'%{k}%') for k in ('전국', '정부', '지원금')])
        _near = or_(*[NewsArticle.title.ilike(f'%{k}%') for k in
                      ('경기', '여주', '광주', '하남', '남양주', '가평', '홍천', '횡성', '원주', '이천')])
        _tier = case((_yang_title, 0), (_yang_summary, 1), (_gov, 2), (_near, 3), else_=4)
        articles = q.order_by(
            _tier.asc(),
            _order_day.desc(),
            NewsArticle.source_name.asc(),
            _order_dt.desc(),
            NewsArticle.id.desc(),
        ).paginate(page=page, per_page=21, error_out=False)
    else:
        articles = q.order_by(
            _order_day.desc(),
            NewsArticle.source_name.asc(),
            _order_dt.desc(),
            NewsArticle.id.desc(),
        ).paginate(page=page, per_page=21, error_out=False)
    return jsonify({
        'items': [{
            'id': a.id, 'title': a.title, 'summary': a.summary,
            'source_name': a.source_name, 'source_url': a.source_url or '', 'category': a.category,
            'image_path': a.image_path, 'ai_score': a.ai_score,
            'like_count': a.like_count, 'dislike_count': a.dislike_count,
            'created_at': a.created_at.isoformat() if a.created_at else None,
            'published_at': a.published_at.isoformat() if a.published_at else None,
        } for a in articles.items],
        'page': articles.page,
        'pages': articles.pages,
        'total': articles.total,
        'categories': _cats, 'scopes': _scopes, 'topics': _topics, 'scope': scope, 'topic': topic,
        'sources': _srcs,
        'sub': sub,
        'source': src,
    })

@news_bp.route('/api/news/content/<int:news_id>')
def api_news_content(news_id):
    a = NewsArticle.query.get_or_404(news_id)
    return jsonify({
        'title': a.title,
        'source_url': a.source_url or '',
        'source_name': a.source_name or '',
        'content': a.content or '본문 내용이 없습니다.',
        'category': a.category,
        'summary': a.summary or '',
        'created_at': a.created_at.isoformat() if a.created_at else None,
        'published_at': a.published_at.isoformat() if a.published_at else None,
    })

def _get_news_with_recs(news_list):
    """각 뉴스에 승인된 추천링크 로드"""
    for a in news_list.items:
        a.recs = NewsRecommendation.query.filter_by(news_id=a.id, is_approved=True).order_by(NewsRecommendation.created_at.desc()).limit(3).all()
    return news_list

@news_bp.route('/world-news')
def world_news():
    page = request.args.get('page', 1, type=int)
    news_list = NewsArticle.query.filter(NewsArticle.is_selected == True, NewsArticle.world_admin_approved == True, NewsArticle.category.in_(['미국','중국','러시아','영국','프랑스','동남아시아','중앙아시아','일본','북유럽','서유럽','남아프리카','북아프리카','동유럽','남유럽','호주','UN','유네스코','중동','캐나다','중남미','세계뉴스','환경뉴스','건강정보','복지정보','농업정보','관광소식'])).order_by(NewsArticle.like_count.desc(), NewsArticle.created_at.desc()).paginate(page=page, per_page=12, error_out=False)
    return _serve_spa()

@news_bp.route('/yp-news')
def yp_news():
    page = request.args.get('page', 1, type=int)
    news_list = NewsArticle.query.filter(NewsArticle.is_selected == True, db.or_(NewsArticle.world_admin_approved == True, NewsArticle.kr_yp_admin_approved == True)).order_by(NewsArticle.like_count.desc(), NewsArticle.created_at.desc()).paginate(page=page, per_page=12, error_out=False)
    return _serve_spa()

@news_bp.route('/kr-yp-news')
def kr_yp_news():
    page = request.args.get('page', 1, type=int)
    news_list = NewsArticle.query.filter(
        NewsArticle.is_selected == True,
        NewsArticle.kr_yp_admin_approved == True,
        db.or_(
            NewsArticle.category.in_(['양평','경기','정치','경제','사회','교육','환경','노동','복지','의료','문화','대한민국뉴스','양평소식','정책정보','지역소식']),
            NewsArticle.category.like('양평 %'),
            NewsArticle.category.like('그외 %'),
            NewsArticle.category.like('전체 %'),
        )
    ).order_by(NewsArticle.like_count.desc(), NewsArticle.created_at.desc()).paginate(page=page, per_page=12, error_out=False)
    return _serve_spa()

@news_bp.route('/news/<int:news_id>/recommend', methods=['POST'])
def news_recommend(news_id):
    if not session.get('username'):
        return jsonify({"status": "error", "msg": "로그인이 필요합니다."}), 401
    article = NewsArticle.query.get_or_404(news_id)
    title = request.form.get('title', '').strip()
    url = request.form.get('url', '').strip()
    description = request.form.get('description', '').strip()
    if not title or not url:
        return jsonify({"status": "error", "msg": "제목과 URL을 입력하세요."})
    rec = NewsRecommendation(
        news_id=news_id,
        user_id=session.get('user_id'),
        author_name=session.get('username'),
        title=title,
        url=url,
        description=description
    )
    db.session.add(rec)
    db.session.commit()
    return jsonify({"status": "success", "msg": "추천링크가 접수되었습니다. 관리자 승인 후 게시됩니다."})

@news_bp.route('/news/<int:news_id>/recommendations')
def news_recommendations_fragment(news_id):
    recs = NewsRecommendation.query.filter_by(news_id=news_id, is_approved=True).order_by(NewsRecommendation.created_at.desc()).all()
    return jsonify([{
        'id': r.id, 'news_id': r.news_id, 'title': r.title, 'url': r.url,
        'description': r.description, 'author_name': r.author_name,
        'is_approved': r.is_approved,
        'created_at': r.created_at.isoformat() if r.created_at else None,
    } for r in recs])

@news_bp.route('/api/news/recommendations/pending')
def api_news_recommendations_pending():
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"error":"권한 없음"}), 403
    recs = NewsRecommendation.query.filter_by(is_approved=False).order_by(NewsRecommendation.created_at.desc()).limit(50).all()
    return jsonify([{
        'id': r.id, 'news_id': r.news_id, 'title': r.title, 'url': r.url,
        'description': r.description, 'author_name': r.author_name,
        'created_at': r.created_at.isoformat() if r.created_at else None,
    } for r in recs])

@news_bp.route('/admin/news/recommendations')
def admin_news_recommendations():
    if session.get('role') not in ['admin', 'leader']:
        return "권한 없음", 403
    page = request.args.get('page', 1, type=int)
    recs = NewsRecommendation.query.filter_by(is_approved=False).order_by(NewsRecommendation.created_at.desc()).paginate(page=page, per_page=20, error_out=False)
    return _serve_spa()

@news_bp.route('/admin/news/recommendation/approve/<int:rec_id>')
def admin_news_recommendation_approve(rec_id):
    if session.get('role') not in ['admin', 'leader']:
        return "권한 없음", 403
    rec = NewsRecommendation.query.get_or_404(rec_id)
    rec.is_approved = True
    rec.approved_by = session.get('user_id')
    rec.approved_at = datetime.now()
    db.session.commit()
    return redirect(url_for('.admin_news_recommendations'))

@news_bp.route('/admin/news/recommendation/reject/<int:rec_id>')
def admin_news_recommendation_reject(rec_id):
    if session.get('role') not in ['admin', 'leader']:
        return "권한 없음", 403
    rec = NewsRecommendation.query.get_or_404(rec_id)
    db.session.delete(rec)
    db.session.commit()
    return redirect(url_for('.admin_news_recommendations'))


# === LaborNewsArticle (노사 뉴스 전용) ===

@news_bp.route('/api/admin/labor-news')
def api_admin_labor_news():
    if not is_legal_manager():
        return jsonify({"error": "권한 없음"}), 403
    page = int(request.args.get('page', 1))
    per_page = 20
    q = LaborNewsArticle.query
    total = q.count()
    items = q.order_by(LaborNewsArticle.created_at.desc()).offset((page-1)*per_page).limit(per_page).all()
    return jsonify({'items': [{
        'id': a.id, 'title': a.title, 'summary': (a.summary or '')[:200],
        'category': a.category, 'ai_reason': a.ai_reason or '',
        'source_url': a.source_url or '', 'is_selected': a.is_selected or False,
        'created_at': a.created_at.isoformat() if a.created_at else None,
    } for a in items], 'total_pages': max(1, (total + per_page - 1) // per_page)})

@news_bp.route('/api/admin/labor-news/<int:news_id>')
def api_admin_labor_news_detail(news_id):
    if not is_legal_manager():
        return jsonify({"error": "권한 없음"}), 403
    a = LaborNewsArticle.query.get_or_404(news_id)
    return jsonify({
        'id': a.id, 'title': a.title or '', 'summary': a.summary or '',
        'content': a.content or '', 'source_url': a.source_url or '',
        'source_name': a.source_name or '', 'category': a.category or '정책정보',
        'ai_reason': a.ai_reason or '', 'is_selected': a.is_selected or False,
    })

@news_bp.route('/admin/labor-news/ai-suggest', methods=['POST'])
def admin_labor_news_ai_suggest():
    if not is_legal_manager():
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    tab = request.form.get('tab', 'kr_yp')
    try:
        trending_context = '노동법률, 임금체불, 부당해고, 산업재해, 노사관계'
        from services.news_service import ai_search_news
        suggestions = ai_search_news(news_type=tab, trending_context=trending_context, labor_only=True)
        if not suggestions:
            return jsonify({"status": "error", "msg": "AI 주제 제안 실패. Motif API 키를 확인하세요."})
        from services.naver_news import search_news
        count = 0
        for item in suggestions:
            title = item.get('title', '')
            if not title:
                continue
            search_lang = 'en' if tab == 'world' else 'ko'
            news_results, news_source = search_news(title, display=1, language=search_lang)
            if news_results:
                real = news_results[0]
                category = item.get('category', '정책정보')
                ai_reason = item.get('reason', '')
                raw_title = real.get('title', title)
                raw_desc = real.get('description', '')
                if tab == 'world' and raw_title:
                    try:
                        from services.news_service import _motif_text
                        trans = _motif_text(
                            "Translate English news to natural Korean. Output JSON only.",
                            f"Translate to Korean:\nEN title: {raw_title[:200]}\nEN description: {raw_desc[:500]}\n\nJSON: {{\"title\": \"번역된 제목\", \"description\": \"번역된 내용\"}}",
                            format_json=True
                        )
                        if trans:
                            raw_title = trans.get('title', raw_title) or raw_title
                            raw_desc = trans.get('description', raw_desc) or raw_desc
                    except:
                        pass
                article = LaborNewsArticle(
                    title=raw_title,
                    summary=(raw_desc or '')[:200],
                    content=f"<p>{(raw_desc or '')[:1000]}</p>",
                    category=category,
                    source_url=real.get('url', ''),
                    is_ai_generated=True,
                    is_selected=False,
                    ai_reason=ai_reason,
                    created_by=session.get('user_id'),
                    source_name=news_source
                )
                try:
                    from services.news_service import clean_cjk_text
                    cleaned_title, cleaned_summary, cleaned_content = clean_cjk_text(article.title, article.summary, article.content)
                    article.title = cleaned_title or article.title
                    article.summary = cleaned_summary or article.summary
                    article.content = cleaned_content or article.content
                except:
                    pass
                db.session.add(article)
                count += 1
        db.session.commit()
        return jsonify({"status": "success", "count": count, "msg": f"✅ 노사 뉴스 {count}개를 가져왔습니다."})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"status": "error", "msg": f"서버 오류: {str(e)}"}), 500

@news_bp.route('/admin/labor-news/import-url', methods=['POST'])
def admin_labor_news_import_url():
    if not is_legal_manager():
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    url = request.form.get('url', '').strip()
    if not url:
        return jsonify({"status": "error", "msg": "URL을 입력하세요."})
    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        resp = requests.get(url, headers=headers, timeout=15)
        resp.encoding = 'utf-8'
        text = resp.text
    except Exception as e:
        return jsonify({"status": "error", "msg": f"페이지를 가져올 수 없습니다: {str(e)}"})
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(text, 'html.parser')
        for tag in soup(['script', 'style', 'nav', 'footer', 'header', 'aside', 'iframe', 'noscript', 'form', 'button']): tag.decompose()
        for pattern in ['gnb', 'lnb', 'menu', 'navi', 'sidebar', 'footer', 'header', 'banner', 'ad ', 'wrap_', 'search', 'comment', 'reply', 'btn_', 'link_']:
            for el in soup.find_all(class_=lambda c: c and pattern in str(c).lower()):
                el.decompose()
            for el in soup.find_all(id=lambda i: i and pattern in str(i).lower()):
                el.decompose()
        main_area = soup.find('article') or soup.find('main') or soup.find('[role="main"]')
        raw_text = main_area.get_text(separator='\n', strip=True) if main_area else soup.get_text(separator='\n', strip=True)
        ui_keywords = ['본문 바로가기', '카테고리 이동', 'MY메뉴', '검색', '공유하기', 'URL복사', '신고하기',
                       '메뉴 열기', '메뉴 닫기', '이웃추가', '폰트 크기', '폰트크기', '블로그', '카페',
                       '메일', '뉴스', '지도', '로그인', 'MY', '메뉴', '펼쳐보기', '더보기']
        lines = [l for l in raw_text.split('\n')
                 if len(l.strip()) >= 3
                 and not any(kw in l for kw in ui_keywords)]
        body_text = '\n'.join(lines)[:3000]
    except Exception as e:
        body_text = text[:2000]
    try:
        from services.news_service import ai_summarize_url
        result = ai_summarize_url(body_text[:3000])
    except Exception as e:
        result = None
    if not result:
        result = {"title": "URL에서 가져온 기사", "summary": "AI 요약 실패", "category": "정책정보", "is_useful": True}
    try:
        article = LaborNewsArticle(
            title=result.get('title', '가져온 기사'),
            summary=result.get('summary', ''),
            content=f"<p>{body_text[:2000].replace(chr(10), '</p><p>')}</p>",
            source_url=url,
            category=result.get('category', '정책정보'),
            is_selected=False,
            is_ai_generated=True,
            created_by=session.get('user_id')
        )
        try:
            from services.news_service import clean_cjk_text
            cleaned_title, cleaned_summary, cleaned_content = clean_cjk_text(article.title, article.summary, article.content)
            article.title = cleaned_title or article.title
            article.summary = cleaned_summary or article.summary
            article.content = cleaned_content or article.content
        except:
            pass
        db.session.add(article)
        db.session.commit()
        return jsonify({"status": "success", "news_id": article.id})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"status": "error", "msg": f"서버 오류: {str(e)}"}), 500

@news_bp.route('/admin/labor-news/toggle/<int:news_id>')
def admin_labor_news_toggle(news_id):
    if not is_legal_manager():
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    article = LaborNewsArticle.query.get_or_404(news_id)
    article.is_selected = not article.is_selected
    article.updated_at = datetime.now()
    db.session.commit()
    return jsonify({"status": "success", "is_selected": article.is_selected})

@news_bp.route('/admin/labor-news/delete/<int:news_id>', methods=['POST'])
def admin_labor_news_delete(news_id):
    if not is_legal_manager():
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    article = LaborNewsArticle.query.get_or_404(news_id)
    db.session.delete(article)
    db.session.commit()
    return jsonify({"status": "success"})

@news_bp.route('/admin/labor-news/edit/<int:news_id>', methods=['GET', 'POST'])
def admin_labor_news_edit(news_id):
    if not is_legal_manager():
        return "권한 없음", 403
    article = LaborNewsArticle.query.get_or_404(news_id)
    if request.method == 'POST':
        article.title = request.form.get('title', '').strip()
        article.summary = request.form.get('summary', '')
        article.content = request.form.get('content', '')
        article.source_url = request.form.get('source_url', '')
        article.source_name = request.form.get('source_name', '')
        article.category = request.form.get('category', '정책정보')
        article.ai_reason = request.form.get('ai_reason', '')
        article.is_selected = 'is_selected' in request.form
        article.updated_at = datetime.now()
        db.session.commit()
        return redirect(url_for('.admin_news'))
    return _serve_spa()

@news_bp.route('/admin/labor-news/create', methods=['GET', 'POST'])
def admin_labor_news_create():
    if not is_legal_manager():
        return "권한 없음", 403
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        if not title:
            return "<script>alert('제목을 입력하세요.'); history.back();</script>"
        article = LaborNewsArticle(
            title=title,
            summary=request.form.get('summary', ''),
            content=request.form.get('content', ''),
            source_url=request.form.get('source_url', ''),
            source_name=request.form.get('source_name', ''),
            category=request.form.get('category', '정책정보'),
            ai_reason=request.form.get('ai_reason', ''),
            is_selected='is_selected' in request.form,
            created_by=session.get('user_id')
        )
        db.session.add(article)
        db.session.commit()
        return redirect(url_for('.admin_news'))
    return _serve_spa()

@news_bp.route('/admin/labor-news/collect', methods=['POST'])
def admin_labor_news_collect():
    if not is_legal_manager():
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    try:
        from services.labor_news_collector import collect_labor_news
        count, mode = collect_labor_news()
        if mode == 'rss':
            msg = f"⚠️ Naver API 실패 - Google News RSS로 {count}건의 노동뉴스를 수집했습니다."
        else:
            msg = f"✅ {count}건의 노동뉴스를 수집했습니다."
        return jsonify({"status": "success", "count": count, "mode": mode, "msg": msg})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"status": "error", "msg": f"수집 오류: {str(e)[:100]}"}), 500

@news_bp.route('/admin/news/collect', methods=['POST'])
def admin_news_collect():
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    try:
        from services.labor_news_collector import collect_kr_yp_news
        count, mode = collect_kr_yp_news()
        if mode == 'rss':
            msg = f"⚠️ Naver API 실패 - Google News RSS로 {count}건의 대한민국·양평 뉴스를 수집했습니다."
        else:
            msg = f"✅ {count}건의 대한민국·양평 뉴스를 수집했습니다."
        return jsonify({"status": "success", "count": count, "mode": mode, "msg": msg})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"status": "error", "msg": f"수집 오류: {str(e)[:100]}"}), 500

@news_bp.route('/admin/news/collect-world', methods=['POST'])
def admin_news_collect_world():
    if session.get('role') not in ['admin', 'leader']:
        return jsonify({"status": "error", "msg": "권한 없음"}), 403
    try:
        from services.labor_news_collector import collect_world_news
        count = collect_world_news()
        scored = 0
        try:
            from services.news_service import ai_triage_world_news
            scored = ai_triage_world_news()
        except Exception as _se:
            print(f"[WORLD_COLLECT] AI 채점 오류: {_se}")
        return jsonify({"status": "success", "count": count, "scored": scored,
                        "msg": f"✅ 세계뉴스 {count}건 수집 · AI 채점 {scored}건"})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"status": "error", "msg": f"수집 오류: {str(e)[:100]}"}), 500


@news_bp.route('/labor-news/like/<int:labor_news_id>', methods=['POST'])
def labor_news_like(labor_news_id):
    if not session.get('username'):
        return jsonify({"status": "error", "msg": "로그인이 필요합니다."}), 401
    uid = session['user_id']
    article = LaborNewsArticle.query.get_or_404(labor_news_id)
    
    # 관리자/리더는 Xml 차감 없음
    is_manager = session.get('role') in ['admin', 'leader']
    
    # 게시물별 투표 횟수 계산
    vote_count = LaborNewsVote.query.filter_by(user_id=uid, labor_news_id=labor_news_id).count()
    cost = 1 if is_manager else (2 ** vote_count)
    
    # Xml 차감 (관리자가 아닌 경우)
    if not is_manager:
        from models import User
        user = User.query.get(uid)
        if not user or (user.points or 0) < cost:
            return jsonify({"status": "error", "msg": f"Xml이 부족합니다. 필요: {cost}Xml"}), 400
        add_points(uid, -cost, 'like', f'노동뉴스 좋아요 ({cost}Xml)', labor_news_id)
    
    # 투표 기록 추가
    db.session.add(LaborNewsVote(user_id=uid, labor_news_id=labor_news_id, vote='like', cost=cost))
    article.like_count += 1
    db.session.commit()
    
    return jsonify({
        "status": "success",
        "likes": article.like_count,
        "dislikes": article.dislike_count,
        "cost": cost,
        "next_cost": 2 ** (vote_count + 1) if not is_manager else 0
    })


@news_bp.route('/labor-news/dislike/<int:labor_news_id>', methods=['POST'])
def labor_news_dislike(labor_news_id):
    if not session.get('username'):
        return jsonify({"status": "error", "msg": "로그인이 필요합니다."}), 401
    uid = session['user_id']
    article = LaborNewsArticle.query.get_or_404(labor_news_id)
    
    # 관리자/리더는 Xml 차감 없음
    is_manager = session.get('role') in ['admin', 'leader']
    
    # 게시물별 투표 횟수 계산
    vote_count = LaborNewsVote.query.filter_by(user_id=uid, labor_news_id=labor_news_id).count()
    cost = 1 if is_manager else (2 ** vote_count)
    
    # Xml 차감 (관리자가 아닌 경우)
    if not is_manager:
        from models import User
        user = User.query.get(uid)
        if not user or (user.points or 0) < cost:
            return jsonify({"status": "error", "msg": f"Xml이 부족합니다. 필요: {cost}Xml"}), 400
        add_points(uid, -cost, 'dislike', f'노동뉴스 별로예요 ({cost}Xml)', labor_news_id)
    
    # 투표 기록 추가
    db.session.add(LaborNewsVote(user_id=uid, labor_news_id=labor_news_id, vote='dislike', cost=cost))
    article.dislike_count += 1
    db.session.commit()
    
    return jsonify({
        "status": "success",
        "likes": article.like_count,
        "dislikes": article.dislike_count,
        "cost": cost,
        "next_cost": 2 ** (vote_count + 1) if not is_manager else 0
    })

