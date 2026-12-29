import os
import re
import time
import hashlib
from collections import defaultdict
from flask import Blueprint, render_template, request, redirect, url_for, jsonify, session, current_app, send_file
from models import db, User, Post, Comment, PointHistory, AiKnowledge, NewsArticle, \
    LegalPost, PsychoPost, ShareReport, VillageBroadcast, Message, Note, VillagePage, \
    VillagePlace, EpubBook, EpubPage, EpubMedia, EmailLog, MailSeen, MailArchive, PushSubscription

admin_bp = Blueprint('admin', __name__)

from services import mailbox_pop3
_MAIL_SEND_TIMES = defaultdict(list)
_MAIL_TRANSLATE_TIMES = defaultdict(list)
_TRANSLATE_CACHE = {}
_REPLY_TRANSLATE_CACHE = {}

# 관리자 메일함에서 지원하는 번역 대상 언어
_MAIL_LANG_NAMES = {
    'ko': '한국어', 'en': 'English', 'ja': '日本語', 'zh': '중국어(간체)',
    'de': 'Deutsch', 'fr': 'Français', 'es': 'Español', 'pt': 'Português',
    'it': 'Italiano', 'ru': 'Русский', 'vi': 'Tiếng Việt', 'th': 'ไทย',
    'id': 'Bahasa Indonesia', 'ar': 'العربية', 'tr': 'Türkçe',
    'hi': 'हिन्दी', 'mn': 'Монгол хэл', 'nl': 'Nederlands',
    'sv': 'Svenska', 'pl': 'Polski', 'uk': 'Українська',
}

# 국가 최상위 도메인(ccTLD) → 기본 언어
_TLD_LANG = {
    'kr': 'ko', 'jp': 'ja', 'cn': 'zh', 'tw': 'zh', 'hk': 'zh', 'mo': 'zh',
    'de': 'de', 'at': 'de', 'ch': 'de', 'fr': 'fr', 'be': 'fr', 'lu': 'fr',
    'es': 'es', 'mx': 'es', 'ar': 'es', 'cl': 'es', 'co': 'es', 'pe': 'es',
    'pt': 'pt', 'br': 'pt', 'it': 'it', 'sm': 'it', 'ru': 'ru', 'by': 'ru',
    'kz': 'ru', 'kg': 'ru', 'ua': 'uk', 'vi': 'vi', 'th': 'th', 'id': 'id',
    'tr': 'tr', 'sa': 'ar', 'ae': 'ar', 'eg': 'ar', 'qa': 'ar', 'kw': 'ar',
    'bh': 'ar', 'om': 'ar', 'jo': 'ar', 'lb': 'ar', 'iq': 'ar', 'sy': 'ar',
    'ye': 'ar', 'ly': 'ar', 'tn': 'ar', 'dz': 'ar', 'ma': 'ar', 'in': 'hi',
    'mn': 'mn', 'nl': 'nl', 'se': 'sv', 'pl': 'pl', 'gb': 'en', 'uk': 'en',
    'au': 'en', 'nz': 'en', 'ie': 'en', 'us': 'en', 'ca': 'en', 'ph': 'en',
    'sg': 'en',
}


def _guess_reply_lang(from_addr, text=''):
    """받은 메일 주소의 국가 도메인과 본문 문자/단어로 답장 대상 언어를 추정"""
    addr = str(from_addr or '').strip().lower()
    domain = addr.rsplit('@', 1)[-1] if '@' in addr else ''
    tld = domain.rsplit('.', 1)[-1] if '.' in domain else ''
    if tld in _TLD_LANG and _TLD_LANG[tld]:
        return _TLD_LANG[tld]
    t = str(text or '')
    if re.search(r'[\uac00-\ud7af\u1100-\u11ff]', t):
        return 'ko'
    if re.search(r'[\u3040-\u30ff]', t):
        return 'ja'
    if re.search(r'[\u4e00-\u9fff]', t):
        return 'zh'
    if re.search(r'[\u0400-\u04ff]', t):
        return 'ru'
    if re.search(r'[\u0600-\u06ff]', t):
        return 'ar'
    if re.search(r'[\u0e00-\u0e7f]', t):
        return 'th'
    if re.search(r'[\u0900-\u097f]', t):
        return 'hi'
    if re.search(r'[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]', t, re.I):
        return 'vi'
    # 라틴 문자권: 흔한 인사·단어로 대략 판별 (불확실하면 English)
    low = t.lower()
    scores = {
        'fr': len(re.findall(r'\b(bonjour|merci|vous|nous|suis|pour|avec|cordialement|madame|monsieur)\b', low)),
        'de': len(re.findall(r'\b(hallo|danke|ich|wir|bitte|und|nicht|grüße|freundlichen|sehr)\b', low)),
        'es': len(re.findall(r'\b(hola|gracias|usted|nosotros|por favor|saludos|estimado|queremos)\b', low)),
        'pt': len(re.findall(r'\b(ol[aá]|obrigad[oa]|voc[eê]|n[aã]o|por favor|atenciosamente|prezado)\b', low)),
        'it': len(re.findall(r'\b(ciao|grazie|buongiorno|sono|per favore|cordiali|gentile)\b', low)),
        'nl': len(re.findall(r'\b(hallo|bedankt|ik|wij|alstublieft|vriendelijke|groeten)\b', low)),
    }
    best = max(scores, key=scores.get)
    return best if scores[best] >= 2 else 'en'


def _translate_reply_fields(target, subject, body):
    """답장 제목·본문을 대상 언어로 번역. 반환 ((번역제목, 번역본문), cached)"""
    now = time.time()
    digest = hashlib.md5(((subject or '') + '\n\0' + (body or '')).encode('utf-8')).hexdigest()
    key = ('reply', target, digest)
    cached = _REPLY_TRANSLATE_CACHE.get(key)
    if cached and now - cached[0] < 600:
        return cached[1], True
    from services.ai_service import ai_json
    lang = _MAIL_LANG_NAMES.get(target, target)
    system = (
        "당신은 전문 번역가입니다. 한국어 이메일 답장의 제목과 본문을 지정한 대상 언어로 "
        "자연스럽고 정확하게 번역하세요. 원문의 의미와 말투를 유지하고, 링크·이메일 주소·숫자·"
        "고유명사·줄바꿈은 그대로 유지하세요. 원문에 없는 내용을 추가하거나 설명하지 마세요. "
        '결과는 반드시 JSON {"subject":"번역된 제목","body":"번역된 본문"} 형식으로만 답하세요.'
    )
    user = f"대상 언어: {lang}\n\n제목:\n{subject or ''}\n\n본문:\n{body or ''}"
    result = ai_json('mail_translate', system, user, timeout=90, max_tokens=8000,
                     reasoning_effort='low')
    ts = str(result.get('subject') or '').strip() if isinstance(result, dict) else ''
    tb = str(result.get('body') or '').strip() if isinstance(result, dict) else ''
    if not tb:
        raise RuntimeError('번역 결과가 없습니다. (AI 키/한도 확인)')
    if len(_REPLY_TRANSLATE_CACHE) > 100:
        _REPLY_TRANSLATE_CACHE.clear()
    _REPLY_TRANSLATE_CACHE[key] = (now, (ts, tb))
    return (ts, tb), False

def _serve_spa():
    import os
    path = os.path.join(current_app.root_path, 'frontend', 'dist', 'index.html')
    if os.path.exists(path):
        return send_file(path)
    return render_template('intro.html')

def _is_admin_or_leader():
    return session.get('role') in ('leader', 'admin')


def _iso_kst(value):
    """서버의 KST 벽시계 문자열을 표준시 오프셋이 포함된 ISO 문자열로 변환"""
    if not value:
        return value
    s = str(value)
    if len(s) == 19 and s[4] == '-' and s[10] == ' ':
        return s.replace(' ', 'T') + '+09:00'
    return s

def _has_managed_page(page_key):
    mp_str = session.get('managed_pages') or ''
    if not mp_str:
        uid = session.get('user_id')
        if uid:
            u = User.query.get(uid)
            mp_str = u.managed_pages or '' if u else ''
    return page_key in mp_str.split(',')


def _page_or_leader(page_key):
    """leader 또는 해당 페이지 담당자만 허용.

    admin은 담당자들의 통칭이므로 role=admin 만으로는 통과시키지 않는다.
    """
    return session.get('role') == 'leader' or _has_managed_page(page_key)

def add_points(user_id, amount, change_type, description, related_id=None):
    user = User.query.get(user_id)
    if not user: return
    user.points = (user.points or 0) + amount
    h = PointHistory(user_id=user_id, change_type=change_type, amount=amount,
                     balance_after=user.points, description=description, related_id=related_id)
    db.session.add(h)
    return user.points


# --- API endpoints for SPA admin ---

@admin_bp.route('/api/admin/posts')
def api_admin_posts():
    if not (_page_or_leader('admin_proposals') or _page_or_leader('all_proposals')):
        return jsonify({'error': '권한 없음'}), 403
    posts = Post.query.order_by(Post.created_at.desc()).all()
    return jsonify([{
        'id': p.id, 'title': p.title, 'content': p.content[:100],
        'file_path': p.file_path, 'total_score': p.total_score,
        'is_forced_approved': p.is_forced_approved,
        'created_at': p.created_at.isoformat() if p.created_at else None,
    } for p in posts])

@admin_bp.route('/api/admin/users')
def api_admin_users():
    if not _page_or_leader('admin_users'): return jsonify({'error': '권한 없음'}), 403
    users = User.query.order_by(User.id.desc()).all()
    from models import DIDDocument, VerifiableCredential

    def _vm(u):
        if getattr(u, 'jin_verified_at', None):
            return 'jin'
        if u.is_verified_resident:
            return 'neighbor'
        return None

    return jsonify([{
        'id': u.id, 'email': u.email, 'username': u.username,
        'real_name': u.real_name, 'role': u.role, 'town': u.town,
        'village': u.village, 'points': u.points,
        'is_verified_resident': u.is_verified_resident,
        'jin_verified_at': u.jin_verified_at.strftime('%Y-%m-%d') if getattr(u, 'jin_verified_at', None) else None,
        'verified_method': _vm(u),
        'managed_pages': u.managed_pages,
        'has_did': DIDDocument.query.filter_by(user_id=u.id).first() is not None,
        'has_vc': VerifiableCredential.query.filter_by(subject_user_id=u.id, revoked=False).first() is not None,
    } for u in users])

@admin_bp.route('/api/admin/users/search')
def api_admin_users_search():
    if not _page_or_leader('admin_users'): return jsonify({'error': '권한 없음'}), 403
    q = request.args.get('q', '').strip()
    if not q: return jsonify([])
    pattern = f'%{q}%'
    users = User.query.filter(
        db.or_(User.email.ilike(pattern), User.real_name.ilike(pattern), User.username.ilike(pattern))
    ).limit(20).all()
    from models import DIDDocument
    return jsonify([{
        'id': u.id, 'username': u.username, 'real_name': u.real_name, 'email': u.email or '',
        'town': u.town, 'village': u.village,
        'is_verified_resident': u.is_verified_resident,
        'jin_verified_at': u.jin_verified_at.strftime('%Y-%m-%d') if getattr(u, 'jin_verified_at', None) else None,
        'verified_method': 'jin' if getattr(u, 'jin_verified_at', None) else ('neighbor' if u.is_verified_resident else None),
        'did': DIDDocument.query.filter_by(user_id=u.id).first().did if DIDDocument.query.filter_by(user_id=u.id).first() else None,
    } for u in users])

@admin_bp.route('/api/admin/user-by-email')
def api_admin_user_by_email():
    if not (_is_admin_or_leader()): return jsonify({'error': '권한 없음'}), 403
    email = request.args.get('email', '').strip()
    if not email: return jsonify({'found': False})
    u = User.query.filter(db.func.lower(User.email) == email.lower()).first()
    if not u: return jsonify({'found': False})
    return jsonify({'found': True, 'id': u.id, 'name': u.email or u.username, 'email': u.email})

@admin_bp.route('/api/admin/stores')
def api_admin_stores():
    if not _page_or_leader('admin_stores'): return jsonify({'error': '권한 없음'}), 403
    from models import StoreInfo
    stores = StoreInfo.query.order_by(StoreInfo.name).all()
    return jsonify([{
        'id': s.id, 'name': s.name, 'town': s.town, 'village': s.village,
        'our_link': s.our_link, 'store_homepage': s.store_homepage,
        'smartplace': s.smartplace, 'latitude': s.latitude, 'longitude': s.longitude,
    } for s in stores])

@admin_bp.route('/api/admin/alerts')
def api_admin_alerts():
    if not _page_or_leader('admin_alerts'): return jsonify({'error': '권한 없음'}), 403
    from models import VillageAlert
    alerts = VillageAlert.query.order_by(VillageAlert.created_at.desc()).all()
    return jsonify([{
        'id': a.id, 'title': a.title, 'content': a.content,
        'town': a.town, 'village': a.village, 'alert_type': a.alert_type,
        'urgency': a.urgency, 'author_name': a.author_name,
        'is_active': a.is_active,
        'created_at': a.created_at.isoformat() if a.created_at else None,
    } for a in alerts])

@admin_bp.route('/api/admin/share-reports')
def api_admin_share_reports():
    me = User.query.get(session.get('user_id')) if session.get('user_id') else None
    role = session.get('role') or (me.role if me else '')
    pages = (me.managed_pages or '').split(',') if me else []
    is_mgr = role == 'leader' or 'admin_share' in pages or 'share' in pages
    if not is_mgr: return jsonify({'error': '권한 없음'}), 403
    from models import ShareReport
    from sqlalchemy import case as sa_case
    order_prio = sa_case(
        (ShareReport.status == 'pending', 1),
        (ShareReport.status == 'pending_review', 2),
        (ShareReport.status == 'pending_person', 3),
        (ShareReport.status == 'flagged', 4),
        (ShareReport.status == 'rejected', 5),
        else_=10
    )
    reports = ShareReport.query.order_by(order_prio, ShareReport.updated_at.desc(), ShareReport.created_at.desc()).all()
    return jsonify([{
        'id': r.id, 'title': r.title, 'description': r.description,
        'image_path': r.image_path, 'extra_images': r.extra_images or '',
        'drawing_path': r.drawing_path,
        'video_path': r.video_path, 'author_name': r.author_name,
        'user_id': r.user_id, 'address': r.address,
        'town': r.town, 'village': r.village, 'latitude': r.latitude, 'longitude': r.longitude,
        'ai_category': r.ai_category, 'ai_summary': r.ai_summary,
        'is_moderated': r.is_moderated, 'moderation_result': r.moderation_result,
        'status': r.status, 'ai_danger_alert': r.ai_danger_alert,
        'auto_sent': bool(getattr(r, 'auto_sent', False)),
        'moderation_reason': r.moderation_reason or '',
        'created_at': r.created_at.isoformat() if r.created_at else None,
    } for r in reports])

@admin_bp.route('/api/admin/ai-knowledge')
def api_admin_ai_knowledge():
    if not _page_or_leader('admin_ai_train'): return jsonify({'error': '권한 없음'}), 403
    knowledge = AiKnowledge.query.order_by(AiKnowledge.created_at.desc()).all()
    return jsonify([{
        'id': k.id, 'question': k.question, 'answer': k.answer,
        'created_at': k.created_at.isoformat() if k.created_at else None,
    } for k in knowledge])

@admin_bp.route('/api/admin/news')
def api_admin_news():
    if not _page_or_leader('admin_news'): return jsonify({'error': '권한 없음'}), 403
    tab = request.args.get('tab', 'all')
    page = int(request.args.get('page', 1))
    per_page = 20
    cat = (request.args.get('category') or '').strip()
    src = (request.args.get('source') or '').strip()
    scope = (request.args.get('scope') or '').strip()
    topic = (request.args.get('topic') or '').strip()
    q = NewsArticle.query.filter(NewsArticle.labor_only != True)
    if tab == 'world':
        q = q.filter(NewsArticle.category.in_(['미국','중국','러시아','영국','프랑스','동남아시아','중앙아시아','일본','북유럽','서유럽','남아프리카','북아프리카','동유럽','남유럽','호주','UN','유네스코','중동','캐나다','중남미','세계뉴스','환경뉴스','건강정보','복지정보','농업정보','관광소식']))
    elif tab == 'kr_yp':
        from sqlalchemy import or_ as _or2
        q = q.filter(_or2(
            NewsArticle.category.in_(['양평','경기','정치','경제','사회','교육','환경','노동','복지','의료','문화','대한민국뉴스','양평소식','정책정보','지역소식']),
            NewsArticle.category.like('양평 %'),
            NewsArticle.category.like('그외 %'),
            NewsArticle.category.like('전체 %'),
        ))
    from sqlalchemy import func as _f2
    cats = [c for (c,) in q.with_entities(NewsArticle.category).distinct().order_by(NewsArticle.category).all()]
    scopes = sorted({c.split(' ', 1)[0] for c in cats if ' ' in c})
    from services.labor_news_collector import TOPIC_ORDER as _TOPIC_ORDER
    topics = list(_TOPIC_ORDER)
    sources = [x for (x,) in q.with_entities(NewsArticle.source_name).distinct().order_by(NewsArticle.source_name).all() if x]
    if tab == 'kr_yp':
        if scope:
            q = q.filter(NewsArticle.category.like(scope + ' %'))
        if topic:
            q = q.filter(NewsArticle.category.like('% ' + topic))
    if cat:
        q = q.filter(NewsArticle.category == cat)
    if src:
        q = q.filter(NewsArticle.source_name == src)
    total = q.count()
    from sqlalchemy import func as _f, case as _case
    _eff = _f.coalesce(NewsArticle.published_at, NewsArticle.created_at)
    _no_pub = _case((NewsArticle.published_at.is_(None), 1), else_=0)
    # 발행일 있는 기사 먼저(날짜 최신) → 없으면 맨 뒤(수집일 기준) → 같은 날짜면 출처순
    items = q.order_by(
        _no_pub.asc(),
        _f.date(_eff).desc(),
        NewsArticle.source_name.asc(),
        _eff.desc(),
        NewsArticle.id.desc(),
    ).offset((page-1)*per_page).limit(per_page).all()
    world_cats = {'미국','중국','러시아','영국','프랑스','동남아시아','중앙아시아','일본','북유럽','서유럽','남아프리카','북아프리카','동유럽','남유럽','호주','UN','유네스코','중동','캐나다','중남미','세계뉴스','환경뉴스','건강정보','복지정보','농업정보','관광소식'}
    kr_yp_cats = {'양평','경기','정치','경제','사회','교육','환경','노동','복지','의료','문화','대한민국뉴스','양평소식','정책정보','지역소식'}
    def _approval(a):
        if tab == 'world':
            return a.world_ai_approved, a.world_admin_approved
        if tab == 'kr_yp':
            return a.kr_yp_ai_approved, a.kr_yp_admin_approved
        if a.category in world_cats:
            return a.world_ai_approved, a.world_admin_approved
        if a.category in kr_yp_cats or (a.category or '').startswith(('양평 ', '그외 ', '전체 ')):
            return a.kr_yp_ai_approved, a.kr_yp_admin_approved
        return a.is_selected, a.is_selected
    return jsonify({'items': [{
        'id': a.id, 'title': a.title, 'summary': (a.summary or '')[:200],
        'category': a.category, 'ai_reason': a.ai_reason,
        'source_url': a.source_url, 'ai_generated': a.is_ai_generated,
        'created_at': a.created_at.isoformat() if a.created_at else None,
        'published_at': a.published_at.isoformat() if a.published_at else None,
        'ai_approved': _approval(a)[0],
        'admin_approved': _approval(a)[1],
        'is_selected': getattr(a, 'is_selected', False),
        'ai_score': a.ai_score or 0,
        'source_name': a.source_name or '',
    } for a in items], 'total_pages': max(1, (total + per_page - 1) // per_page), 'categories': cats, 'category': cat, 'scopes': scopes, 'topics': topics, 'sources': sources, 'source': src})

@admin_bp.route('/api/admin/pending-letters')
def api_admin_pending_letters():
    if not (_page_or_leader('admin_proposals') or _page_or_leader('all_proposals')): return jsonify({'error': '권한 없음'}), 403
    from models import Message
    pending = Message.query.filter_by(is_pending=True).order_by(Message.created_at.desc()).all()
    return jsonify([{
        'id': m.id, 'subject': m.subject, 'content': m.content,
        'sender_name': m.sender_name, 'sender_id': m.sender_id,
        'receiver_id': m.receiver_id,
        'created_at': m.created_at.isoformat() if m.created_at else None,
    } for m in pending])

@admin_bp.route('/admin/postgresql')
def admin_postgresql():
    if session.get('role') != 'leader':
        return "권한 없음", 403
    from sqlalchemy import inspect, text
    insp = inspect(db.engine)
    tables = []
    for t in sorted(insp.get_table_names()):
        try:
            cnt = db.session.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar()
        except:
            cnt = 0
        tables.append({'name': t, 'rows': cnt})
    return _serve_spa()
@admin_bp.route('/admin')
def admin():
    if _is_admin_or_leader() or _has_managed_page('admin_proposals') or _has_managed_page('all_proposals'):
        return _serve_spa()
    return "권한 없음", 403

@admin_bp.route('/admin/mailbox')
def admin_mailbox():
    if not _is_admin_or_leader():
        return "권한 없음", 403
    return MAILBOX_HTML


@admin_bp.route('/api/admin/mailbox')
def api_admin_mailbox():
    if not _is_admin_or_leader():
        return jsonify({'error': '권한 없음'}), 403
    to = (request.args.get('to') or '').strip()
    status = (request.args.get('status') or '').strip()
    try:
        limit = min(200, max(1, int(request.args.get('limit', 100))))
    except (TypeError, ValueError):
        limit = 100
    q = EmailLog.query
    if to:
        q = q.filter(EmailLog.to_addr.ilike('%' + to + '%'))
    if status:
        q = q.filter(EmailLog.status == status)
    rows = q.order_by(EmailLog.id.desc()).limit(limit).all()
    return jsonify([{
        'id': r.id, 'to': r.to_addr, 'subject': r.subject,
        'status': r.status,
        'created_at': r.created_at.isoformat() if r.created_at else None,
    } for r in rows])


@admin_bp.route('/api/admin/mailbox/<int:log_id>')
def api_admin_mailbox_detail(log_id):
    if not _is_admin_or_leader():
        return jsonify({'error': '권한 없음'}), 403
    r = EmailLog.query.get_or_404(log_id)
    return jsonify({
        'id': r.id, 'to': r.to_addr, 'subject': r.subject,
        'body': r.body or '', 'status': r.status, 'error': r.error or '',
        'created_at': r.created_at.isoformat() if r.created_at else None,
    })



# ---- 관리자 메일함: POP3 수신 / 발송 / 삭제 / 보관 / 알림 ----

def _mail_keywords():
    raw = current_app.config.get('MAIL_ADMIN_KEYWORDS') or ''
    return [k.strip() for k in raw.split(',') if k.strip()]


@admin_bp.route('/api/admin/inbox')
def api_admin_inbox():
    if not _is_admin_or_leader():
        return jsonify({'error': '권한 없음'}), 403
    try:
        limit = int(request.args.get('limit', 30))
    except (TypeError, ValueError):
        limit = 30
    limit = max(1, min(100, limit))
    try:
        rows = mailbox_pop3.list_inbox(limit)
    except Exception as exc:  # noqa: BLE001
        return jsonify({'error': str(exc)[:200]}), 500
    uids = [r['uid'] for r in rows]
    seen_map = {}
    if uids:
        seen_map = {m.uid: m for m in MailSeen.query.filter(MailSeen.uid.in_(uids)).all()}
    kw = _mail_keywords()
    for r in rows:
        m = seen_map.get(r['uid'])
        r['priority'] = bool(m.priority) if m else mailbox_pop3.classify_priority(
            r.get('from_addr'), r.get('subject'), kw)
        r['seen'] = bool(m.seen) if m else False
        r['ai_verdict'] = (m.ai_verdict or '') if m else ''
        r['ai_score'] = int(m.ai_score or 0) if m else 0
        r['ai_reason'] = (m.ai_reason or '') if m else ''
    return jsonify(rows)


@admin_bp.route('/api/admin/inbox/detail')
def api_admin_inbox_detail():
    if not _is_admin_or_leader():
        return jsonify({'error': '권한 없음'}), 403
    uid = (request.args.get('uid') or '').strip()
    if not uid:
        return jsonify({'error': 'uid 필요'}), 400
    try:
        d = mailbox_pop3.fetch_by_uid(uid)
    except Exception as exc:  # noqa: BLE001
        return jsonify({'error': str(exc)[:200]}), 500
    if not d:
        return jsonify({'error': '메일을 찾을 수 없습니다.'}), 404
    d['suggested_lang'] = _guess_reply_lang(d.get('from_addr'), d.get('body_text'))
    kw = _mail_keywords()
    priority = mailbox_pop3.classify_priority(d.get('from_addr'), d.get('subject'), kw)
    row = MailSeen.query.filter_by(uid=uid).first()
    if row:
        row.seen = True
        row.priority = bool(row.priority or priority)
    else:
        row = MailSeen(uid=uid, from_addr=d.get('from_addr'),
                       subject=d.get('subject'), received_at=d.get('date'),
                       priority=priority, seen=True)
        db.session.add(row)
    db.session.commit()
    d['priority'] = bool(row.priority)
    d['ai_verdict'] = row.ai_verdict or ''
    d['ai_score'] = int(row.ai_score or 0)
    d['ai_reason'] = row.ai_reason or ''
    return jsonify(d)


@admin_bp.route('/api/admin/inbox/ai-scan', methods=['POST'])
def api_admin_inbox_ai_scan():
    """수신함의 아직 판별되지 않은 메일을 AI+규칙으로 가볍게 점검 (자동 삭제 없음)"""
    if not _is_admin_or_leader():
        return jsonify({'error': '권한 없음'}), 403
    from datetime import datetime as _dt
    data = request.get_json(silent=True) or {}
    force = bool(data.get('force'))
    try:
        rows = mailbox_pop3.list_inbox(50)
    except Exception as exc:  # noqa: BLE001
        return jsonify({'error': str(exc)[:200]}), 500
    try:
        from services.mail_phishing import analyze_detail, result_reason
    except Exception as exc:  # noqa: BLE001
        return jsonify({'error': f'AI 피싱 분석 모듈 오류: {str(exc)[:160]}'}), 500
    kw = _mail_keywords()
    scanned = phishing = suspicious = safe = 0
    results = []
    for r in rows:
        if scanned >= 20:
            break
        uid = r.get('uid') or ''
        if not uid:
            continue
        row = MailSeen.query.filter_by(uid=uid).first()
        if row and row.ai_verdict and not force:
            continue
        if not row:
            row = MailSeen(
                uid=uid, from_addr=r.get('from_addr'), subject=r.get('subject'),
                received_at=r.get('date'),
                priority=mailbox_pop3.classify_priority(r.get('from_addr'), r.get('subject'), kw),
                seen=True,
            )
            db.session.add(row)
        try:
            d = mailbox_pop3.fetch_by_uid(uid)
            if not d:
                continue
            res = analyze_detail(d)
            row.ai_verdict = res.get('verdict') or ''
            row.ai_score = int(res.get('score') or 0)
            row.ai_reason = result_reason(res)
            row.ai_checked_at = _dt.now()
            db.session.commit()
            scanned += 1
            v = row.ai_verdict
            if v == 'phishing':
                phishing += 1
            elif v == 'suspicious':
                suspicious += 1
            else:
                safe += 1
            results.append({
                'uid': uid, 'subject': d.get('subject') or '',
                'from_addr': d.get('from_addr') or '',
                'verdict': v, 'score': int(row.ai_score or 0),
                'reason': (row.ai_reason or '')[:300],
            })
        except Exception as exc:  # noqa: BLE001
            db.session.rollback()
            print(f'[MAIL-AI-SCAN] {uid}: {exc}')
    return jsonify({
        'ok': True, 'scanned': scanned, 'phishing': phishing,
        'suspicious': suspicious, 'safe': safe, 'results': results,
    })


@admin_bp.route('/api/admin/inbox/delete', methods=['POST'])
def api_admin_inbox_delete():
    if not _is_admin_or_leader():
        return jsonify({'error': '권한 없음'}), 403
    uid = (request.get_json(silent=True) or {}).get('uid', '').strip()
    if not uid:
        return jsonify({'error': 'uid 필요'}), 400
    try:
        d = mailbox_pop3.fetch_by_uid(uid)
    except Exception as exc:  # noqa: BLE001
        return jsonify({'error': str(exc)[:200]}), 500
    if not d:
        return jsonify({'error': '메일을 찾을 수 없습니다.'}), 404
    arch = MailArchive(
        uid=uid, kind='deleted', from_addr=d.get('from_addr'),
        to_addr=d.get('to_addr') or 'admin@unocum.kr',
        subject=d.get('subject'), received_at=d.get('date'),
        body_text=d.get('body_text'), body_html=d.get('body_html'),
        message_id=d.get('message_id'), deleted_by=session.get('user_id'),
    )
    db.session.add(arch)
    db.session.commit()
    try:
        ok = mailbox_pop3.delete_by_uid(uid)
    except Exception as exc:  # noqa: BLE001
        return jsonify({'error': str(exc)[:200], 'archive_id': arch.id}), 500
    return jsonify({'ok': ok, 'archive_id': arch.id})


@admin_bp.route('/api/admin/inbox/send', methods=['POST'])
def api_admin_inbox_send():
    if not _is_admin_or_leader():
        return jsonify({'error': '권한 없음'}), 403
    uid = session.get('user_id')
    now = time.time()
    times = [t for t in _MAIL_SEND_TIMES[uid] if now - t < 3600]
    if len(times) >= 30:
        return jsonify({'error': '발송 한도(시간당 30통)를 초과했습니다.'}), 429
    data = request.get_json(silent=True) or {}
    to = data.get('to') or ''
    cc = data.get('cc') or ''
    subject = data.get('subject') or ''
    body = data.get('body') or ''
    if not to or not subject:
        return jsonify({'error': '받는 사람과 제목이 필요합니다.'}), 400
    translate_to = str(data.get('translate_to') or '').strip()
    translated_code = ''
    if translate_to:
        if translate_to not in _MAIL_LANG_NAMES:
            return jsonify({'error': '지원하지 않는 번역 언어입니다.'}), 400
        if translate_to != 'ko':
            if len(body or '') > 12000:
                return jsonify({'error': '답장이 너무 깁니다. 12,000자 이하로 작성해 주세요.'}), 400
            sep = '\n\n--- 원문 ---\n'
            quote_suffix = ''
            reply_text = body
            if sep in body:
                reply_text, quoted = body.split(sep, 1)
                quote_suffix = sep + quoted
            if not (reply_text or '').strip():
                return jsonify({'error': '번역할 답장 본문을 입력해 주세요.'}), 400
            tr_times = [t for t in _MAIL_TRANSLATE_TIMES[uid] if now - t < 3600]
            if len(tr_times) >= 60:
                return jsonify({'error': '번역 한도(시간당 60회)를 초과했습니다.'}), 429
            m = re.match(r'^((?:re|답장)\s*:\s*)', subject, re.IGNORECASE)
            prefix = m.group(1) if m else ''
            subj_core = subject[m.end():] if m else subject
            try:
                (trans_subject, trans_body), cached = _translate_reply_fields(
                    translate_to, subj_core, reply_text)
            except Exception as exc:  # noqa: BLE001
                return jsonify({'error': '번역 실패로 발송하지 않았습니다: ' + str(exc)[:160]}), 502
            if not cached:
                _MAIL_TRANSLATE_TIMES[uid] = tr_times + [now]
            if subj_core.strip() and trans_subject:
                subject = (prefix + trans_subject).strip()
            body = (
                trans_body.strip()
                + '\n\n' + ('-' * 40)
                + '\n[한국어 원문 / Original Korean]\n'
                + reply_text.strip()
                + quote_suffix
            )
            translated_code = translate_to
    try:
        ok, err = mailbox_pop3.send_mail(
            to, subject, body, cc=cc,
            in_reply_to=data.get('in_reply_to'),
            references=data.get('references'),
        )
    except Exception as exc:  # noqa: BLE001
        return jsonify({'error': str(exc)[:200]}), 500
    if not ok:
        return jsonify({'error': err or '발송 실패'}), 400
    _MAIL_SEND_TIMES[uid] = times + [now]
    out = {'ok': True}
    if translated_code:
        out.update({
            'translated': translated_code,
            'translated_name': _MAIL_LANG_NAMES.get(translated_code, translated_code),
            'subject': subject,
        })
    return jsonify(out)


@admin_bp.route('/api/admin/inbox/bulk', methods=['POST'])
def api_admin_inbox_bulk():
    if not _is_admin_or_leader():
        return jsonify({'error': '권한 없음'}), 403
    data = request.get_json(silent=True) or {}
    action = (data.get('action') or '').strip()
    uids = data.get('uids') or []
    if action not in ('delete', 'important'):
        return jsonify({'error': 'action은 delete 또는 important'}), 400
    if not isinstance(uids, list) or not uids:
        return jsonify({'error': '선택된 메일이 없습니다.'}), 400
    if len(uids) > 50:
        return jsonify({'error': '한 번에 50통까지 가능합니다.'}), 400
    try:
        items = mailbox_pop3.fetch_and_delete(uids)
    except Exception as exc:  # noqa: BLE001
        return jsonify({'error': str(exc)[:200]}), 500
    kind = 'important' if action == 'important' else 'deleted'
    archived = 0
    deleted = 0
    for d in items:
        db.session.add(MailArchive(
            uid=d.get('uid'), kind=kind, from_addr=d.get('from_addr'),
            to_addr=d.get('to_addr') or 'admin@unocum.kr',
            subject=d.get('subject'), received_at=d.get('date'),
            body_text=d.get('body_text'), body_html=d.get('body_html'),
            message_id=d.get('message_id'), deleted_by=session.get('user_id'),
        ))
        archived += 1
        if d.get('_deleted'):
            deleted += 1
    db.session.commit()
    return jsonify({'ok': True, 'archived': archived, 'deleted': deleted,
                    'kind': kind})


@admin_bp.route('/api/admin/inbox/translate', methods=['POST'])
def api_admin_inbox_translate():
    if not _is_admin_or_leader():
        return jsonify({'error': '권한 없음'}), 403
    uid = session.get('user_id')
    now = time.time()
    times = [t for t in _MAIL_TRANSLATE_TIMES[uid] if now - t < 3600]
    if len(times) >= 60:
        return jsonify({'error': '번역 한도(시간당 60회)를 초과했습니다.'}), 429
    data = request.get_json(silent=True) or {}
    text = (data.get('text') or '').strip()
    target = (data.get('target') or 'ko').strip()
    if not text:
        return jsonify({'error': '번역할 내용이 없습니다.'}), 400
    text = text[:10000]
    names = _MAIL_LANG_NAMES
    if target not in names:
        target = 'ko'
    key = (target, hashlib.md5(text.encode('utf-8')).hexdigest())
    cached = _TRANSLATE_CACHE.get(key)
    if cached and now - cached[0] < 600:
        return jsonify({'ok': True, 'target': target, 'text': cached[1], 'cached': True})
    system = ('당신은 전문 번역가입니다. 원문의 의미를 정확히 전달하고, '
              '링크·이메일 주소·숫자·고유명사는 그대로 유지하세요. '
              '번역문만 출력하고 설명·인사말·머리말은 붙이지 마세요.')
    prompt = f"다음 텍스트를 {names[target]}로 자연스럽게 번역하세요.\n\n{text}"
    try:
        from services.ai_service import call_motif
        out = call_motif(prompt, system=system, timeout=60, feature='mail_translate')
    except Exception as exc:  # noqa: BLE001
        return jsonify({'error': str(exc)[:200]}), 500
    if not out:
        return jsonify({'error': '번역 결과가 없습니다. (AI 키/한도 확인)'}), 500
    if len(_TRANSLATE_CACHE) > 200:
        _TRANSLATE_CACHE.clear()
    _TRANSLATE_CACHE[key] = (now, out)
    _MAIL_TRANSLATE_TIMES[uid] = times + [now]
    return jsonify({'ok': True, 'target': target, 'text': out})


@admin_bp.route('/api/admin/inbox/archive')
def api_admin_inbox_archive():
    if not _is_admin_or_leader():
        return jsonify({'error': '권한 없음'}), 403
    kind = (request.args.get('kind') or '').strip()
    q = MailArchive.query
    if kind in ('deleted', 'important'):
        q = q.filter(MailArchive.kind == kind)
    rows = q.order_by(MailArchive.id.desc()).limit(100).all()
    return jsonify([{
        'id': r.id, 'uid': r.uid, 'kind': r.kind or 'deleted',
        'from_addr': r.from_addr,
        'to_addr': r.to_addr, 'subject': r.subject, 'received_at': r.received_at,
        'deleted_at': r.deleted_at.isoformat() if r.deleted_at else None,
    } for r in rows])


@admin_bp.route('/api/admin/inbox/archive/<int:archive_id>')
def api_admin_inbox_archive_detail(archive_id):
    if not _is_admin_or_leader():
        return jsonify({'error': '권한 없음'}), 403
    r = MailArchive.query.get_or_404(archive_id)
    return jsonify({
        'id': r.id, 'uid': r.uid, 'kind': r.kind or 'deleted',
        'from_addr': r.from_addr, 'to_addr': r.to_addr,
        'subject': r.subject, 'received_at': r.received_at,
        'body_text': r.body_text or '', 'body_html': r.body_html or '',
        'deleted_at': r.deleted_at.isoformat() if r.deleted_at else None,
    })


@admin_bp.route('/api/admin/inbox/seen', methods=['POST'])
def api_admin_inbox_seen():
    if not _is_admin_or_leader():
        return jsonify({'error': '권한 없음'}), 403
    uids = (request.get_json(silent=True) or {}).get('uids') or []
    if uids:
        MailSeen.query.filter(MailSeen.uid.in_(uids)).update(
            {MailSeen.seen: True}, synchronize_session=False)
        db.session.commit()
    return jsonify({'ok': True})


@admin_bp.route('/api/admin/inbox/status')
def api_admin_inbox_status():
    if not _is_admin_or_leader():
        return jsonify({'error': '권한 없음'}), 403
    unseen = MailSeen.query.filter(MailSeen.seen == False).count()  # noqa: E712
    priority = MailSeen.query.filter(
        MailSeen.seen == False, MailSeen.priority == True).count()  # noqa: E712
    return jsonify({'unseen': unseen, 'priority': priority})


@admin_bp.route('/api/admin/push/pubkey')
def api_admin_push_pubkey():
    if not _is_admin_or_leader():
        return jsonify({'error': '권한 없음'}), 403
    return jsonify({'publicKey': current_app.config.get('VAPID_PUBLIC_KEY') or ''})


@admin_bp.route('/api/admin/push/subscribe', methods=['POST'])
def api_admin_push_subscribe():
    uid = session.get('user_id')
    if not uid or not _is_admin_or_leader():
        return jsonify({'error': '권한 없음'}), 403
    data = request.get_json(silent=True) or {}
    keys = data.get('keys') or {}
    endpoint = data.get('endpoint')
    p256dh = keys.get('p256dh') or data.get('p256dh')
    auth = keys.get('auth') or data.get('auth')
    if not (endpoint and p256dh and auth):
        return jsonify({'error': 'invalid subscription'}), 400
    sub = PushSubscription.query.filter_by(user_id=uid, endpoint=endpoint).first()
    if not sub:
        sub = PushSubscription(user_id=uid, endpoint=endpoint, p256dh=p256dh, auth=auth)
        db.session.add(sub)
    else:
        sub.p256dh = p256dh
        sub.auth = auth
    db.session.commit()
    return jsonify({'ok': True})


MAILBOX_HTML = r"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>관리자 메일함 - 함께사는양평</title>
<style>
body{margin:0;font-family:-apple-system,'Malgun Gothic',sans-serif;background:#eef2f7;color:#111827;font-size:14px}
header{background:#12406b;color:#fff;padding:14px 22px;display:flex;align-items:center;gap:12px}
header h1{margin:0;font-size:18px}.sp{flex:1}header a{color:#cfe4ff;text-decoration:none;font-size:13px}
#badge{background:#e11d48;color:#fff;border-radius:12px;padding:2px 9px;font-size:12px;display:none}
main{max-width:1180px;margin:0 auto;padding:18px}
section{background:#fff;border:1px solid #dbe3ee;border-radius:12px;padding:14px;margin-bottom:14px}
.tabs{display:flex;gap:6px;margin-bottom:12px}
.tabs button{background:#f4f7fb;border:1px solid #dbe3ee;border-radius:9px;padding:8px 14px;font-weight:700;cursor:pointer;font-family:inherit}
.tabs button.on{background:#1f6feb;color:#fff;border-color:#1f6feb}
.bar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
input,textarea{padding:7px 10px;border:1px solid #dbe3ee;border-radius:8px;font-size:13px;font-family:inherit}
button{background:#1f6feb;color:#fff;border:0;border-radius:8px;padding:8px 14px;font-weight:700;cursor:pointer;font-family:inherit;font-size:13px}
button.danger{background:#c0261a}button.ghost{background:#f4f7fb;color:#111827;border:1px solid #dbe3ee}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{border-bottom:1px solid #eef1f5;padding:7px 9px;text-align:left;vertical-align:top}
th{background:#f4f7fb}
tr.row{cursor:pointer}tr.row:hover{background:#f7f9fc}
tr.unseen td{font-weight:700}
.badge{padding:2px 8px;border-radius:10px;font-size:11px;font-weight:700}
.sent{background:#e7f7ee;color:#0f7a3d}.failed{background:#fdecea;color:#c0261a}.dev,.not_configured{background:#eef1f5;color:#5b6472}
.pr{background:#fff1e6;color:#b45309}
.phishing{background:#fdecea;color:#c0261a}
.muted{color:#5b6472;font-size:12px}
.hidden{display:none}
#detailBody{white-space:pre-wrap;background:#f7f9fc;border:1px solid #eef1f5;border-radius:10px;padding:12px;max-height:52vh;overflow:auto;font-size:13px;margin-top:10px}
#detailSubject{margin:8px 0 0}
.actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
tr.inline-detail td{background:#f7f9fc;padding:14px;border-bottom:2px solid #dbe3ee}
.inline-detail .dhead{font-size:12px;color:#5b6472}
.inline-detail .dsub{font-weight:700;margin:6px 0}
.inline-detail pre{white-space:pre-wrap;background:#fff;border:1px solid #eef1f5;border-radius:8px;padding:10px;max-height:40vh;overflow:auto;font-size:13px;margin:8px 0;font-family:inherit}
.transbox{margin:8px 0;border:1px solid #dbe3ee;border-radius:8px;padding:8px;background:#fffbea}
.transbox pre{max-height:32vh;background:#fff;margin:6px 0 0}
select.trsel{padding:6px 8px;border:1px solid #dbe3ee;border-radius:8px;font-size:12px;margin-right:4px;font-family:inherit}
.form{display:grid;gap:8px}.form label{display:grid;grid-template-columns:70px 1fr;align-items:center;gap:8px;font-size:13px}
.form textarea{margin-top:4px}
#sendStatus,#pushStatus{font-size:12px}
.selcol{width:34px;text-align:center}
button:disabled{opacity:.5;cursor:not-allowed}
</style></head><body>
<header><h1>관리자 메일함</h1><span id="badge"></span><span class="sp"></span><a href="/admin">← 관리자로</a></header>
<main>
  <div class="tabs">
    <button data-tab="inbox" class="on" onclick="showTab('inbox')">수신함</button>
    <button data-tab="important" onclick="showTab('important')">중요보관함</button>
    <button data-tab="sent" onclick="showTab('sent')">보낸 로그</button>
    <button data-tab="archive" onclick="showTab('archive')">보관함</button>
  </div>

  <section id="tab-inbox">
    <div class="bar">
      <button class="ghost" onclick="loadInbox()">새로고침</button>
      <button onclick="openCompose()">새 메일</button>
      <button class="ghost" onclick="enablePush()">알림 켜기</button>
      <span id="pushStatus" class="muted"></span>
      <button class="ghost" onclick="runAiPhishingScan()">🤖 AI 피싱 점검</button>
      <span id="aiScanStatus" class="muted"></span>
      <span class="sp"></span>
      <span id="inboxMeta" class="muted"></span>
    </div>
    <div class="bar" style="margin-top:-4px">
      <span id="selInfo" class="muted">선택 0통</span>
      <button class="ghost" onclick="selectAll(true)">전체 선택</button>
      <button class="ghost" onclick="selectAll(false)">선택 해제</button>
      <button class="danger" id="bulkDel" onclick="bulkAction('delete')" disabled>선택 삭제</button>
      <button id="bulkImp" onclick="bulkAction('important')" disabled>선택 중요보관</button>
      <label class="muted" style="margin-left:auto;display:flex;gap:5px;align-items:center">
        <input type="checkbox" id="hideBounce" checked onchange="loadInbox()"> 배달실패 숨기기
      </label>
      <label class="muted" style="display:flex;gap:5px;align-items:center">
        <input type="checkbox" id="hidePhishing" checked onchange="loadInbox()"> 피싱 의심 숨기기
      </label>
    </div>
    <table><thead><tr><th class="selcol"><input type="checkbox" id="selAll" onclick="selectAll(this.checked)"></th><th>시간</th><th>보낸사람</th><th>제목</th><th>크기</th><th>작업</th></tr></thead><tbody id="inboxRows"></tbody></table>
  </section>

  <section id="tab-sent" class="hidden">
    <div class="bar"><input id="sentTo" value="admin@unocum.kr" style="width:220px"><button class="ghost" onclick="loadSent()">조회</button></div>
    <table><thead><tr><th>시간</th><th>받는 사람</th><th>제목</th><th>상태</th></tr></thead><tbody id="sentRows"></tbody></table>
    <div id="sentDetail" class="hidden"><div id="sentMeta" class="muted"></div><div id="sentBody" class="muted" style="white-space:pre-wrap;margin-top:8px"></div></div>
  </section>

  <section id="tab-important" class="hidden">
    <table><thead><tr><th>보관시각</th><th>보낸사람</th><th>제목</th></tr></thead><tbody id="importantRows"></tbody></table>
    <div id="importantDetail" class="hidden"><h3 id="importantSubject"></h3><div id="importantMeta" class="muted"></div><div id="importantBody" style="white-space:pre-wrap;background:#f7f9fc;border:1px solid #eef1f5;border-radius:10px;padding:12px;margin-top:8px;max-height:50vh;overflow:auto;font-size:13px"></div></div>
  </section>

  <section id="tab-archive" class="hidden">
    <table><thead><tr><th>삭제시각</th><th>보낸사람</th><th>제목</th></tr></thead><tbody id="archiveRows"></tbody></table>
    <div id="archiveDetail" class="hidden"><h3 id="archiveSubject"></h3><div id="archiveMeta" class="muted"></div><div id="archiveBody" style="white-space:pre-wrap;background:#f7f9fc;border:1px solid #eef1f5;border-radius:10px;padding:12px;margin-top:8px;max-height:50vh;overflow:auto;font-size:13px"></div></div>
  </section>


  <section id="composeBox" class="hidden">
    <h3 id="composeTitle">새 메일</h3>
    <div class="form">
      <label>받는 사람 <input id="cTo" placeholder="name@example.com"></label>
      <label>참조 <input id="cCc" placeholder="(선택)"></label>
      <label>제목 <input id="cSubject"></label>
      <div id="cTransRow" class="actions hidden" style="margin-top:0;align-items:center">
        <label style="display:flex;gap:6px;align-items:center;font-size:13px;margin:0">
          <input type="checkbox" id="cTransOn" checked onchange="updateTransHint()"> 상대 언어로 번역해 함께 보내기
        </label>
        <select id="cTransLang" class="trsel" onchange="updateTransHint()"></select>
        <span id="cTransHint" class="muted"></span>
      </div>
      <textarea id="cBody" rows="12" placeholder="본문"></textarea>
      <div class="actions">
        <button onclick="sendMail()">보내기</button>
        <button class="ghost" onclick="closeCompose()">취소</button>
        <span id="sendStatus"></span>
      </div>
    </div>
  </section>
</main>
<script>
function esc(s){const d=document.createElement('div');d.textContent=s==null?'':String(s);return d.innerHTML;}
function q(sel){return document.querySelector(sel);}
let INBOX=[], DETAIL=null, REPLY=null, TAB='inbox';
function showTab(name){
  TAB=name;
  document.querySelectorAll('.tabs button').forEach(b=>b.classList.toggle('on',b.dataset.tab===name));
  document.querySelectorAll('#tab-inbox,#tab-important,#tab-sent,#tab-archive').forEach(x=>x.classList.add('hidden'));
  q('#tab-'+name).classList.remove('hidden');
  if(name==='sent')loadSent();
  if(name==='archive')loadArchive();
  if(name==='important')loadImportant();
}
function fmtDate(s){return (s||'').replace('T',' ').slice(0,19);}
function fmtSize(n){return n?(Math.round(n/1024)+'KB'):'';}
async function loadInbox(){
  const meta=q('#inboxMeta'); if(meta)meta.textContent='불러오는 중…';
  try{
    const r=await fetch('/api/admin/inbox?limit=50');
    const all=await r.json();
    if(!Array.isArray(all)){q('#inboxRows').innerHTML='<tr><td colspan="6" class="muted">'+esc(all.error||'오류')+'</td></tr>';return;}
    const hideBounce=q('#hideBounce')?q('#hideBounce').checked:true;
    let rows=hideBounce?all.filter(x=>!isBounce(x)):all;
    const hidden=all.length-rows.length;
    const hidePhish=q('#hidePhishing')?q('#hidePhishing').checked:true;
    const phishCount=rows.filter(x=>x.ai_verdict==='phishing').length;
    if(hidePhish) rows=rows.filter(x=>x.ai_verdict!=='phishing');
    INBOX=rows;
    closeDetail();
    const tb=q('#inboxRows'); tb.innerHTML='';
    if(!rows.length){tb.innerHTML='<tr><td colspan="6" class="muted">메일이 없습니다.</td></tr>';}
    rows.forEach(x=>{
      const tr=document.createElement('tr');
      tr.dataset.uid=x.uid;
      tr.className='row'+(x.seen?'':' unseen');
      const phishBadge=x.ai_verdict==='phishing'?'<span class="badge phishing">🚨 피싱 의심</span> ':(
        x.ai_verdict==='suspicious'?'<span class="badge pr">⚠️ 피싱 주의</span> ':'');
      tr.innerHTML='<td class="selcol"><input type="checkbox" class="rowchk" data-uid="'+esc(x.uid)+'" onclick="event.stopPropagation();updateSel()"></td>'
        +'<td>'+esc(fmtDate(x.date))+'</td>'
        +'<td>'+esc(x.from)+'<div class="muted">'+esc(x.from_addr)+'</div></td>'
        +'<td>'+phishBadge+esc(x.subject)+' '+(x.priority?'<span class="badge pr">중요</span>':'')+'</td>'
        +'<td>'+esc(fmtSize(x.size))+'</td>'
        +'<td><button class="ghost" onclick="event.stopPropagation();openDetail(\''+encodeURIComponent(x.uid)+'\')">보기</button> '
        +'<button onclick="event.stopPropagation();replyByUid(\''+encodeURIComponent(x.uid)+'\')">답장</button></td>';
      tr.addEventListener('click',()=>openDetail(encodeURIComponent(x.uid)));
      tb.appendChild(tr);
    });
    const pr=rows.filter(x=>x.priority&&!x.seen).length;
    const hiddenPhish=hidePhish?phishCount:0;
    if(meta)meta.textContent='총 '+all.length+'통'+(hidden?(' · 배달실패 '+hidden+'통 숨김'):'')+(hiddenPhish?(' · 피싱 의심 '+hiddenPhish+'통 숨김'):'')+(pr?(' · 중요 '+pr+'통'):'');
    const sa=q('#selAll'); if(sa)sa.checked=false;
    updateSel();
    loadStatus();
  }catch(e){ if(meta)meta.textContent='오류: '+e; }
}
let OPEN_UID=null;
async function openDetail(uidEnc){
  const uid=decodeURIComponent(uidEnc);
  if(OPEN_UID===uid){ closeDetail(); return; }
  closeDetail();
  OPEN_UID=uid;
  const row=Array.from(document.querySelectorAll('#inboxRows tr[data-uid]'))
    .find(tr=>tr.dataset.uid===uid);
  if(!row) return;
  const tr=document.createElement('tr'); tr.className='inline-detail';
  const td=document.createElement('td'); td.colSpan=6;
  td.innerHTML='<div class="muted">불러오는 중…</div>';
  tr.appendChild(td); row.after(tr);
  try{
    const r=await fetch('/api/admin/inbox/detail?uid='+encodeURIComponent(uid));
    const d=await r.json();
    if(!r.ok){td.textContent=d.error||'메일을 열 수 없습니다.';return;}
    DETAIL=d;
    td.innerHTML='';
    const head=document.createElement('div'); head.className='dhead';
    head.textContent=fmtDate(d.date)+' · '+d.from+' <'+d.from_addr+'> · '+d.to_addr;
    const sub=document.createElement('div'); sub.className='dsub';
    sub.textContent=d.subject||'(제목 없음)';
    const pre=document.createElement('pre');
    pre.textContent=d.body_text||'(본문 없음)';
    const att=document.createElement('div'); att.className='dhead';
    att.textContent=(d.attachments&&d.attachments.length)?('첨부: '+d.attachments.join(', ')):'';
    const note=document.createElement('div'); note.className='dhead';
    note.textContent=isBounce(d)?'※ 배달 실패 알림 메일입니다. 원문 발신자에게 답장하려면 본문의 원문 주소를 확인해 주세요.':'';
    const aiNote=document.createElement('div');
    if(d.ai_verdict==='phishing'||d.ai_verdict==='suspicious'){
      aiNote.className='alert '+(d.ai_verdict==='phishing'?'alert-danger':'alert-warning')+' py-2 px-3 small mb-2';
      const label=d.ai_verdict==='phishing'?'🚨 AI 피싱 의심':'⚠️ AI 피싱 주의';
      aiNote.textContent=label+(d.ai_score?(' ('+d.ai_score+'점)'):'')+(d.ai_reason?(' — '+d.ai_reason):'')
        +(d.ai_verdict==='phishing'?' · 링크·첨부를 열지 말고 정보를 입력하지 마세요.':'');
    }
    const trans=document.createElement('div'); trans.className='transbox hidden';
    const trHead=document.createElement('div'); trHead.className='dhead';
    const trPre=document.createElement('pre');
    trans.append(trHead,trPre);
    const act=document.createElement('div'); act.className='actions';
    const rb=document.createElement('button'); rb.textContent='답장'; rb.onclick=replyCurrent;
    const sb=document.createElement('button'); sb.textContent='편지로 공유'; sb.onclick=shareCurrent;
    const trSel=document.createElement('select'); trSel.className='trsel';
    trSel.innerHTML='<option value="ko">한국어</option><option value="en">English</option><option value="ja">日本語</option><option value="zh">中文</option>';
    const trBtn=document.createElement('button'); trBtn.textContent='번역';
    trBtn.onclick=()=>translateDetail(d,trSel.value,trHead,trPre,trans);
    const db=document.createElement('button'); db.className='danger'; db.textContent='삭제'; db.onclick=deleteCurrent;
    const cb=document.createElement('button'); cb.className='ghost'; cb.textContent='닫기'; cb.onclick=closeDetail;
    act.append(rb,sb,trSel,trBtn,db,cb);
    td.append(head,sub,aiNote,pre,trans,att,note,act);
    row.classList.remove('unseen');
    const it=INBOX.find(x=>x.uid===uid); if(it)it.seen=true;
    loadStatus();
  }catch(e){td.textContent='오류: '+e;}
}
function closeDetail(){
  document.querySelectorAll('tr.inline-detail').forEach(x=>x.remove());
  OPEN_UID=null; DETAIL=null;
}
async function replyByUid(uidEnc){
  const uid=decodeURIComponent(uidEnc);
  const r=await fetch('/api/admin/inbox/detail?uid='+encodeURIComponent(uid));
  const d=await r.json();
  if(!r.ok){alert(d.error||'메일을 열 수 없습니다.');return;}
  openReply(d);
}
function replyCurrent(){ if(DETAIL) openReply(DETAIL); }
async function translateDetail(d,target,head,pre,box){
  const text=(d.body_text||'').trim();
  if(!text){alert('번역할 본문이 없습니다.');return;}
  const names={ko:'한국어',en:'English',ja:'日本語',zh:'中文'};
  box.classList.remove('hidden');
  head.textContent='번역 중…';
  pre.textContent='';
  try{
    const r=await fetch('/api/admin/inbox/translate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:text,target:target})});
    const x=await r.json();
    if(!r.ok){head.textContent='번역 실패';pre.textContent=x.error||'';return;}
    head.textContent='번역 · '+(names[x.target]||target)+(x.cached?' (캐시)':'');
    pre.textContent=x.text||'';
  }catch(e){head.textContent='번역 실패';pre.textContent=String(e);}
}
async function runAiPhishingScan(){
  const st=q('#aiScanStatus');
  if(st) st.textContent='AI 피싱 점검 중…';
  try{
    const r=await fetch('/api/admin/inbox/ai-scan',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({})});
    const d=await r.json();
    if(!r.ok){ if(st) st.textContent='실패: '+(d.error||''); return; }
    if(st) st.textContent='점검 완료: 피싱 의심 '+d.phishing+'통 · 주의 '+d.suspicious+'통'+(d.scanned?(' (신규 '+d.scanned+'통)'):' (새 메일 없음)');
    loadInbox();
  }catch(e){ if(st) st.textContent='오류: '+e; }
}
const REPLY_LANGS={ko:'한국어',en:'English',ja:'日本語',zh:'中文',de:'Deutsch',fr:'Français',es:'Español',pt:'Português',it:'Italiano',ru:'Русский',vi:'Tiếng Việt',th:'ไทย',id:'Bahasa Indonesia',ar:'العربية',tr:'Türkçe',hi:'हिन्दी',mn:'Монгол хэл',nl:'Nederlands',sv:'Svenska',pl:'Polski',uk:'Українська'};
function initReplyLangs(){
  const sel=q('#cTransLang'); if(!sel||sel.options.length) return;
  Object.keys(REPLY_LANGS).forEach(code=>{
    const o=document.createElement('option'); o.value=code; o.textContent=REPLY_LANGS[code]; sel.appendChild(o);
  });
}
function updateTransHint(){
  const sel=q('#cTransLang'), hint=q('#cTransHint'), on=q('#cTransOn');
  if(!sel||!hint||!on) return;
  if(!on.checked){hint.textContent='체크하면 번역문과 한국어 원문을 함께 보냅니다.';return;}
  if(sel.value==='ko'){hint.textContent='한국어는 번역하지 않고 원문만 보냅니다.';return;}
  hint.textContent='번역문('+(REPLY_LANGS[sel.value]||sel.value)+') + 한국어 원문을 함께 보냅니다.';
}
function shareCurrent(){
  if(!DETAIL) return;
  REPLY=null;
  q('#cTransRow').classList.add('hidden');
  q('#composeTitle').textContent='편지로 공유';
  q('#cTo').value='';
  q('#cCc').value='';
  q('#cSubject').value='[공유] '+(DETAIL.subject||'');
  q('#cBody').value='아래 메일을 공유합니다.\n\n'
    +'보낸사람: '+(DETAIL.from||'')+' <'+(DETAIL.from_addr||'')+'>\n'
    +'날짜: '+(DETAIL.date||'')+'\n'
    +'제목: '+(DETAIL.subject||'')+'\n\n---\n'
    +(DETAIL.body_text||'');
  q('#sendStatus').textContent='';
  q('#composeBox').classList.remove('hidden');
  q('#composeBox').scrollIntoView({behavior:'smooth'});
}
function isBounce(x){
  const f=(x.from_addr||'').toLowerCase();
  const s=(x.subject||'').toLowerCase();
  return f.includes('mailer-daemon')||f.includes('postmaster')||f.includes('mail-daemon')
    || s.includes('mail delivery')||s.includes('undelivered mail')
    || s.includes('delivery status')||s.includes('returned to sender');
}
function selectAll(v){
  document.querySelectorAll('#inboxRows .rowchk').forEach(c=>{c.checked=v;});
  const sa=q('#selAll'); if(sa)sa.checked=v;
  updateSel();
}
function selectedUids(){
  return Array.from(document.querySelectorAll('#inboxRows .rowchk:checked')).map(c=>c.dataset.uid);
}
function updateSel(){
  const n=selectedUids().length;
  const info=q('#selInfo'); if(info)info.textContent='선택 '+n+'통';
  const bd=q('#bulkDel'), bi=q('#bulkImp');
  if(bd)bd.disabled=n===0;
  if(bi)bi.disabled=n===0;
}
async function bulkAction(action){
  const uids=selectedUids();
  if(!uids.length){alert('메일을 선택해 주세요.');return;}
  const label=action==='important'?'중요보관함으로 이동':'삭제';
  if(!confirm('선택한 '+uids.length+'통을 '+label+'합니다.\n(로컬 보관 후 서버 메일함에서 삭제됩니다) 계속할까요?'))return;
  try{
    const r=await fetch('/api/admin/inbox/bulk',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:action,uids:uids})});
    const d=await r.json();
    if(!r.ok){alert('실패: '+(d.error||''));return;}
    alert(label+' 완료: 보관 '+d.archived+'통, 서버삭제 '+d.deleted+'통');
    loadInbox();
    if(action==='important')loadImportant(); else loadArchive();
  }catch(e){alert('오류: '+e);}
}
function openReply(d){
  REPLY=d;
  q('#composeTitle').textContent='답장';
  q('#cTo').value=d.from_addr||'';
  q('#cCc').value='';
  q('#cSubject').value='Re: '+(d.subject||'');
  q('#cBody').value='\n\n--- 원문 ---\n'+(d.body_text||'').slice(0,4000);
  initReplyLangs();
  const lang=REPLY_LANGS[d.suggested_lang]?d.suggested_lang:'en';
  q('#cTransLang').value=lang;
  q('#cTransOn').checked=(lang!=='ko');
  q('#cTransRow').classList.remove('hidden');
  updateTransHint();
  q('#sendStatus').textContent='';
  q('#composeBox').classList.remove('hidden');
  q('#composeBox').scrollIntoView({behavior:'smooth'});
}
function openCompose(){
  REPLY=null;
  q('#composeTitle').textContent='새 메일';
  q('#cTo').value='';q('#cCc').value='';q('#cSubject').value='';q('#cBody').value='';
  q('#cTransRow').classList.add('hidden');
  q('#sendStatus').textContent='';
  q('#composeBox').classList.remove('hidden');
  q('#composeBox').scrollIntoView({behavior:'smooth'});
}
function closeCompose(){q('#composeBox').classList.add('hidden');}
async function sendMail(){
  const payload={to:q('#cTo').value.trim(),cc:q('#cCc').value.trim(),subject:q('#cSubject').value.trim(),body:q('#cBody').value};
  const transRow=q('#cTransRow');
  const transOn=transRow&&!transRow.classList.contains('hidden')&&q('#cTransOn').checked;
  const transLang=q('#cTransLang').value;
  if(transOn&&transLang&&transLang!=='ko') payload.translate_to=transLang;
  if(REPLY&&REPLY.message_id){payload.in_reply_to=REPLY.message_id;payload.references=REPLY.message_id;}
  q('#sendStatus').textContent=payload.translate_to?'번역 후 보내는 중…':'보내는 중…';
  try{
    const r=await fetch('/api/admin/inbox/send',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const d=await r.json();
    if(!r.ok){q('#sendStatus').textContent='실패: '+(d.error||'');return;}
    q('#sendStatus').textContent=d.translated?('발송 완료 ('+(d.translated_name||d.translated)+' 번역 + 한국어 원문)'):'발송 완료';
    setTimeout(closeCompose,d.translated?2200:800);
  }catch(e){q('#sendStatus').textContent='실패: '+e;}
}
async function deleteCurrent(){
  if(!DETAIL)return;
  if(!confirm('서버 메일함에서 삭제합니다. 되돌릴 수 없습니다. (삭제 전 로컬 보관함에 보관됩니다) 계속할까요?'))return;
  try{
    const r=await fetch('/api/admin/inbox/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({uid:DETAIL.uid})});
    const d=await r.json();
    if(!r.ok){alert('삭제 실패: '+(d.error||''));return;}
    alert('삭제되었습니다. (보관함 ID '+(d.archive_id||'')+')');
    closeDetail();loadInbox();loadArchive();
  }catch(e){alert('오류: '+e);}
}
async function loadSent(){
  const to=q('#sentTo').value.trim();
  const qs=new URLSearchParams({limit:'100'}); if(to)qs.set('to',to);
  const r=await fetch('/api/admin/mailbox?'+qs.toString());
  const rows=await r.json();
  const tb=q('#sentRows'); tb.innerHTML='';
  if(!Array.isArray(rows)||!rows.length){tb.innerHTML='<tr><td colspan="4" class="muted">기록이 없습니다.</td></tr>';return;}
  rows.forEach(x=>{
    const tr=document.createElement('tr');tr.className='row';
    tr.innerHTML='<td>'+esc(fmtDate(x.created_at))+'</td><td>'+esc(x.to)+'</td><td>'+esc(x.subject)+'</td><td><span class="badge '+esc(x.status)+'">'+esc(x.status)+'</span></td>';
    tr.addEventListener('click',async()=>{
      const r=await fetch('/api/admin/mailbox/'+x.id); const d=await r.json();
      q('#sentMeta').textContent=fmtDate(d.created_at)+' · '+d.to+' · '+d.status+(d.error?(' · '+d.error):'');
      q('#sentBody').textContent='제목: '+(d.subject||'')+'\n\n'+(d.body||'');
      q('#sentDetail').classList.remove('hidden');
    });
    tb.appendChild(tr);
  });
}
async function loadArchive(){
  const r=await fetch('/api/admin/inbox/archive?kind=deleted');
  const rows=await r.json();
  const tb=q('#archiveRows'); tb.innerHTML='';
  if(!Array.isArray(rows)||!rows.length){tb.innerHTML='<tr><td colspan="3" class="muted">보관된 메일이 없습니다.</td></tr>';return;}
  rows.forEach(x=>{
    const tr=document.createElement('tr');tr.className='row';
    tr.innerHTML='<td>'+esc(fmtDate(x.deleted_at))+'</td><td>'+esc(x.from_addr)+'</td><td>'+esc(x.subject)+'</td>';
    tr.addEventListener('click',async()=>{
      const r=await fetch('/api/admin/inbox/archive/'+x.id); const d=await r.json();
      q('#archiveSubject').textContent=d.subject||'(제목 없음)';
      q('#archiveMeta').textContent=fmtDate(d.received_at)+' · '+d.from_addr+' · 삭제 '+fmtDate(d.deleted_at);
      q('#archiveBody').textContent=d.body_text||'(본문 없음)';
      q('#archiveDetail').classList.remove('hidden');
    });
    tb.appendChild(tr);
  });
}
async function loadImportant(){
  const r=await fetch('/api/admin/inbox/archive?kind=important');
  const rows=await r.json();
  const tb=q('#importantRows'); tb.innerHTML='';
  if(!Array.isArray(rows)||!rows.length){tb.innerHTML='<tr><td colspan="3" class="muted">중요보관된 메일이 없습니다.</td></tr>';return;}
  rows.forEach(x=>{
    const tr=document.createElement('tr');tr.className='row';
    tr.innerHTML='<td>'+esc(fmtDate(x.deleted_at))+'</td><td>'+esc(x.from_addr)+'</td><td>'+esc(x.subject)+'</td>';
    tr.addEventListener('click',async()=>{
      const r=await fetch('/api/admin/inbox/archive/'+x.id); const d=await r.json();
      q('#importantSubject').textContent=d.subject||'(제목 없음)';
      q('#importantMeta').textContent=fmtDate(d.received_at)+' · '+d.from_addr+' · 보관 '+fmtDate(d.deleted_at);
      q('#importantBody').textContent=d.body_text||'(본문 없음)';
      q('#importantDetail').classList.remove('hidden');
    });
    tb.appendChild(tr);
  });
}
async function loadStatus(){
  try{
    const r=await fetch('/api/admin/inbox/status'); const d=await r.json();
    const b=q('#badge');
    if(d.unseen>0){b.textContent='새 메일 '+d.unseen;b.style.display='inline-block';}else{b.style.display='none';}
    if(d.priority>0){b.textContent='중요 '+d.priority+' · 새 메일 '+d.unseen;}
  }catch(e){}
}
function urlBase64ToUint8Array(base64String){
  const padding='='.repeat((4-base64String.length%4)%4);
  const base64=(base64String+padding).replace(/-/g,'+').replace(/_/g,'/');
  const raw=atob(base64); const arr=new Uint8Array(raw.length);
  for(let i=0;i<raw.length;i++)arr[i]=raw.charCodeAt(i);
  return arr;
}
async function enablePush(){
  const st=q('#pushStatus'); st.textContent='알림 설정 중…';
  try{
    if(!('serviceWorker' in navigator)||!('PushManager' in window)){st.textContent='이 브라우저는 알림을 지원하지 않습니다.';return;}
    const pk=await (await fetch('/api/admin/push/pubkey')).json();
    if(!pk.publicKey){st.textContent='VAPID 공개키가 설정되지 않았습니다.';return;}
    const reg=await navigator.serviceWorker.register('/sw.js',{scope:'/'});
    let sub=await reg.pushManager.getSubscription();
    if(!sub){sub=await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:urlBase64ToUint8Array(pk.publicKey)});}
    const r=await fetch('/api/admin/push/subscribe',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(sub)});
    st.textContent=r.ok?'알림이 켜졌습니다.':'알림 등록 실패';
  }catch(e){st.textContent='알림 설정 실패: '+e;}
}
(function(){
  const uid=new URLSearchParams(location.search).get('uid');
  loadInbox();loadStatus();
  if(uid)openDetail(encodeURIComponent(uid));
  setInterval(loadStatus,60000);
})();
</script>
</body></html>"""

@admin_bp.route('/api/admin/post/<int:post_id>')
def api_admin_post_detail(post_id):
    if not (_page_or_leader('admin_proposals') or _page_or_leader('all_proposals')): return jsonify({'error': '권한 부족'}), 403
    post = Post.query.get_or_404(post_id)
    import json as _json
    logs = _json.loads(post.ai_debate_log) if post.ai_debate_log else []
    return jsonify({
        'id': post.id, 'title': post.title, 'content': post.content,
        'file_path': post.file_path, 'author_name': post.author_name,
        'category': post.category, 'status': post.status,
        'ai_score': post.ai_score, 'admin_score': post.admin_score,
        'leader_score': post.leader_score, 'member_score': post.member_score,
        'total_score': post.total_score, 'ai_summary': post.ai_summary,
        'ai_reason': post.ai_reason, 'ai_improvement_tip': post.ai_improvement_tip,
        'is_forced_approved': post.is_forced_approved, 'is_finalized': post.is_finalized,
        'created_at': post.created_at.isoformat() if post.created_at else None,
        'debate_logs': logs,
    })

@admin_bp.route('/api/admin/post/<int:post_id>/scores', methods=['POST'])
def api_admin_update_scores(post_id):
    if not (_page_or_leader('admin_proposals') or _page_or_leader('all_proposals')): return jsonify({'error': '권한 부족'}), 403
    post = Post.query.get_or_404(post_id)
    data = request.get_json() or {}
    role = session.get('role')
    if role in ('admin', 'leader'):
        if role == 'admin':
            post.admin_score = max(-10, min(10, int(data.get('admin_score', post.admin_score))))
        elif role == 'leader':
            post.leader_score = max(-10, min(10, int(data.get('leader_score', post.leader_score))))
    else:
        post.admin_score = max(-10, min(10, int(data.get('admin_score', post.admin_score))))
    if 'is_forced_approved' in data:
        post.is_forced_approved = bool(data['is_forced_approved'])
    post.recalc_total()
    if post.admin_score != 0 and post.leader_score != 0 and post.total_score > -50:
        post.is_forced_approved = True
    db.session.commit()
    return jsonify({'status': 'success', 'total_score': post.total_score, 'is_forced_approved': post.is_forced_approved, 'admin_score': post.admin_score, 'leader_score': post.leader_score})

@admin_bp.route('/admin/post/<int:post_id>')
def admin_post_view(post_id):
    if not (_page_or_leader('admin_proposals') or _page_or_leader('all_proposals')): return "권한 부족", 403
    return _serve_spa()

@admin_bp.route('/admin/update_scores/<int:post_id>', methods=['POST'])
def update_scores(post_id):
    if not (_page_or_leader('admin_proposals') or _page_or_leader('all_proposals')): return "권한 부족", 403
    post = Post.query.get_or_404(post_id)
    role = session.get('role')
    if role in ('admin', 'leader'):
        if role == 'admin':
            post.admin_score = int(request.form.get('admin_score', 0))
        elif role == 'leader':
            post.leader_score = int(request.form.get('leader_score', 0))
    else:
        post.admin_score = int(request.form.get('admin_score', 0))
    post.is_forced_approved = 'force_approve' in request.form
    post.recalc_total()
    # 관리자와 책임자가 모두 점수를 주면 자동 공개 (-50점 이하는 제외)
    if post.admin_score != 0 and post.leader_score != 0 and post.total_score > -50:
        post.is_forced_approved = True
    db.session.commit()
    return redirect(url_for('admin_post_view', post_id=post.id))

@admin_bp.route('/admin/debate/<int:post_id>', methods=['POST'])
def admin_debate(post_id):
    if not (_page_or_leader('admin_proposals') or _page_or_leader('all_proposals')): return jsonify({"status": "error", "msg": "권한 부족"}), 403
    post = Post.query.get_or_404(post_id)
    admin_opinion = request.form.get('admin_opinion')
    if not admin_opinion:
        return jsonify({"status": "error", "msg": "의견을 입력하세요"}), 400
    suggested_score = int(request.form.get('suggested_score', post.ai_score))
    try:
        from services.ai_service import call_ai_debate
        res = call_ai_debate(post, admin_opinion, suggested_score)
    except Exception as e:
        return jsonify({"status": "error", "msg": f"AI 응답 오류: {e}"}), 500
    logs = json.loads(post.ai_debate_log) if post.ai_debate_log else []
    logs.append({"time": datetime.now().strftime('%H:%M'), "admin": admin_opinion, "ai": res.get('ai_reply', 'AI 분석 오류')})
    post.ai_debate_log = json.dumps(logs, ensure_ascii=False)
    post.ai_score = res.get('final_ai_score', post.ai_score)
    post.recalc_total()
    db.session.commit()
    return jsonify({"status": "success"})

# --- [지킴이 전용] 이웃 관리 및 고지서 즉시 영구 파기 ---
_URL_RE = re.compile(r'(?:/files/|/static/uploads/)[^\s"\'>]+')


def _resolve_user_file(p):
    """저장된 경로(URL)를 실제 파일 절대경로로 변환 (업로드 루트 내부만)."""
    if not p:
        return None
    p = p.strip()
    if p.startswith('/files/'):
        name = os.path.basename(p)
        private_dir = current_app.config.get('ATTACHMENT_FOLDER')
        if private_dir:
            private_path = os.path.join(private_dir, name)
            if os.path.isfile(private_path):
                return private_path
        return os.path.join(
            current_app.config['UPLOAD_FOLDER'], 'general_files', name)
    if p.startswith('/static/'):
        return os.path.join(current_app.root_path, p.lstrip('/'))
    return None


def _safe_delete_user_file(path):
    if not path:
        return False
    try:
        bases = [os.path.abspath(current_app.config['UPLOAD_FOLDER'])]
        attachment_dir = current_app.config.get('ATTACHMENT_FOLDER')
        if attachment_dir:
            bases.append(os.path.abspath(attachment_dir))
        abs_path = os.path.abspath(path)
        if not any(abs_path == base or abs_path.startswith(base + os.sep) for base in bases):
            current_app.logger.warning('[USER-DELETE] 차단된 경로: %s', path)
            return False
        if os.path.isfile(abs_path):
            from services.nas_storage import archive_and_remove
            return archive_and_remove(abs_path, category='deleted_files')
    except Exception as e:
        current_app.logger.warning('[USER-DELETE] 파일 삭제 실패 %s: %s', path, e)
    return False


def _delete_user_files(uid):
    """회원 삭제 시 해당 회원이 업로드한 실제 파일을 디스크에서도 삭제."""
    paths = set()
    add = lambda p: (_resolve_user_file(p) and paths.add(_resolve_user_file(p)))
    def add_text(t):
        if not t:
            return
        for m in _URL_RE.findall(t):
            add(m)
    for lp in LegalPost.query.filter_by(user_id=uid).all():
        add(lp.file_path); add_text(lp.content); add_text(lp.answer)
    for pp in PsychoPost.query.filter_by(user_id=uid).all():
        add(pp.file_path); add_text(pp.content); add_text(pp.answer)
    for sr in ShareReport.query.filter_by(user_id=uid).all():
        add(sr.image_path); add(sr.drawing_path); add(sr.video_path)
        add_text(sr.extra_images); add_text(sr.content); add_text(sr.description)
    for vb in VillageBroadcast.query.filter_by(sender_id=uid).all():
        add(vb.attachment); add_text(vb.content)
    for msg in Message.query.filter_by(sender_id=uid).all():
        add(msg.attachment); add_text(msg.content)
    for post in Post.query.filter_by(user_id=uid).all():
        add(post.file_path); add_text(post.content)
    for note in Note.query.filter_by(user_id=uid).all():
        add_text(note.content)
    for vp in VillagePage.query.filter_by(created_by=uid).all():
        add_text(vp.content)
    for vpl in VillagePlace.query.filter_by(submitted_by=uid).all():
        add_text(vpl.media)
    for art in NewsArticle.query.filter_by(created_by=uid).all():
        add(art.image_path); add_text(art.content)
    for book in EpubBook.query.filter_by(user_id=uid).all():
        for page in EpubPage.query.filter_by(book_id=book.id).all():
            for media in EpubMedia.query.filter_by(page_id=page.id).all():
                add(media.file_path)
    u = User.query.get(uid)
    if u:
        add(getattr(u, 'bill_image_path', None))
    deleted = 0
    for p in paths:
        if _safe_delete_user_file(p):
            deleted += 1
    current_app.logger.info('[USER-DELETE] uid=%s 파일 %d/%d 삭제 완료', uid, deleted, len(paths))
    return deleted


@admin_bp.route('/admin/users/delete/<int:user_id>', methods=['POST'])
def admin_delete_user(user_id):
    if not _page_or_leader('admin_users'):
        return jsonify({"status":"error","msg":"권한 없음"}), 403
    user = User.query.get_or_404(user_id)
    if user.role == 'admin':
        return jsonify({"status":"error","msg":"관리자는 삭제할 수 없습니다"})
    name = user.email or user.username
    # 회원 소유 실제 파일 먼저 디스크에서 삭제 (DB 레코드 삭제 전에 경로 수집)
    try:
        _delete_user_files(user_id)
    except Exception as e:
        current_app.logger.warning('[USER-DELETE] 파일 정리 중 오류: %s', e)
    from sqlalchemy import text
    uid = user_id
    fk_deletes = [
        ("DELETE FROM bike_ride WHERE user_id = :id", uid),
        ("DELETE FROM store_vote WHERE user_id = :id", uid),
        ("DELETE FROM point_history WHERE user_id = :id", uid),
        ("DELETE FROM post_vote WHERE user_id = :id", uid),
        ("DELETE FROM comment WHERE user_id = :id", uid),
        ("DELETE FROM share_comment WHERE user_id = :id", uid),
        ("DELETE FROM news_comment WHERE user_id = :id", uid),
        ("DELETE FROM news_vote WHERE user_id = :id", uid),
        ("DELETE FROM news_recommendation WHERE user_id = :id", uid),
        ("DELETE FROM message WHERE sender_id = :id OR receiver_id = :id", uid),
        ("DELETE FROM friend WHERE requester_id = :id OR receiver_id = :id", uid),
        ("DELETE FROM friend_group WHERE user_id = :id", uid),
        ("DELETE FROM friend_cache WHERE user_id = :id", uid),
        ("DELETE FROM store_suggestion_vote WHERE user_id = :id", uid),
        ("DELETE FROM post WHERE user_id = :id", uid),
        ("DELETE FROM share_report WHERE user_id = :id", uid),
        ("DELETE FROM news_article WHERE created_by = :id", uid),
        ("DELETE FROM village_alert WHERE author_id = :id", uid),
        ("DELETE FROM ai_broadcast WHERE author_id = :id OR approver_id = :id", uid),
        ("DELETE FROM heritage_stamp WHERE user_id = :id", uid),
        ("DELETE FROM tong_bot WHERE user_id = :id", uid),
        ("DELETE FROM tong_bot_draft WHERE user_id = :id", uid),
        ("DELETE FROM tong_bot_memo WHERE user_id = :id", uid),
        ("DELETE FROM tong_bot_memo_comment WHERE user_id = :id", uid),
        ("DELETE FROM tong_bot_schedule WHERE user_id = :id", uid),
        ("DELETE FROM chat_room WHERE creator_id = :id", uid),
        ("DELETE FROM bot_feedback WHERE user_id = :id OR bot_user_id = :id", uid),
        ("DELETE FROM legal_post WHERE user_id = :id", uid),
        ("DELETE FROM legal_appointment WHERE user_id = :id OR approved_by = :id", uid),
        ("DELETE FROM psycho_post WHERE user_id = :id", uid),
        ("DELETE FROM psycho_appointment WHERE user_id = :id OR approved_by = :id", uid),
        ("DELETE FROM ai_knowledge WHERE created_by = :id", uid),
        ("DELETE FROM village_event WHERE created_by = :id", uid),
        ("DELETE FROM village_event_attendee WHERE user_id = :id", uid),
        ("DELETE FROM village_event_chat WHERE user_id = :id", uid),
        ("DELETE FROM village_page WHERE created_by = :id", uid),
        ("DELETE FROM village_wish WHERE user_id = :id OR replied_by = :id", uid),
        ("DELETE FROM village_broadcast WHERE sender_id = :id", uid),
        ("DELETE FROM content_permission WHERE requester_id = :id OR author_id = :id", uid),
        ("DELETE FROM shared_route WHERE creator_id = :id", uid),
        ("DELETE FROM schedule_reminder_log WHERE user_id = :id", uid),
        ("DELETE FROM message_reminder_log WHERE user_id = :id", uid),
        ("DELETE FROM epub_book WHERE user_id = :id", uid),
        ("DELETE FROM did_document WHERE user_id = :id", uid),
        ("DELETE FROM verifiable_credential WHERE subject_user_id = :id", uid),
        ("DELETE FROM qr_session WHERE issuer_user_id = :id OR subject_user_id = :id", uid),
        ("DELETE FROM store_suggestion WHERE suggested_by = :id", uid),
    ]
    for sql, val in fk_deletes:
        try:
            db.session.execute(text(sql), {"id": val})
        except Exception:
            pass
    db.session.delete(user)
    db.session.commit()
    return jsonify({"status":"success","msg":f"'{name}' 회원이 삭제되었습니다."})

@admin_bp.route('/admin/users/points/<int:user_id>', methods=['GET','POST'])
def admin_user_points(user_id):
    if not _page_or_leader('admin_users'):
        return jsonify({"status":"error","msg":"최고책임자만 가능합니다"}), 403
    user = User.query.get_or_404(user_id)
    if request.method == 'POST':
        amount = int(request.form.get('amount', 0))
        reason = request.form.get('reason', '관리자 조정')
        user.points = (user.points or 0) + amount
        db.session.add(PointHistory(user_id=user.id, change_type='admin_adjust', amount=amount,
            balance_after=user.points, description=reason))
        db.session.commit()
        return jsonify({"status":"success","msg":f"{amount}닢 조정 완료"})
    return jsonify({"id":user.id,"email":user.email,"username":user.username,"points":user.points})

@admin_bp.route('/admin/page-managers', methods=['GET','POST'])
def admin_page_managers():
    if session.get('role') != 'leader':
        return "책임자만 접근 가능", 403
    if request.method == 'POST':
        uid = request.form.get('user_id', type=int)
        page = request.form.get('page','')
        action = request.form.get('action','toggle')
        user = User.query.get(uid)
        if user:
            pages = (user.managed_pages or '').split(',')
            had_village = 'village' in pages
            if page == 'village' and page not in pages and not user.is_verified_resident:
                return jsonify({'error': '이웃인증 필요'}), 400
            if action == 'toggle':
                if page in pages:
                    pages.remove(page)
                else:
                    pages.append(page)
                user.managed_pages = ','.join(filter(None, pages))
                # managed_pages가 있으면 admin으로, 없으면 user로 자동 변경
                if user.role not in ('leader',):
                    if user.managed_pages:
                        user.role = 'admin'
                    else:
                        user.role = 'user'
                if uid == session.get('user_id'):
                    session['managed_pages'] = user.managed_pages
                    session['role'] = user.role
            if page == 'village' and page in pages and not had_village:
                already_got = PointHistory.query.filter_by(user_id=uid, change_type='village_appointment').first()
                if not already_got:
                    add_points(uid, 50000, 'village_appointment', '마을지기 임명 축하금')
        db.session.commit()
        return jsonify({'status': 'success'})
    return _serve_spa()

@admin_bp.route('/api/admin/page-managers')
def api_admin_page_managers():
    if session.get('role') != 'leader':
        return jsonify({'error': '권한 없음'}), 403
    admins = User.query.filter(User.managed_pages.isnot(None), User.managed_pages != '').all()
    admin_ids = {u.id for u in admins}
    target_uid = request.args.get('user', type=int)
    if target_uid and target_uid not in admin_ids:
        target_user = User.query.get(target_uid)
        if target_user:
            admins.append(target_user)
    def vi_k(myeon, ri):
        return f'vi_{myeon}_{ri}'
    TOWNS = [
        ('강상면', ['교평리','대석리','병산리','세월리','송학리','신화리','화양리']),
        ('강하면', ['동오리','성덕리','왕창리','운심리','전수리','항금리']),
        ('개군면', ['계전리','공세리','구미리','내리','부리','불곡리','상자포리','석장리','수리','앙덕리','자연리','주읍리','하자포리']),
        ('단월면', ['덕수리','명성리','보룡리','봉상리','산음리','삼가리','석산리','향소리']),
        ('서종면', ['노문리','도장리','명달리','문호리','서후리','수능리','수입리','정배리']),
        ('양동면', ['고송리','계정리','금왕리','단석리','매월리','삼산리','석곡리','쌍학리']),
        ('양서면', ['국수리','대심리','도곡리','목왕리','복포리','부용리','신원리','양수리','용담리','증동리','청계리']),
        ('양평읍', ['공흥리','대흥리','덕평리','도곡리','백안리','신애리','양근리','오빈리','원덕리','창대리','회현리']),
        ('옥천면', ['신복리','아신리','옥천리','용천리']),
        ('용문면', ['광탄리','금곡리','다문리','대촌리','마룡리','망능리','산북리','삼성리','신점리','연수리','오촌리','조현리','중원리','화전리']),
        ('지평면', ['곡수리','대평리','망미리','무왕리','송현리','수곡리','옥현리','월산리','일신리','지평리']),
    ]
    village_groups = [{'label': myeon, 'pages': {vi_k(myeon, r): r for r in ris}} for myeon, ris in TOWNS]
    all_pages = [
        {'title': '소개', 'pages': {'intro':'사업소개', 'operation':'운영계획', 'terms':'회원약관', 'charter':'정관'}},
        {'title': '소식', 'pages': {'kr_news':'대한민국과양평', 'world_news':'세계와양평', 'share':'공유마당', 'construction':'위치기반안내', 'heritage':'가볼만한 곳', 'scenery':'풍경', 'home':'집으로', 'building':'건축공사'}},
        {'title': '하는일', 'groups': [
            {'label': '⚖️ 이훈노무사 노동법률상담실', 'pages': {'legal':'법률상담', 'legal_issues':'노동이슈', 'legal_visit':'방문상담'}},
            {'label': '🫂 숨상담심리연구소', 'pages': {'psycho':'심리상담', 'psycho_board':'심리상담게시판', 'psycho_visit':'방문상담게시판'}},
            {'label': '♿ 휠체어경사로보급사업', 'pages': {'ramp':'휠체어경사로사업'}},
        ]},
        {'title': '제안', 'pages': {'proposals':'꿈꾸기', 'all_proposals':'누구의꿈'}},
        {'title': '관리', 'pages': {'admin_proposals':'누구의꿈(관리)', 'admin_users':'회원관리', 'admin_news':'소식(관리)', 'admin_share':'공유(관리)', 'admin_stores':'동네가게(관리)', 'admin_alerts':'알림(관리)', 'admin_construction':'공사알림(관리)', 'yard':'마당(관리)', 'admin_ai_train':'양평AI 가르치기'}},
        {'title': '기타', 'pages': {'schedule':'일정', 'stores':'동네가게', 'news':'소식'}},
        {'title': '마을', 'groups': village_groups},
    ]
    return jsonify({
        'admins': [{
            'id': u.id, 'username': u.username, 'email': u.email,
            'real_name': u.real_name, 'role': u.role,
            'town': u.town, 'village': u.village,
            'is_verified_resident': u.is_verified_resident,
            'jin_verified_at': u.jin_verified_at.strftime('%Y-%m-%d') if getattr(u, 'jin_verified_at', None) else None,
            'verified_method': 'jin' if getattr(u, 'jin_verified_at', None) else ('neighbor' if u.is_verified_resident else None),
            'managed_pages': u.managed_pages or '',
        } for u in admins],
        'all_pages': all_pages,
    })

@admin_bp.route('/admin/users')
def admin_users():
    if not _page_or_leader('admin_users'): return "권한 부족", 403
    return _serve_spa()

@admin_bp.route('/admin/users/verify/<int:user_id>/<string:action>')
def verify_user(user_id, action):
    if not _page_or_leader('admin_users'): return "권한 부족", 403
    user = User.query.get_or_404(user_id)
    
    if action == 'approve':
        user.is_verified_resident = True
        user.points += 500
        print(f"[{user.real_name}] 이웃 인증 승인 완료. 500닢 가점.")
    elif action == 'reject':
        user.is_verified_resident = False
        user.verified_method = 'none'
        print(f"[{user.real_name}] 주민 인증 반려.")
        
    # 🛡️ 고지서 이미지 즉시 파기 (개인정보 방역 수칙 준수)
    if user.bill_image_path:
        file_abs_path = os.path.join(current_app.config['UPLOAD_FOLDER'], 'bills', os.path.basename(user.bill_image_path))
        try:
            if os.path.exists(file_abs_path):
                from services.nas_storage import archive_and_remove
                archive_and_remove(file_abs_path, category='bills')
                print(f"🔥 주민 보안 자치 규약에 따라 {user.real_name}님의 고지서 사진 파일을 NAS 보관 후 로컬에서 파기했습니다.")
        except Exception as e:
            print(f"파일 삭제 에러: {e}")
        user.bill_image_path = None
        
    db.session.commit()
    return redirect(url_for('.admin_users'))

@admin_bp.route('/admin/ai-chat')
def admin_ai_chat():
    if not _page_or_leader('admin_ai_train'):
        return "권한 부족", 403
    return _serve_spa()

@admin_bp.route('/admin/did/issue')
def admin_did_issue():
    if not _is_admin_or_leader():
        return "권한 부족", 403
    return _serve_spa()

@admin_bp.route('/admin/ai-chat/send', methods=['POST'])
def admin_ai_chat_send():
    if not _page_or_leader('admin_ai_train'):
        return jsonify({"error":"권한 부족"}), 403
    msg = request.json.get('message','').strip()
    if not msg:
        return jsonify({"reply":"메시지를 입력하세요."})
    # 통계 수집
    user_count = User.query.count()
    post_count = Post.query.count()
    report_count = ShareReport.query.count()
    village_count = User.query.filter(User.managed_pages.contains('village')).count()
    context = f"현재 함께사는양평 현황: 총 회원 {user_count}명, 꿈꾸기 제안 {post_count}건, 공유마당 신고 {report_count}건, 마을지기 {village_count}명"
    try:
        from openai import OpenAI
        client = OpenAI(base_url=current_app.config.get('MOTIF_BASE_URL', 'https://api.groq.com/openai/v1'), api_key=current_app.config.get('MOTIF_API_KEY',''))
        system_prompt = f"""너는 함께사는양평 커뮤니티 플랫폼의 관리자 AI야. 최고책임자와 관리자를 도와 플랫폼 운영을 지원해.
{context}
네 역할:
1. 회원·게시글·신고·닢 관련 통계 분석 및 조언
2. 문제 상황 감지 시 해결 방안 제안
3. 회원이나 통벗에게 전달할 공지·제안 초안 작성
4. 플랫폼 개선 아이디어 제안
5. 관리자 질문에 친절하고 전문적으로 답변
답변은 한국어로, 필요시 마크다운 형식으로 구조화해서 제공해."""
        resp = client.chat.completions.create(
            model=current_app.config.get('GROQ_MODEL', 'openai/gpt-oss-120b'),
            messages=[
                {"role":"system","content":system_prompt},
                {"role":"user","content":msg}
            ],
            temperature=0.7, max_tokens=1024
        )
        reply = resp.choices[0].message.content
    except Exception as e:
        reply = f"AI 응답 오류: {str(e)}"
    return jsonify({"reply": reply})

@admin_bp.route('/admin/ai-feedback')
def admin_ai_feedback():
    if not _page_or_leader('admin_ai_train'):
        return "권한 부족", 403
    return _serve_spa()

@admin_bp.route('/admin/ai-train')
def admin_ai_train():
    if not _page_or_leader('admin_ai_train'):
        return "최고책임자만 접근 가능", 403
    return _serve_spa()

@admin_bp.route('/admin/ai-train/save', methods=['POST'])
def admin_ai_train_save():
    if not _page_or_leader('admin_ai_train'):
        return jsonify({"error":"권한 부족"}), 403
    data = request.get_json() or request.form
    q = data.get('question','').strip()
    a = data.get('answer','').strip()
    if not q or not a:
        return jsonify({"error":"질문과 답변을 모두 입력하세요."})
    k = AiKnowledge(question=q, answer=a, created_by=session.get('user_id'))
    db.session.add(k)
    db.session.commit()
    return jsonify({"status":"success","msg":"저장되었습니다."})

@admin_bp.route('/api/admin/ai-train/update/<int:kid>', methods=['POST'])
def admin_ai_train_update(kid):
    if not _page_or_leader('admin_ai_train'):
        return jsonify({"error":"권한 부족"}), 403
    data = request.get_json() or request.form
    q = data.get('question','').strip()
    a = data.get('answer','').strip()
    if not q or not a:
        return jsonify({"error":"질문과 답변을 모두 입력하세요."})
    k = AiKnowledge.query.get_or_404(kid)
    k.question = q; k.answer = a
    db.session.commit()
    return jsonify({"status":"success","msg":"수정되었습니다."})

@admin_bp.route('/admin/ai-train/delete/<int:kid>', methods=['POST'])
def admin_ai_train_delete(kid):
    if not _page_or_leader('admin_ai_train'):
        return jsonify({"error":"권한 부족"}), 403
    k = AiKnowledge.query.get_or_404(kid)
    db.session.delete(k)
    db.session.commit()
    return jsonify({"status":"success","msg":"삭제되었습니다."})

# ────────── 양평AI 전체공지 (AiBroadcast) ──────────

@admin_bp.route('/api/admin/ai-broadcasts', methods=['GET'])
def admin_ai_broadcasts_list():
    uid = session.get('user_id')
    if not uid or not _page_or_leader('admin_ai_train'):
        return jsonify({"error": "권한이 없습니다."}), 403
    from models import AiBroadcast
    bcs = AiBroadcast.query.order_by(AiBroadcast.created_at.desc()).all()
    return jsonify([{
        'id': b.id, 'title': b.title, 'content': b.content,
        'author_name': b.author_name, 'status': b.status,
        'is_active': b.is_active, 'created_at': b.created_at.isoformat() if b.created_at else '',
    } for b in bcs])

@admin_bp.route('/api/admin/ai-broadcasts', methods=['POST'])
def admin_ai_broadcasts_create():
    uid = session.get('user_id')
    if not uid or not _page_or_leader('admin_ai_train'):
        return jsonify({"error": "권한이 없습니다."}), 403
    from models import User, AiBroadcast
    data = request.get_json() or {}
    title = (data.get('title', '') or '').strip()
    content = (data.get('content', '') or '').strip()
    if not title or not content:
        return jsonify({"error": "제목과 내용을 입력하세요."}), 400
    user = User.query.get(uid)
    b = AiBroadcast(title=title, content=content, author_id=uid, author_name=user.username if user else '관리자',
                    status='draft', is_active=False)
    db.session.add(b)
    db.session.commit()
    return jsonify({"success": True, "id": b.id})

@admin_bp.route('/api/admin/ai-broadcasts/<int:b_id>/status', methods=['PUT'])
def admin_ai_broadcasts_status(b_id):
    """상태 변경: draft → pending(승인요청) / pending → approved(최종승인, leader전용) / approved → published(발행) / any → rejected(반려)"""
    uid = session.get('user_id')
    if not uid or not _page_or_leader('admin_ai_train'):
        return jsonify({"error": "권한이 없습니다."}), 403
    from models import AiBroadcast
    from datetime import datetime, timezone
    b = AiBroadcast.query.get_or_404(b_id)
    data = request.get_json() or {}
    new_status = data.get('status', '')
    valid = {'draft', 'pending', 'approved', 'published', 'rejected'}
    if new_status not in valid:
        return jsonify({"error": "올바르지 않은 상태입니다."}), 400
    # 최종승인은 leader만 가능
    if new_status == 'approved' and session.get('role') != 'leader':
        return jsonify({"error": "최종승인은 리더만 가능합니다."}), 403
    b.status = new_status
    if new_status == 'approved':
        b.is_active = False
        b.approver_id = uid
        b.approved_at = datetime.now()
    elif new_status == 'published':
        b.is_active = True
    elif new_status in ('draft', 'rejected'):
        b.is_active = False
    b.updated_at = datetime.now()
    db.session.commit()
    return jsonify({"success": True, "id": b.id, "status": b.status})

@admin_bp.route('/api/admin/ai-broadcasts/<int:b_id>', methods=['DELETE'])
def admin_ai_broadcasts_delete(b_id):
    uid = session.get('user_id')
    if not uid or not _page_or_leader('admin_ai_train'):
        return jsonify({"error": "권한이 없습니다."}), 403
    from models import AiBroadcast
    b = AiBroadcast.query.get_or_404(b_id)
    db.session.delete(b)
    db.session.commit()
    return jsonify({"success": True})

@admin_bp.route('/api/admin/route-eval/run', methods=['POST'])
def admin_route_eval_run():
    if session.get('role') != 'admin':
        return jsonify({'status': 'error', 'msg': '관리자만 실행할 수 있습니다.'}), 403
    from services.route_eval import run_all
    d = request.get_json(silent=True) or {}
    try:
        res = run_all(limit=d.get('limit'), providers=d.get('providers'))
        return jsonify({'status': 'ok', **res})
    except Exception as e:
        return jsonify({'status': 'error', 'msg': str(e)}), 500


@admin_bp.route('/api/admin/route-eval/summary')
def admin_route_eval_summary():
    if session.get('role') != 'admin':
        return jsonify({'status': 'error', 'msg': '관리자만 조회할 수 있습니다.'}), 403
    from services.route_eval import summary
    days = request.args.get('days', 30, type=int)
    return jsonify(summary(days=days))

@admin_bp.route('/api/admin/route-eval/graph')
def admin_route_eval_graph():
    """자체 경로엔진(양평 버스 시간표) 진단"""
    if session.get('role') != 'admin':
        return jsonify({'status': 'error', 'msg': '관리자만 조회할 수 있습니다.'}), 403
    from services import transit_graph as tg
    out = {'status': 'ok', 'stats': tg.stats(), 'options': []}
    try:
        flat = float(request.args.get('from_lat'))
        flng = float(request.args.get('from_lng'))
        tlat = float(request.args.get('to_lat'))
        tlng = float(request.args.get('to_lng'))
    except Exception:
        return jsonify(out)
    arr = request.args.get('arrival', '09:00')
    try:
        ah, am = [int(x) for x in arr.split(':')[:2]]
        arrival_min = ah * 60 + am
    except Exception:
        arrival_min = 9 * 60
    out['options'] = tg.plan_options(
        flat, flng, tlat, tlng, arrival_min, limit=4,
        from_name=request.args.get('from_name', '출발지'),
        to_name=request.args.get('to_name', '도착지'))
    return jsonify(out)


@admin_bp.route('/api/admin/bus-stop-map', methods=['GET', 'POST', 'DELETE'])
def admin_bus_stop_map():
    if session.get('role') != 'admin':
        return jsonify({'status': 'error', 'msg': '관리자만 가능합니다.'}), 403
    from models import db, BusStopMap
    if request.method == 'POST':
        d = request.get_json(silent=True) or {}
        items = d.get('items') if isinstance(d.get('items'), list) else [d]
        n = 0
        for it in items:
            cc = str(it.get('city_code') or '').strip()
            nid = str(it.get('node_id') or '').strip()
            if not cc or not nid:
                continue
            row = BusStopMap.query.filter_by(city_code=cc, node_id=nid).first()
            if not row:
                row = BusStopMap(city_code=cc, node_id=nid)
                db.session.add(row)
            row.name = str(it.get('name') or '')
            if it.get('lat') is not None:
                row.lat = float(it.get('lat'))
            if it.get('lng') is not None:
                row.lng = float(it.get('lng'))
            n += 1
        db.session.commit()
        return jsonify({'status': 'ok', 'saved': n})
    if request.method == 'DELETE':
        nid = (request.args.get('node_id') or '').strip()
        BusStopMap.query.filter_by(node_id=nid).delete()
        db.session.commit()
        return jsonify({'status': 'ok'})
    rows = BusStopMap.query.order_by(BusStopMap.city_code, BusStopMap.name).all()
    return jsonify({'items': [{'city_code': r.city_code, 'node_id': r.node_id,
                               'name': r.name, 'lat': r.lat, 'lng': r.lng} for r in rows]})

@admin_bp.route('/api/admin/usage')
def api_admin_usage():
    """사이트 접속 모니터링 — 사용자별/시간대별 사용량"""
    if not _is_admin_or_leader():
        return jsonify({'error': '권한 부족'}), 403
    from datetime import datetime as _dt, timedelta as _td
    from sqlalchemy import text as _t

    try:
        days = int(request.args.get('days', 7))
    except Exception:
        days = 7
    days = max(1, min(90, days))
    since = _dt.now() - _td(days=days)

    def rows(sql, **params):
        return [dict(r._mapping) for r in db.session.execute(_t(sql), params).fetchall()]

    summary = rows('''
        SELECT COUNT(*) AS requests,
               COUNT(DISTINCT user_id) AS users,
               COUNT(DISTINCT ip) AS ips,
               to_char(MAX(created_at), 'YYYY-MM-DD HH24:MI:SS') AS last_at
        FROM app_access_log WHERE created_at >= :since
    ''', since=since)[0]

    top_users = rows('''
        SELECT a.user_id, COUNT(*) AS requests,
               to_char(MAX(a.created_at), 'YYYY-MM-DD HH24:MI:SS') AS last_at,
               u.real_name, u.username, u.town, u.village, u.role
        FROM app_access_log a LEFT JOIN "user" u ON u.id = a.user_id
        WHERE a.created_at >= :since AND a.user_id IS NOT NULL
        GROUP BY a.user_id, u.real_name, u.username, u.town, u.village, u.role
        ORDER BY requests DESC LIMIT 30
    ''', since=since)

    top_ips = rows('''
        SELECT ip, COUNT(*) AS requests, COUNT(DISTINCT user_id) AS users,
               to_char(MAX(created_at), 'YYYY-MM-DD HH24:MI:SS') AS last_at
        FROM app_access_log WHERE created_at >= :since AND ip <> ''
        GROUP BY ip ORDER BY requests DESC LIMIT 30
    ''', since=since)

    hourly = rows('''
        SELECT to_char(date_trunc('hour', created_at), 'MM-DD HH24:00') AS hour,
               COUNT(*) AS requests, COUNT(DISTINCT user_id) AS users
        FROM app_access_log
        WHERE created_at >= GREATEST(:since, now() - interval '48 hours')
        GROUP BY 1 ORDER BY 1
    ''', since=since)

    recent = rows('''
        SELECT to_char(a.created_at, 'YYYY-MM-DD HH24:MI:SS') AS created_at,
               a.user_id, a.ip, a.method, a.path, a.status,
               u.real_name, u.username
        FROM app_access_log a LEFT JOIN "user" u ON u.id = a.user_id
        WHERE a.created_at >= :since
        ORDER BY a.id DESC LIMIT 60
    ''', since=since)

    pages = rows('''
        SELECT path, COUNT(*) AS requests
        FROM app_access_log WHERE created_at >= :since
        GROUP BY path ORDER BY requests DESC LIMIT 20
    ''', since=since)

    # 표준시(KST +09:00) 오프셋을 명시해 브라우저 시간대와 무관하게 정확히 표시
    for row in [summary] + top_users + top_ips + recent:
        for key in ('last_at', 'created_at'):
            if key in row:
                row[key] = _iso_kst(row[key])

    # 접속 지역 (IP → 국가/지역/도시/시간대)
    try:
        from services import ip_geo
        geo = ip_geo.lookup_many([r.get('ip') for r in top_ips] + [r.get('ip') for r in recent])
        for r in top_ips:
            g = geo.get(r.get('ip')) or {}
            r['location'] = ip_geo.location_text(g)
            r['tz'] = g.get('tz') or ''
        for r in recent:
            g = geo.get(r.get('ip')) or {}
            r['location'] = ip_geo.location_text(g)
            r['tz'] = g.get('tz') or ''
    except Exception:
        pass

    # 90일 보관: 가끔 오래된 로그 정리
    try:
        import random
        if random.random() < 0.2:
            db.session.execute(_t("DELETE FROM app_access_log WHERE created_at < now() - interval '90 days'"))
            db.session.commit()
    except Exception:
        db.session.rollback()

    return jsonify({
        'days': days,
        'summary': summary,
        'top_users': top_users,
        'top_ips': top_ips,
        'hourly': hourly,
        'recent': recent,
        'pages': pages,
        'server_time': _dt.now().strftime('%Y-%m-%dT%H:%M:%S+09:00'),
        'server_utc': _dt.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
        'server_kst': (_dt.utcnow() + _td(hours=9)).strftime('%Y-%m-%dT%H:%M:%S+09:00'),
    })
