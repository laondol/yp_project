"""첨부파일 로컬/NAS 보관 정책.

- 큰 파일/오래된 파일은 NAS에 업로드(또는 기존 NAS 사본 확인) 후 로컬 사본을 제거한다.
- NAS 업로드/크기 확인이 실패하면 로컬 파일은 절대 지우지 않는다.
- 심사 중인 공유 글(share_reports의 draft/review/hold)은 worker가 로컬 파일을 읽으므로 유지한다.
"""
import os
import time

from flask import current_app
from services.nas_storage import backend_available, file_size, upload_file

_ACTIVE_SHARE_DIRS = (
    '/share_reports/draft/',
    '/share_reports/review/',
    '/share_reports/hold/',
)


def _iter_local_files():
    """(절대경로, NAS 원격 하위디렉토리) 목록을 순회한다."""
    attach = current_app.config.get('ATTACHMENT_FOLDER')
    upload = os.path.abspath(current_app.config.get('UPLOAD_FOLDER') or '')
    roots = []
    if attach and os.path.isdir(attach):
        roots.append(('attachment', os.path.abspath(attach)))
    if upload and os.path.isdir(upload):
        roots.append(('upload', upload))

    for kind, base in roots:
        for root, dirs, files in os.walk(base):
            for fn in files:
                full = os.path.join(root, fn)
                if not os.path.isfile(full):
                    continue
                if kind == 'attachment':
                    yield full, ''
                    continue
                rel = os.path.relpath(full, upload).replace(os.sep, '/')
                parts = rel.split('/')
                if parts[0] == 'general_files':
                    yield full, ''
                else:
                    d = os.path.dirname(rel)
                    yield full, ('' if d in ('.', '') else d)


def archive_local_attachments(dry_run=False):
    """큰 파일/오래된 파일을 NAS-only로 전환한다.

    Returns: dict(scanned, archived, skipped, errors, dry_run)
    """
    if not backend_available():
        return {'scanned': 0, 'archived': 0, 'skipped': 0, 'errors': 0, 'dry_run': dry_run, 'disabled': True}

    size_threshold = int(current_app.config.get('NAS_ONLY_ATTACHMENT_MB', 10)) * 1024 * 1024
    retention_days = int(current_app.config.get('LOCAL_ATTACHMENT_RETENTION_DAYS', 30))
    cutoff = time.time() - retention_days * 86400
    stats = {'scanned': 0, 'archived': 0, 'skipped': 0, 'errors': 0, 'dry_run': dry_run}

    for full, subdir in _iter_local_files():
        norm = full.replace(os.sep, '/')
        if any(p in norm for p in _ACTIVE_SHARE_DIRS):
            continue
        stats['scanned'] += 1
        try:
            st = os.stat(full)
            old_enough = st.st_mtime < cutoff
            large_enough = st.st_size >= size_threshold
            if not old_enough and not large_enough:
                continue

            fname = os.path.basename(full)
            remote_size = file_size(fname, subdir)
            if remote_size is None:
                # 아직 NAS에 없는 파일은 업로드 후 크기 확인
                if not dry_run:
                    if not upload_file(full, subdir):
                        stats['skipped'] += 1
                        continue
                    remote_size = file_size(fname, subdir)
                else:
                    stats['archived'] += 1
                    continue
            if remote_size is None or remote_size != st.st_size:
                stats['skipped'] += 1
                current_app.logger.warning(
                    '[ATTACHMENT-ARCHIVE] NAS 크기 불일치/확인불가, 로컬 유지: %s (%s != %s)',
                    fname, st.st_size, remote_size,
                )
                continue

            if dry_run:
                stats['archived'] += 1
                continue
            os.remove(full)
            stats['archived'] += 1
        except Exception as e:
            stats['errors'] += 1
            current_app.logger.warning('[ATTACHMENT-ARCHIVE] 실패 %s: %s', full, e)

    return stats
