"""NAS 첨부파일 저장·복구·폐기 보관 공통 도우미 (SFTP 우선, FTP 호환).

- SFTP_HOST/SFTP_KEY_PATH 가 설정되어 있으면 SFTP(SSH 키)를 사용한다.
- 없으면 기존 FTP_ENABLED 설정으로 FTP를 사용한다.
- 새 첨부파일은 NAS에 백업하고, NAS_ONLY_ATTACHMENT_MB 이상이면 로컬 사본을 제거한다.
- 로컬에 없는 첨부파일은 NAS에서 스트리밍으로 제공한다.
- 삭제/폐기되는 파일은 NAS `archive/<날짜>/<분류>/`에 보관한 뒤 로컬에서 제거한다.
"""
import ftplib
import io
import mimetypes
import os
import posixpath
import threading
import time
from urllib.parse import quote

from flask import Response, current_app, stream_with_context


# ---------------------------------------------------------------- 설정
def _sftp_cfg():
    c = current_app.config
    host = (c.get('SFTP_HOST') or '').strip()
    key_path = (c.get('SFTP_KEY_PATH') or '').strip()
    if not host or not key_path:
        return None
    if not os.path.isabs(key_path):
        key_path = os.path.join(current_app.root_path, key_path)
    if not os.path.isfile(key_path):
        return None
    known = (c.get('SFTP_KNOWN_HOSTS') or '').strip()
    if known and not os.path.isabs(known):
        known = os.path.join(current_app.root_path, known)
    return {
        'host': host,
        'port': int(c.get('SFTP_PORT') or 22),
        'user': c.get('SFTP_USER') or '',
        'key_path': key_path,
        'passphrase': c.get('SFTP_KEY_PASSPHRASE') or None,
        'remote_dir': (c.get('SFTP_REMOTE_DIR') or c.get('FTP_REMOTE_DIR') or '/HDD1/unocum').strip(),
        'known_hosts': known if (known and os.path.isfile(known)) else '',
    }


def _ftp_cfg():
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


def sftp_available():
    return _sftp_cfg() is not None


def backend_available():
    return (_sftp_cfg() is not None) or (_ftp_cfg() is not None)


# ---------------------------------------------------------------- SFTP
_sftp_state = threading.local()


def _sftp_make_client(cfg):
    import paramiko
    cli = paramiko.SSHClient()
    if cfg.get('known_hosts'):
        cli.load_host_keys(cfg['known_hosts'])
        cli.set_missing_host_key_policy(paramiko.RejectPolicy())
    else:
        cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cli.connect(
        cfg['host'], port=cfg['port'], username=cfg['user'],
        key_filename=cfg['key_path'], passphrase=cfg.get('passphrase') or None,
        timeout=15, banner_timeout=15, auth_timeout=15,
        look_for_keys=False, allow_agent=False,
    )
    sftp = cli.open_sftp()
    return cli, sftp


def _sftp_conn(cfg):
    key = (cfg['host'], cfg['port'], cfg['user'], cfg['key_path'])
    cur = getattr(_sftp_state, 'conn', None)
    if cur and cur.get('key') == key:
        tr = cur['client'].get_transport()
        if tr is not None and tr.is_active():
            return cur['sftp']
        _sftp_reset()
    cli, sftp = _sftp_make_client(cfg)
    _sftp_state.conn = {'key': key, 'client': cli, 'sftp': sftp, 'dirs': set()}
    return sftp


def _sftp_reset():
    cur = getattr(_sftp_state, 'conn', None)
    _sftp_state.conn = None
    if not cur:
        return
    try:
        cur['sftp'].close()
    except Exception:
        pass
    try:
        cur['client'].close()
    except Exception:
        pass


def _sftp_remote(cfg, sub_dir='', filename=None):
    parts = [p for p in cfg['remote_dir'].strip('/').split('/') if p]
    if sub_dir:
        parts += [p for p in str(sub_dir).strip('/').split('/') if p]
    if filename:
        parts.append(filename)
    return '/' + '/'.join(parts)


def _sftp_ensure_dir(sftp, path):
    dirs = getattr(_sftp_state, 'conn', {}).get('dirs')
    if dirs is not None and path in dirs:
        return
    cur = ''
    for p in [x for x in path.strip('/').split('/') if x]:
        cur += '/' + p
        try:
            sftp.stat(cur)
        except IOError:
            try:
                sftp.mkdir(cur)
            except IOError:
                pass
    if dirs is not None:
        dirs.add(path)


def _sftp_upload(cfg, local_path, sub_dir):
    import paramiko
    remote = _sftp_remote(cfg, sub_dir, os.path.basename(local_path))
    parent = posixpath.dirname(remote)
    local_size = os.path.getsize(local_path)
    last_err = None
    for attempt in range(2):
        try:
            sftp = _sftp_conn(cfg)
            _sftp_ensure_dir(sftp, parent)
            sftp.put(local_path, remote, confirm=True)
            st = sftp.stat(remote)
            if int(st.st_size) != local_size:
                current_app.logger.warning('[SFTP] 업로드 크기 불일치: %s (%s != %s)',
                                          remote, st.st_size, local_size)
                return False
            return True
        except Exception as e:
            last_err = e
            _sftp_reset()
    try:
        current_app.logger.warning('[SFTP] 업로드 실패 %s: %s', remote, last_err)
    except Exception:
        pass
    return False


def _sftp_size(cfg, filename, sub_dir=''):
    remote = _sftp_remote(cfg, sub_dir, os.path.basename(filename))
    for attempt in range(2):
        try:
            sftp = _sftp_conn(cfg)
            return int(sftp.stat(remote).st_size)
        except IOError:
            return None
        except Exception:
            _sftp_reset()
    return None


def _sftp_read_bytes(cfg, filename, sub_dir=''):
    remote = _sftp_remote(cfg, sub_dir, os.path.basename(filename))
    for attempt in range(2):
        try:
            sftp = _sftp_conn(cfg)
            with sftp.open(remote, 'rb') as f:
                return io.BytesIO(f.read())
        except IOError:
            return None
        except Exception:
            _sftp_reset()
    return None


def _sftp_stream_generator(cfg, sub_dir, filename):
    cli = None
    sftp = None
    f = None
    try:
        cli, sftp = _sftp_make_client(cfg)
        remote = _sftp_remote(cfg, sub_dir, os.path.basename(filename))
        f = sftp.open(remote, 'rb')
        try:
            size = sftp.stat(remote).st_size
            if size and size > 512 * 1024:
                f.prefetch(size)
        except Exception:
            pass
        while True:
            chunk = f.read(64 * 1024)
            if not chunk:
                break
            yield chunk
    except Exception as e:
        try:
            current_app.logger.warning('[SFTP] 스트리밍 실패 %s/%s: %s', sub_dir, filename, e)
        except Exception:
            pass
    finally:
        if f is not None:
            try:
                f.close()
            except Exception:
                pass
        if sftp is not None:
            try:
                sftp.close()
            except Exception:
                pass
        if cli is not None:
            try:
                cli.close()
            except Exception:
                pass


# ---------------------------------------------------------------- FTP (legacy fallback)
def _ftp_connect(cfg):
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


def _ftp_close(ftp):
    if ftp is None:
        return
    try:
        ftp.quit()
    except Exception:
        try:
            ftp.close()
        except Exception:
            pass


def _ftp_enter(ftp, sub_dir, create=True):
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


def _ftp_upload(cfg, local_path, sub_dir):
    ftp = _ftp_connect(cfg)
    if not ftp:
        return False
    try:
        base = _ftp_enter(ftp, sub_dir)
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
        _ftp_close(ftp)


def _ftp_size(cfg, filename, sub_dir=''):
    ftp = _ftp_connect(cfg)
    if not ftp:
        return None
    try:
        base = _ftp_enter(ftp, sub_dir, create=False)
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
        _ftp_close(ftp)


def _ftp_read_bytes(cfg, filename, sub_dir=''):
    ftp = _ftp_connect(cfg)
    if not ftp:
        return None
    try:
        base = _ftp_enter(ftp, sub_dir, create=False)
        if base is None:
            return None
        buf = io.BytesIO()
        ftp.retrbinary('RETR ' + os.path.basename(filename), buf.write)
        buf.seek(0)
        return buf
    except Exception:
        return None
    finally:
        _ftp_close(ftp)


def _ftp_stream_generator(cfg, sub_dir, filename):
    ftp = None
    conn = None
    try:
        ftp = _ftp_connect(cfg)
        if not ftp:
            return
        base = _ftp_enter(ftp, sub_dir, create=False)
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
        _ftp_close(ftp)


# ---------------------------------------------------------------- 공통 API
def upload_file(local_path, sub_dir=''):
    """로컬 파일을 NAS로 업로드하고 크기까지 확인한다."""
    if not local_path or not os.path.isfile(local_path):
        return False
    s_cfg = _sftp_cfg()
    if s_cfg is not None:
        return _sftp_upload(s_cfg, local_path, sub_dir)
    f_cfg = _ftp_cfg()
    if f_cfg is not None:
        return _ftp_upload(f_cfg, local_path, sub_dir)
    return False


def file_size(filename, sub_dir=''):
    if not filename:
        return None
    s_cfg = _sftp_cfg()
    if s_cfg is not None:
        return _sftp_size(s_cfg, filename, sub_dir)
    f_cfg = _ftp_cfg()
    if f_cfg is not None:
        return _ftp_size(f_cfg, filename, sub_dir)
    return None


def read_bytes(filename, sub_dir=''):
    """NAS 파일 전체를 BytesIO로 읽는다. 없으면 None."""
    s_cfg = _sftp_cfg()
    if s_cfg is not None:
        return _sftp_read_bytes(s_cfg, filename, sub_dir)
    f_cfg = _ftp_cfg()
    if f_cfg is not None:
        return _ftp_read_bytes(f_cfg, filename, sub_dir)
    return None


def stream_response(filename, sub_dir='', mimetype=None, download_name=None, as_attachment=False):
    """NAS 파일을 HTTP Response로 스트리밍한다. 파일이 없으면 None."""
    if not backend_available():
        return None
    size = file_size(filename, sub_dir)
    if size is None:
        return None
    s_cfg = _sftp_cfg()
    if s_cfg is not None:
        gen = _sftp_stream_generator(s_cfg, sub_dir, filename)
    else:
        gen = _ftp_stream_generator(_ftp_cfg(), sub_dir, filename)
    fname = os.path.basename(filename)
    ctype = mimetype or mimetypes.guess_type(fname)[0] or 'application/octet-stream'
    resp = Response(stream_with_context(gen), mimetype=ctype)
    if size is not None and size >= 0:
        resp.headers['Content-Length'] = str(size)
    if download_name or as_attachment:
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
    if not backend_available():
        return True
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


def archive_directory(local_dir, remote_prefix):
    """디렉토리 내 파일을 NAS의 remote_prefix 아래로 모두 보관한다. 성공 여부 반환."""
    if not local_dir or not os.path.isdir(local_dir):
        return True
    if not backend_available():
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
    if not backend_available():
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
