"""수치표고(DEM) — SRTM 1arc 타일에서 표고 조회

- 타일: N37E127 (경도 127~128, 위도 37~38) — 양평·여주 포함
- 최초 1회 자동 다운로드(약 13MB gz) 후 data/dem 에 보관
- 경사 계산용 (자전거 속도 보정)
"""
import gzip
import math
import os
import struct
import threading

_TILE = 'N37E127'
_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'dem')
_URL = f'https://s3.amazonaws.com/elevation-tiles-prod/skadi/N37/{_TILE}.hgt.gz'
_SIZE = 3601  # 1 arc-second
_LOCK = threading.Lock()
_DATA = {'t': None}


def _path():
    return os.path.join(_DIR, _TILE + '.hgt')


def _ensure():
    p = _path()
    if os.path.exists(p):
        return p
    os.makedirs(_DIR, exist_ok=True)
    try:
        import requests
        gz = p + '.gz'
        if not os.path.exists(gz):
            r = requests.get(_URL, timeout=180)
            if r.status_code != 200:
                return None
            with open(gz, 'wb') as f:
                f.write(r.content)
        with gzip.open(gz, 'rb') as src, open(p, 'wb') as dst:
            dst.write(src.read())
        try:
            os.remove(gz)
        except Exception:
            pass
        return p if os.path.exists(p) else None
    except Exception:
        return None


def _tile():
    if _DATA['t'] is not None:
        return _DATA['t']
    with _LOCK:
        if _DATA['t'] is not None:
            return _DATA['t']
        p = _ensure()
        if not p:
            _DATA['t'] = False
            return False
        with open(p, 'rb') as f:
            raw = f.read()
        if len(raw) != _SIZE * _SIZE * 2:
            _DATA['t'] = False
            return False
        _DATA['t'] = raw
        return raw


def elev(lat, lng):
    """표고(m). 타일 범위 밖/실패 시 None"""
    raw = _tile()
    if not raw:
        return None
    try:
        # 타일 원점: 북서(38N, 127E)
        x = (float(lng) - 127.0) * (_SIZE - 1)
        y = (38.0 - float(lat)) * (_SIZE - 1)
        if x < 0 or y < 0 or x >= _SIZE - 1 or y >= _SIZE - 1:
            return None
        x0, y0 = int(x), int(y)
        fx, fy = x - x0, y - y0

        def h(r, c):
            i = (r * _SIZE + c) * 2
            v = struct.unpack_from('>h', raw, i)[0]
            return v if v > -32768 else 0

        h00 = h(y0, x0); h01 = h(y0, x0 + 1)
        h10 = h(y0 + 1, x0); h11 = h(y0 + 1, x0 + 1)
        return (h00 * (1 - fx) + h01 * fx) * (1 - fy) + (h10 * (1 - fx) + h11 * fx) * fy
    except Exception:
        return None


def available():
    return bool(_tile())
