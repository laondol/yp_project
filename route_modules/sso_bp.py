"""함께사는양평 ↔ 조국혁신당 여주·양평 통합로그인 (SSO)

- 두 사이트는 같은 DB/서버를 사용하지만 도메인 쿠키는 공유되지 않는다.
- 한쪽에서 로그인한 뒤 1회용 토큰을 발급하고, 다른 쪽에서 토큰을 소비해 세션을 만든다.
- 회원 정보는 이메일만 공유한다.
"""
import hashlib
import secrets
from datetime import datetime, timedelta
from urllib.parse import quote

from flask import Blueprint, current_app, redirect, request, session
from werkzeug.security import generate_password_hash

from models import db, User, JogukAccount, JogukConsent, JogukSsoToken

sso_bp = Blueprint('sso_bp', __name__)

TOKEN_MINUTES = 2
CONSENT_VERSION = '2026-12-05'


def _token_hash(raw):
    return hashlib.sha256((raw or '').encode('utf-8')).hexdigest()


def _safe_next(value, default):
    value = (value or '').strip()
    if value.startswith('/') and not value.startswith('//'):
        return value
    return default


def _host():
    return (request.host or '').split(':')[0].lower()


def _unocum_base():
    host = _host()
    if host.startswith('rebuild.'):
        return request.url_root.replace('//rebuild.', '//', 1).rstrip('/')
    if host in ('localhost', '127.0.0.1'):
        return request.url_root.rstrip('/')
    base = (current_app.config.get('UNOCUM_PUBLIC_BASE')
            or current_app.config.get('SITE_URL')
            or 'https://unocum.kr').rstrip('/')
    if 'yyrbk' in base or 'rebuild.' in base:
        base = 'https://unocum.kr'
    return base


def _joguk_base():
    host = _host()
    if host in ('localhost', '127.0.0.1') or host.startswith('rebuild.'):
        return request.url_root.rstrip('/')
    return (current_app.config.get('JOGUK_PUBLIC_BASE') or 'https://yyrbk.rwp.kr').rstrip('/')


def _issue_token(user_id, direction, next_url):
    # 오래된 1회용 토큰 정리
    JogukSsoToken.query.filter(
        JogukSsoToken.created_at < datetime.now() - timedelta(days=1)
    ).delete(synchronize_session=False)
    raw = secrets.token_urlsafe(32)
    row = JogukSsoToken(
        token_hash=_token_hash(raw),
        user_id=user_id,
        direction=direction,
        next_url=next_url,
        expires_at=datetime.now() + timedelta(minutes=TOKEN_MINUTES),
    )
    db.session.add(row)
    db.session.commit()
    return raw


def _consume_token(raw, direction):
    if not raw:
        return None
    row = JogukSsoToken.query.filter_by(
        token_hash=_token_hash(raw), direction=direction).first()
    if not row or row.used_at:
        return None
    if not row.expires_at or row.expires_at < datetime.now():
        return None
    row.used_at = datetime.now()
    db.session.commit()
    return row


def _joguk_account_for_user(user):
    """유노쿰 회원에 연결된 당원게시판 계정을 찾거나 만든다."""
    if not user or not user.email:
        return None, False
    acc = JogukAccount.query.filter_by(user_id=user.id).first()
    if not acc:
        acc = JogukAccount.query.filter_by(email=(user.email or '').lower()).first()
    if acc:
        if acc.user_id and acc.user_id != user.id:
            return None, False
        if not acc.user_id:
            acc.user_id = user.id
        # SSO 계정은 화면에 보이지 않는 자동 비밀번호를 사용하므로 변경 강요를 해제
        if getattr(acc, 'must_change_password', False):
            acc.must_change_password = False
        return acc, False

    acc = JogukAccount(
        email=(user.email or '').lower(),
        user_id=user.id,
        password_hash=generate_password_hash(secrets.token_urlsafe(32)),
        status='pending',
        email_verified=True,
        must_change_password=False,
        notify_board=True,
    )
    db.session.add(acc)
    db.session.flush()
    db.session.add(JogukConsent(
        kind='sso', account_id=acc.id, version=CONSENT_VERSION, items='email'))
    return acc, True


@sso_bp.route('/sso/unocum/start')
def unocum_start():
    """유노쿰에서 조국혁신당으로 이동할 1회용 토큰 발급"""
    uid = session.get('user_id')
    if not uid:
        target = request.path + (('?' + request.query_string.decode()) if request.query_string else '')
        return redirect('/login?next=' + quote(target, safe=''))
    user = User.query.get(uid)
    if not user:
        return redirect('/login')
    nxt = _safe_next(request.args.get('next'), '/rebuild')
    raw = _issue_token(user.id, 'to_joguk', nxt)
    return redirect(f"{_joguk_base()}/rebuild/sso/consume?token={quote(raw)}")


@sso_bp.route('/rebuild/sso/consume')
def joguk_consume():
    """조국혁신당에서 유노쿰 토큰을 소비해 Joguk 세션 생성"""
    row = _consume_token(request.args.get('token', ''), 'to_joguk')
    if not row:
        return '<h2>통합로그인 링크가 만료되었습니다.</h2><p>다시 시도해 주세요.</p>', 400
    user = User.query.get(row.user_id)
    acc, created = _joguk_account_for_user(user)
    if not acc:
        return '<h2>연결할 수 있는 당원게시판 계정이 없습니다.</h2>', 400
    db.session.commit()
    session['joguk_account_id'] = acc.id
    return redirect(_safe_next(row.next_url, '/rebuild'))


@sso_bp.route('/rebuild/sso/unocum')
def joguk_to_unocum():
    """조국혁신당 화면의 '유노쿰 계정으로 로그인' 진입점"""
    nxt = _safe_next(request.args.get('next'), '/rebuild')
    return redirect(_unocum_base() + '/sso/unocum/start?next=' + quote(nxt, safe=''))


@sso_bp.route('/sso/joguk/start')
def joguk_start():
    """조국혁신당에서 유노쿰으로 이동할 1회용 토큰 발급"""
    aid = session.get('joguk_account_id')
    if not aid:
        return redirect('/rebuild/member?next=' + quote(request.path, safe=''))
    acc = JogukAccount.query.get(aid)
    if not acc:
        session.pop('joguk_account_id', None)
        return redirect('/rebuild/member')
    user = User.query.get(acc.user_id) if acc.user_id else User.query.filter_by(email=acc.email).first()
    if not user:
        # 유노쿰 계정이 없으면 먼저 가입/로그인해야 한다.
        return redirect(_unocum_base() + '/register')
    if not acc.user_id:
        acc.user_id = user.id
        db.session.commit()
    nxt = _safe_next(request.args.get('next'), f'/user/{user.id}')
    raw = _issue_token(user.id, 'to_unocum', nxt)
    return redirect(_unocum_base() + '/sso/consume?token=' + quote(raw, safe=''))


@sso_bp.route('/sso/consume')
def unocum_consume():
    """유노쿰에서 Joguk 토큰을 소비해 사이트 세션 생성"""
    row = _consume_token(request.args.get('token', ''), 'to_unocum')
    if not row:
        return '<h2>통합로그인 링크가 만료되었습니다.</h2><p>다시 시도해 주세요.</p>', 400
    user = User.query.get(row.user_id)
    if not user:
        return '<h2>회원 정보를 찾을 수 없습니다.</h2>', 404
    session.update({
        'user_id': user.id,
        'username': user.username,
        'role': user.role,
        'email': user.email or '',
        'real_name': user.real_name or '',
        'managed_pages': user.managed_pages or '',
    })
    return redirect(_safe_next(row.next_url, f'/user/{user.id}'))
