"""관리자 메일함 — POP3 수신 + SMTP 발송/답장.

- POP3: webmail.unocum.kr:110 (admin@unocum.kr)
- UIDL/TOP 지원 → 새 메일 식별·헤더만 조회
- 삭제는 DELE + QUIT (되돌릴 수 없음) — 호출 전 반드시 DB 보관
- 발송은 smtp.cafe24.com:587
"""
from __future__ import annotations

import email
import re
import smtplib
import ssl
import threading
from email.header import decode_header, make_header
from email.mime.text import MIMEText
from email.parser import BytesHeaderParser
from email.utils import make_msgid, parseaddr

import poplib

_LOCK = threading.Lock()


def _conf():
    from flask import current_app
    cfg = current_app.config
    return {
        'host': cfg.get('POP3_HOST', 'webmail.unocum.kr'),
        'port': int(cfg.get('POP3_PORT', 110)),
        'user': cfg.get('POP3_USER') or cfg.get('SMTP_USERNAME', ''),
        'password': cfg.get('POP3_PASSWORD') or cfg.get('SMTP_PASSWORD', ''),
        'smtp_host': cfg.get('SMTP_HOST', 'smtp.cafe24.com'),
        'smtp_port': int(cfg.get('SMTP_PORT', 587)),
        'smtp_user': cfg.get('SMTP_USERNAME', ''),
        'smtp_password': cfg.get('SMTP_PASSWORD', ''),
        'from_addr': cfg.get('POP3_USER') or cfg.get('MAIL_FROM', 'admin@unocum.kr'),
    }


def _connect():
    c = _conf()
    if not c['user'] or not c['password']:
        raise RuntimeError('POP3 계정 정보가 없습니다.')
    m = poplib.POP3(c['host'], c['port'], timeout=15)
    m.user(c['user'])
    m.pass_(c['password'])
    return m


def _close(m):
    try:
        m.quit()
    except Exception:  # noqa: BLE001
        try:
            m.close()
        except Exception:  # noqa: BLE001
            pass


def _hdr(msg, name):
    value = msg.get(name, '')
    try:
        return str(make_header(decode_header(value))).strip()
    except Exception:  # noqa: BLE001
        return str(value).strip()


def _from(msg):
    name, addr = parseaddr(_hdr(msg, 'From'))
    return name, addr.lower()


def _summary(num, uid, msg, size):
    name, addr = _from(msg)
    to_name, to_addr = parseaddr(_hdr(msg, 'To'))
    return {
        'num': num,
        'uid': uid,
        'from': name or addr,
        'from_addr': addr,
        'to': to_name or to_addr,
        'to_addr': to_addr,
        'subject': _hdr(msg, 'Subject') or '(제목 없음)',
        'date': _hdr(msg, 'Date'),
        'message_id': _hdr(msg, 'Message-ID'),
        'size': size,
        'priority': False,
    }


def _uid_map(m):
    _, lines, _ = m.uidl()
    out = {}
    for line in lines:
        try:
            num, uid = line.split(b' ', 1)
            out[int(num)] = uid.decode('utf-8', 'ignore')
        except (ValueError, AttributeError):
            continue
    return out


def _size_map(m):
    _, lines, _ = m.list()
    out = {}
    for line in lines:
        try:
            num, size = line.split(b' ', 1)
            out[int(num)] = int(size)
        except (ValueError, AttributeError):
            continue
    return out


def uid_list():
    with _LOCK:
        m = _connect()
        try:
            return list(_uid_map(m).values())
        finally:
            _close(m)


def list_inbox(limit=30):
    """최신 limit통 헤더 목록 (UIDL/TOP)."""
    with _LOCK:
        m = _connect()
        try:
            count, _ = m.stat()
            if count <= 0:
                return []
            uids = _uid_map(m)
            sizes = _size_map(m)
            nums = sorted(uids.keys())[-int(limit):]
            out = []
            for num in sorted(nums, reverse=True):
                try:
                    _, lines, _ = m.top(num, 0)
                    msg = BytesHeaderParser().parsebytes(
                        b'\r\n'.join(lines) + b'\r\n\r\n')
                    out.append(_summary(num, uids.get(num, ''), msg,
                                        sizes.get(num, 0)))
                except Exception:  # noqa: BLE001
                    continue
            return out
        finally:
            _close(m)


def _parse_body(raw):
    from email import policy
    msg = email.message_from_bytes(raw, policy=policy.default)
    texts, htmls, attachments = [], [], []
    for part in msg.walk():
        ctype = part.get_content_type()
        disp = part.get_content_disposition()
        filename = part.get_filename()
        if disp == 'attachment' or (filename and ctype not in ('text/plain', 'text/html')):
            attachments.append(filename or ctype)
            continue
        if ctype == 'text/plain':
            try:
                texts.append(part.get_content())
            except Exception:  # noqa: BLE001
                continue
        elif ctype == 'text/html':
            try:
                htmls.append(part.get_content())
            except Exception:  # noqa: BLE001
                continue
    text = '\n'.join(t for t in texts if t)
    html = '\n'.join(h for h in htmls if h)
    if not text and html:
        text = re.sub(r'<[^>]+>', ' ', html)
        text = re.sub(r'\s+', ' ', text).strip()
    return text, html, attachments


def _detail_from(raw, summary):
    text, html, attachments = _parse_body(raw)
    summary = dict(summary)
    summary['body_text'] = text
    summary['body_html'] = html
    summary['attachments'] = attachments
    # 피싱 판별용 헤더 메타 (표시/분류용, 원문 링크 클릭 없음)
    try:
        from email import policy as _policy
        _msg = email.message_from_bytes(raw, policy=_policy.default)
        def _hv(name):
            try:
                return str(_msg.get(name) or '').strip()
            except Exception:
                return ''
        summary['reply_to'] = _hv('Reply-To')
        summary['return_path'] = _hv('Return-Path')
        summary['auth_results'] = _hv('Authentication-Results')
        summary['received_spf'] = _hv('Received-SPF')
    except Exception:
        summary.setdefault('reply_to', '')
        summary.setdefault('return_path', '')
        summary.setdefault('auth_results', '')
        summary.setdefault('received_spf', '')
    return summary


def _find_num(m, uid):
    for num, u in _uid_map(m).items():
        if u == uid:
            return num
    return None


def fetch_by_uid(uid):
    with _LOCK:
        m = _connect()
        try:
            num = _find_num(m, uid)
            if num is None:
                return None
            sizes = _size_map(m)
            _, lines, _ = m.top(num, 0)
            head = BytesHeaderParser().parsebytes(b'\r\n'.join(lines) + b'\r\n\r\n')
            summary = _summary(num, uid, head, sizes.get(num, 0))
            _, body_lines, _ = m.retr(num)
            return _detail_from(b'\r\n'.join(body_lines), summary)
        finally:
            _close(m)


def delete_by_uid(uid):
    """서버에서 삭제 (DELE+QUIT). 되돌릴 수 없음."""
    with _LOCK:
        m = _connect()
        try:
            num = _find_num(m, uid)
            if num is None:
                return False
            m.dele(num)
            return True
        finally:
            try:
                m.quit()  # QUIT 커밋 → 삭제 반영
            except Exception:  # noqa: BLE001
                try:
                    m.close()
                except Exception:  # noqa: BLE001
                    pass


def fetch_and_delete(uids):
    """여러 UID를 한 POP3 세션으로 조회 후 서버에서 삭제.

    반환: 파싱된 상세 목록. 각 항목에 `_deleted`(삭제 성공 여부) 포함.
    """
    uids = [u for u in (uids or []) if u]
    if not uids:
        return []
    with _LOCK:
        m = _connect()
        try:
            num_by_uid = {u: n for n, u in _uid_map(m).items()}
            sizes = _size_map(m)
            out = []
            for uid in uids:
                num = num_by_uid.get(uid)
                if num is None:
                    continue
                try:
                    _, head_lines, _ = m.top(num, 0)
                    head = BytesHeaderParser().parsebytes(
                        b'\r\n'.join(head_lines) + b'\r\n\r\n')
                    summary = _summary(num, uid, head, sizes.get(num, 0))
                    _, body_lines, _ = m.retr(num)
                    detail = _detail_from(b'\r\n'.join(body_lines), summary)
                    detail['_deleted'] = False
                    try:
                        m.dele(num)
                        detail['_deleted'] = True
                    except Exception:  # noqa: BLE001
                        pass
                    out.append(detail)
                except Exception:  # noqa: BLE001
                    continue
            return out
        finally:
            try:
                m.quit()
            except Exception:  # noqa: BLE001
                try:
                    m.close()
                except Exception:  # noqa: BLE001
                    pass


def classify_priority(from_addr, subject, keywords):
    blob = (str(from_addr or '') + ' ' + str(subject or '')).lower()
    return any(k and k.lower() in blob for k in keywords)


_EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


def _valid_addr(addr):
    return bool(_EMAIL_RE.match(addr or ''))


def send_mail(to, subject, body, cc=None, in_reply_to=None, references=None):
    """관리자 계정으로 메일 발송/답장. 반환 (ok, error)."""
    c = _conf()
    to = (to or '').strip()
    cc = (cc or '').strip()
    subject = (subject or '').strip()
    if not _valid_addr(to):
        return False, '받는 사람 주소가 올바르지 않습니다.'
    if any(ch in (to + cc + subject) for ch in ('\r', '\n')):
        return False, '헤더에 줄바꿈을 넣을 수 없습니다.'
    cc_list = [a.strip() for a in cc.split(',') if a.strip()]
    if len(cc_list) > 10:
        return False, '참조가 너무 많습니다.'
    for a in cc_list:
        if not _valid_addr(a):
            return False, '참조 주소가 올바르지 않습니다: ' + a

    from_addr = c['from_addr'] or 'admin@unocum.kr'
    msg = MIMEText(body or '', 'plain', 'utf-8')
    msg['Subject'] = subject or '(제목 없음)'
    msg['From'] = from_addr
    msg['To'] = to
    if cc_list:
        msg['Cc'] = ', '.join(cc_list)
    msg['Message-ID'] = make_msgid(domain='unocum.kr')
    if in_reply_to:
        msg['In-Reply-To'] = in_reply_to
        msg['References'] = references or in_reply_to

    recipients = [to] + cc_list
    try:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        if hasattr(ssl, 'OP_LEGACY_SERVER_CONNECT'):
            ctx.options |= ssl.OP_LEGACY_SERVER_CONNECT
        ctx.minimum_version = ssl.TLSVersion.TLSv1
        ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        ctx.set_ciphers('DEFAULT:@SECLEVEL=0')
        if c['smtp_port'] == 465:
            server = smtplib.SMTP_SSL(c['smtp_host'], c['smtp_port'], timeout=10, context=ctx)
        else:
            server = smtplib.SMTP(c['smtp_host'], c['smtp_port'], timeout=10)
            server.ehlo()
            server.starttls(context=ctx)
            server.ehlo()
        server.login(c['smtp_user'], c['smtp_password'])
        server.sendmail(from_addr, recipients, msg.as_string())
        server.quit()
    except Exception as exc:  # noqa: BLE001
        try:
            from services.email_service import _log_email
            _log_email(to, subject, body, 'failed', exc)
        except Exception:  # noqa: BLE001
            pass
        return False, str(exc)[:300]

    try:
        from services.email_service import _log_email
        _log_email(to, subject, body, 'sent')
    except Exception:  # noqa: BLE001
        pass
    return True, None
