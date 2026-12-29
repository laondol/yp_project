"""NAS(FTP) 첨부파일 저장·복구·폐기 보관 공통 도우미.

- 새 첨부파일은 NAS에 백업하고, NAS_ONLY_ATTACHMENT_MB 이상이면 로컬 사본을 제거한다.
- 로컬에 없는 첨부파일은 NAS에서 스트리밍으로 제공한다.
- 삭제/폐기되는 파일은 NAS `archive/<날짜>/<분류>/`에 보관한 뒤 로컬에서 제거한다.
"""
import ftplib
import mimetypes
import os
import shutil
import time

from flask import Response, current_app, stream_with_context


def _cfg():
    c = current_app.config
    if not c.get('FTP_ENABLED'):
        return None
    host = (c.get('FTP_HOST') or '').strip()
    if not host:
        return None
    return {
        'host': host,
        'port': int(c.get('FTP_PORT') or 21),
        'user': c.get('FTP_USER') or '',
        'pass': c.get('FTP_PASS') or '',
        'remote_dir': (c.get('FTP_REMOTE_DIR') or '/').strip(),
        'use_tls': bool(c.get('FTP_USE_TLS', False)),
    }


def _connect(cfg):
    try:
        ftp = ftplib.FTP_TLS() if cfg['use_tls'] else ftplib.FTP()
        ftp.connect(cfg['host'], cfg['port'], timeout=10)
        ftp.login(cfg['user'], cfg['pass'])
        if cfg['use_tls']:
            ftp.prot_p()
        ftp.set_pasv(True)
        rdir = cfg['remote_dir']
        if rdir and rdir not in ('/', ''):
            parts = [p for p in rdir.split('/') if p]
            try:
                ftp.cwd(rdir)
            except ftplib.error_perm:
                ftp.cwd('/')
                for p in parts:
                    try:
                        ftp.cwd(p)
                    except ftplib.error_perm:
                        ftp.mkd(p)
                        ftp.cwd(p)
        return ftp
    except Exception as e:
        try:
            current_app.logger.warning('[NAS] FTP 연결 실패: %s', e)
        except Exception:
            pass
        return None


def _close(ftp):
    if ftp is None:
        return
    try:
        ftp.quit()
    except Exception:
        try:
            ftp.close()
        except Exception:
            pass


def _enter_subdir(ftp, sub_dir, create=True):
    base = ftp.pwd()
    if sub_dir:
        for p in [x for x in str(sub_dir).split('/') if x]:
            try:
                ftp.cwd(p)
            except ftplib.error_perm:
                if not create:
                    try:
                        ftp.cwd(base)
                    except Exception:
                        pass
                    return None
                try:
                    ftp.mkd(p)
                    ftp.cwd(p)
                except Exception:
                    try:
                        ftp.cwd(base)
                    except Exception:
                        pass
                    return None
    return base


def upload_file(local_path, sub_dir=''):
    """로컬 파일을 NAS로 업로드하고 크기까지 확인한다."""
    cfg = _cfg()
    if not cfg:
        return False
    if not local_path or not os.path.isfile(local_path):
        return False
    ftp = _connect(cfg)
    if not ftp:
        return False
    try:
        base = _enter_subdir(ftp, sub_dir)
        if base is None:
            return False
        fname = os.path.basename(local_path)
        local_size = os.path.getsize(local_path)
        with open(local_path, 'rb') as f:
            ftp.storbinary('STOR ' + fname, f)
        try:
            ftp.voidcmd('TYPE I')
            remote_size = ftp.size(fname)
        except Exception:
            remote_size = None
        if remote_size is not None and int(remote_size) != local_size:
            current_app.logger.warning('[NAS] 업로드 크기 불일치: %s (%s != %s)',
                                      fname, remote_size, local_size)
            return False
        return True
    except Exception as e:
        try:
            current_app.logger.warning('[NAS] 업로드 실패 %s: %s', local_path, e)
        except Exception:
            pass
        return False
    finally:
        _close(ftp)


def file_size(filename, sub_dir=''):
    cfg = _cfg()
    if not cfg or not filename:
        return None
    ftp = _connect(cfg)
    if not ftp:
        return None
    try:
        base = _enter_subdir(ftp, sub_dir, create=False)
        if base is None:
            return None
        ftp.voidcmd('TYPE I')
        size = ftp.size(os.path.basename(filename))
        return int(size) if size is not None else None
    except ftplib.error_perm:
        return None
    except Exception:
        return None
    finally:
        _close(ftp)


def _stream_generator(cfg, sub_dir, filename):
    ftp = None
    conn = None
    try:
        ftp = _connect(cfg)
        if not ftp:
            return
        base = _enter_subdir(ftp, sub_dir, create=False)
        if base is None:
            return
        ftp.voidcmd('TYPE I')
        conn = ftp.transfercmd('RETR ' + os.path.basename(filename))
        while True:
            chunk = conn.recv(64 * 1024)
            if not chunk:
                break
            yield chunk
        conn.close()
        conn = None
        ftp.voidresp()
    except Exception as e:
        try:
            current_app.logger.warning('[NAS] 스트리밍 실패 %s/%s: %s', sub_dir, filename, e)
        except Exception:
            pass
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        _close(ftp)


def stream_response(filename, sub_dir='', mimetype=None, download_name=None, as_attachment=False):
    """NAS 파일을 HTTP Response로 스트리밍한다. 파일이 없으면 None."""
    cfg = _cfg()
    if not cfg:
        return None
    size = file_size(filename, sub_dir)
    if size is None:
        return None
    fname = os.path.basename(filename)
    ctype = mimetype or mimetypes.guess_type(fname)[0] or 'application/octet-stream'
    resp = Response(stream_with_context(_stream_generator(cfg, sub_dir, filename)),
                    mimetype=ctype)
    if size is not None and size >= 0:
        resp.headers['Content-Length'] = str(size)
    if download_name or as_attachment:
        from urllib.parse import quote
        dn = download_name or fname
        disp = 'attachment' if as_attachment else 'inline'
        resp.headers['Content-Disposition'] = f"{disp}; filename*=UTF-8''{quote(dn)}"
    resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
    return resp


def infer_subdir(local_path):
    """로컬 업로드 경로에서 NAS 원격 하위 디렉토리를 추정한다."""
    if not local_path:
        return ''
    root = os.path.abspath(current_app.root_path)
    p = os.path.abspath(local_path)
    upload = os.path.abspath(current_app.config.get('UPLOAD_FOLDER') or os.path.join(root, 'static', 'uploads'))
    attach = current_app.config.get('ATTACHMENT_FOLDER')
    attach = os.path.abspath(attach) if attach else None
    if attach and (p == attach or p.startswith(attach + os.sep)):
        return ''
    if p == upload or p.startswith(upload + os.sep):
        rel = os.path.relpath(p, upload).replace(os.sep, '/')
        if rel.startswith('general_files/'):
            return ''
        d = os.path.dirname(rel)
        return '' if d in ('.', '') else d
    return None


def store_upload(local_path, sub_dir=None, move_if_large=True):
    """업로드 파일을 NAS로 보관한다.

    - NAS 백업 성공 + 파일이 NAS_ONLY_ATTACHMENT_MB 이상이면 로컬 사본 제거(NAS-only).
    - NAS 비활성/실패 시 로컬 파일 유지.
    반환: NAS 백업 성공 여부.
    """
    if not local_path or not os.path.isfile(local_path):
        return False
    if sub_dir is None:
        sub_dir = infer_subdir(local_path)
        if sub_dir is None:
            sub_dir = ''
    if not upload_file(local_path, sub_dir):
        return False
    if move_if_large:
        try:
            threshold = int(current_app.config.get('NAS_ONLY_ATTACHMENT_MB', 10)) * 1024 * 1024
        except Exception:
            threshold = 10 * 1024 * 1024
        if os.path.getsize(local_path) >= threshold:
            rsize = file_size(os.path.basename(local_path), sub_dir)
            if rsize is not None and rsize == os.path.getsize(local_path):
                try:
                    os.remove(local_path)
                except Exception as e:
                    current_app.logger.warning('[NAS] 로컬 삭제 실패 %s: %s', local_path, e)
    return True


def archive_discard(local_path, category=None):
    """폐기(삭제) 전 파일을 NAS archive/<날짜>/<분류>/ 에 보관한다.

    반환 True: 로컬 삭제 가능(보관 성공 또는 NAS 비활성), False: NAS 보관 실패(로컬 유지 권장).
    """
    if not local_path or not os.path.exists(local_path):
        return True
    cfg = _cfg()
    if not cfg:
        return True  # NAS 미사용 환경에서는 기존처럼 삭제 허용
    if category is None:
        sub = infer_subdir(local_path) or ''
        category = sub.split('/')[0] if sub else 'other'
    category = str(category).strip('/').replace('..', '_') or 'other'
    now = time.localtime()
    archive_sub = f"archive/{time.strftime('%Y%m%d', now)}/{category}"
    if not upload_file(local_path, archive_sub):
        current_app.logger.warning('[NAS-ARCHIVE] 보관 실패로 로컬 파일 유지: %s', local_path)
        return False
    rsize = file_size(os.path.basename(local_path), archive_sub)
    try:
        lsize = os.path.getsize(local_path)
    except Exception:
        lsize = -1
    if rsize is not None and rsize != lsize:
        current_app.logger.warning('[NAS-ARCHIVE] 크기 불일치로 로컬 유지: %s (%s != %s)',
                                  local_path, rsize, lsize)
        return False
    try:
        os.remove(local_path)
    except Exception as e:
        current_app.logger.warning('[NAS-ARCHIVE] 로컬 삭제 실패 %s: %s', local_path, e)
        return False
    return True


def archive_directory(local_dir, remote_prefix):
    """디렉토리 내 파일을 NAS의 remote_prefix 아래로 모두 보관한다. 성공 여부 반환."""
    if not local_dir or not os.path.isdir(local_dir):
        return True
    cfg = _cfg()
    if not cfg:
        return True
    base = os.path.abspath(local_dir)
    for root, _dirs, files in os.walk(base):
        for fn in files:
            fp = os.path.join(root, fn)
            rel = os.path.relpath(fp, base).replace(os.sep, '/')
            sub = remote_prefix.rstrip('/')
            rel_dir = os.path.dirname(rel)
            if rel_dir:
                sub = sub + '/' + rel_dir
            if not upload_file(fp, sub):
                return False
            rsize = file_size(fn, sub)
            if rsize is not None and rsize != os.path.getsize(fp):
                return False
    return True


_STATIC_CATEGORY_FALLBACKS = (
    'share_reports', 'share_reports/rejected', 'share_reports/approved',
    'share_reports/draft', 'share_reports/review', 'share_reports/hold',
    'post_images', 'profiles', 'legal', 'psycho', 'epub_media', 'ramp',
    'news', 'message_images', 'joguk', 'village_msg', 'village_members',
    'village_map', 'village_event_files',
)


def static_fallback_response(request_path):
    """로컬 static/uploads 에 없는 파일을 NAS에서 찾아 스트리밍 응답을 반환."""
    if not request_path.startswith('/static/uploads/'):
        return None
    if request_path.startswith('/static/uploads/general_files'):
        return None
    rel = request_path[len('/static/uploads/'):]
    if not rel or '..' in rel.split('/'):
        return None
    local = os.path.join(current_app.root_path, request_path.lstrip('/'))
    if os.path.isfile(local):
        return None
    fname = os.path.basename(rel)
    if not fname:
        return None
    rel_dir = os.path.dirname(rel)
    candidates = []
    if rel_dir:
        candidates.append(rel_dir)
        candidates.append(rel_dir.split('/')[0])
    candidates.extend(_STATIC_CATEGORY_FALLBACKS)
    seen = set()
    for sub in candidates:
        if sub in seen:
            continue
        seen.add(sub)
        if file_size(fname, sub) is not None:
            return stream_response(fname, sub)
    return None


def archive_and_remove(local_path, category=None):
    """폐기 파일을 NAS archive에 보관한 뒤 로컬에서 제거한다.

    NAS 보관 실패 시 로컬 파일을 남긴다.
    """
    if not local_path or not os.path.exists(local_path):
        return True
    ok = archive_discard(local_path, category)
    if not ok:
        return False
    if os.path.exists(local_path):
        try:
            os.remove(local_path)
        except Exception as e:
            try:
                current_app.logger.warning('[NAS-ARCHIVE] 로컬 삭제 실패 %s: %s', local_path, e)
            except Exception:
                pass
            return False
    return True
