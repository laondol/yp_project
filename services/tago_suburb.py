"""TAGO 시외버스정보 — 터미널 목록 · 출/도착지 기반 운행정보

- 엔드포인트: https://apis.data.go.kr/1613000/SuburbsBusInfo
- 기능
  · GetCtyCodeList / GetSuberbsBusTrminlList → 터미널 목록 (30일 캐시)
  · GetStrtpntAlocFndSuberbsBusInfo → 출발·도착 터미널 간 운행편 (10분 캐시)
- 일일 한도: 기능별 10,000회 (GBIS와 별도)
- 좌표: ODsay/TAGO는 터미널 좌표를 주지 않으므로, 우리 서비스가 쓰는
  주요 터미널 좌표만 아래 표에 둔다(도보 접근 판정용).
"""
import os
import threading
import time
from datetime import datetime

from models import db, PublicDataCache

BASE = 'https://apis.data.go.kr/1613000/SuburbsBusInfo'
CACHE_TERM = 'tago_suburb_terminals_v1'
CACHE_DAYS = 30
_MIN_GAP = 0.12          # 초당 호출 제한 회피
_MAX_ACCESS_KM = 3.0     # 터미널 도보 접근 허용 거리
_MIN_DIRECT_KM = 10.0    # 이보다 가까우면 시외버스 후보 제외

_LOCK = threading.Lock()
_LAST = [0.0]
_DEP = {}
_DEP_TTL = 600            # 운행편 10분 캐시

# terminalId: (이름, 위도, 경도) — 도보 접근 판정에 쓰는 주요 터미널
TERMINALS = {
    'NAI1255901': ('양평', 37.4912, 127.5008),
    'NAI1263101': ('여주', 37.2903, 127.6353),
    'NAI2638201': ('원주', 37.3449, 127.9308),
    'NAI1737301': ('이천', 37.2722, 127.4350),
    'NAI1758501': ('안성', 37.0080, 127.2700),
    'NAI1349701': ('성남', 37.4452, 127.1270),
    'NAI0511601': ('동서울', 37.5346, 127.0946),
    'NAI0671801': ('서울남부', 37.4848, 126.9999),
    'NAI2224201': ('인천', 37.4412, 126.6997),
    'NAI1400601': ('안양', 37.3943, 126.9568),
    'NAI1454501': ('부천', 37.5035, 126.7660),
    'NAI2551901': ('강릉', 37.7540, 128.8760),
    'NAI2443501': ('춘천', 37.8813, 127.7160),
    'NAI2839701': ('청주', 36.6424, 127.4890),
    'NAI2736001': ('충주', 36.9706, 127.9324),
    'NAI2716501': ('제천', 37.1326, 128.1910),
    'NAI1174901': ('의정부', 37.7372, 127.0436),
    'NAI1223201': ('남양주', 37.6360, 127.2160),
    'NAI1791901': ('평택', 36.9921, 127.1129),
    'NAI1706301': ('용인', 37.2411, 127.1776),
    'NAI1009601': ('김포', 37.6153, 126.7156),
    'NAI1813701': ('오산', 37.1498, 127.0698),
    'NAI2482701': ('속초', 38.2069, 128.5931),
    'NAI2238201': ('인천공항1터미널', 37.4493, 126.4508),
    'NAI2238202': ('인천공항2터미널', 37.4690, 126.4334),
    'NAI0750501': ('김포공항', 37.5586, 126.7944),
}


def _key():
    return (os.getenv('TAGO_SUBURB_API_KEY') or os.getenv('GG_BUS_API_KEY') or '').strip()


def _haversine(lat1, lng1, lat2, lng2):
    import math
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _hm(t):
    """'HH:MM' 또는 'HHMM' → 분"""
    t = str(t or '').strip()
    try:
        if ':' in t:
            h, m = t.split(':')[:2]
            return int(h) * 60 + int(m)
        if len(t) == 4 and t.isdigit():
            return int(t[:2]) * 60 + int(t[2:])
    except Exception:
        pass
    return 0


def _tname(name):
    """터미널 표기 (이미 '터미널'/'공항'이면 그대로)"""
    if name.endswith('터미널') or '공항' in name:
        return name
    return name + '터미널'


def _min_hm(v):
    v = int(v) % (24 * 60)
    return f'{v // 60:02d}:{v % 60:02d}'


def _cache_get(key):
    row = PublicDataCache.query.filter_by(key=key).first()
    if not row or not row.fetched_at:
        return None
    from datetime import timedelta
    if datetime.now() - row.fetched_at > timedelta(days=CACHE_DAYS):
        return None
    import json
    try:
        return json.loads(row.payload or '[]')
    except Exception:
        return None


def _cache_set(key, rows):
    import json
    row = PublicDataCache.query.filter_by(key=key).first()
    payload = json.dumps(rows, ensure_ascii=False)
    if row:
        row.payload = payload
        row.fetched_at = datetime.now()
    else:
        db.session.add(PublicDataCache(key=key, payload=payload))
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()


def _get(path, params):
    """TAGO 호출 (초당 제한 회피, 실패 시 1회 재시도)"""
    import requests
    key = _key()
    if not key:
        return None
    for _ in range(2):
        with _LOCK:
            gap = time.time() - _LAST[0]
            if gap < _MIN_GAP:
                time.sleep(_MIN_GAP - gap)
            _LAST[0] = time.time()
        try:
            r = requests.get(BASE + path, params={'serviceKey': key, '_type': 'json', **params}, timeout=20)
            d = r.json()
        except Exception:
            time.sleep(0.6)
            continue
        if 'OpenAPI_ServiceResponse' in d:
            hdr = (d['OpenAPI_ServiceResponse'] or {}).get('cmmMsgHeader') or {}
            msg = str(hdr.get('errMsg') or '')
            if 'PER_SECOND' in msg or 'LIMITED' in msg:
                time.sleep(1.2)
                continue
            return None
        return d.get('response')
    return None


def _items(resp):
    if not resp:
        return []
    body = resp.get('body') or {}
    its = (body.get('items') or {}).get('item') or []
    if isinstance(its, dict):
        its = [its]
    return its or []


def terminals(force=False):
    """터미널 목록 (전국, 30일 캐시)"""
    if not force:
        hit = _cache_get(CACHE_TERM)
        if hit:
            return hit
    cities = _items(_get('/GetCtyCodeList', {'numOfRows': 300}))
    out = []
    for c in cities:
        cc = c.get('cityCode')
        for page in range(1, 8):
            rows = _items(_get('/GetSuberbsBusTrminlList',
                               {'numOfRows': 500, 'pageNo': page, 'cityCode': cc}))
            for x in rows:
                out.append({'id': x.get('terminalId'), 'name': x.get('terminalNm'),
                            'city': x.get('cityName') or c.get('cityName')})
            if len(rows) < 500:
                break
    if out:
        _cache_set(CACHE_TERM, out)
    return out


def departures(dep_id, arr_id, ymd):
    """출발·도착 터미널 간 운행편 (오름차순)"""
    ck = (dep_id, arr_id, ymd)
    hit = _DEP.get(ck)
    if hit and hit[0] + _DEP_TTL > time.time():
        return hit[1]
    rows = _items(_get('/GetStrtpntAlocFndSuberbsBusInfo',
                       {'numOfRows': 100, 'pageNo': 1,
                        'depTerminalId': dep_id, 'arrTerminalId': arr_id,
                        'depPlandTime': ymd}))
    out = []
    for x in rows:
        try:
            d = str(int(x.get('depPlandTime')))
            a = str(int(x.get('arrPlandTime')))
        except Exception:
            continue
        out.append({
            'dep': d[8:12], 'arr': a[8:12],
            'dep_date': d[:8], 'arr_date': a[:8],
            'charge': int(x.get('charge') or 0),
            'grade': x.get('gradeNm') or '',
            'route_id': x.get('routeId') or '',
        })
    out.sort(key=lambda r: r['dep'])
    _DEP[ck] = (time.time(), out)
    return out


def near_terminal(lat, lng, max_km=_MAX_ACCESS_KM):
    """가장 가까운 주요 터미널 (도보 접근 거리 이내)"""
    best = None
    for tid, (name, tlat, tlng) in TERMINALS.items():
        d = _haversine(lat, lng, tlat, tlng)
        if d <= max_km and (best is None or d < best['dist_km']):
            best = {'id': tid, 'name': name, 'lat': tlat, 'lng': tlng, 'dist_km': d}
    return best


def plan(flat, flng, tlat, tlng, arrival_min, date=None,
         from_name='출발지', to_name='도착지'):
    """출발지→도착지 시외버스 직통 후보 (도보 접근 + 운행편)"""
    a = near_terminal(flat, flng)
    b = near_terminal(tlat, tlng)
    if not a or not b or a['id'] == b['id']:
        return None
    direct_km = _haversine(a['lat'], a['lng'], b['lat'], b['lng'])
    if direct_km < _MIN_DIRECT_KM:
        return None

    day = (date or datetime.now().strftime('%Y-%m-%d')).replace('-', '')[:8]
    if len(day) != 8:
        day = datetime.now().strftime('%Y%m%d')
    rows = departures(a['id'], b['id'], day)
    if not rows:
        return None

    arrival_min = int(arrival_min) % (24 * 60)
    best, best_late = None, 0
    for r in rows:
        am = _hm(r['arr'])
        if r['arr_date'] > r['dep_date']:
            am += 24 * 60
        late = am - arrival_min
        if late <= 0 and (best is None or _hm(r['dep']) > _hm(best['dep'])):
            best, best_late = r, 0
    if best is None:
        best = min(rows, key=lambda r: _hm(r['arr']))
        best_late = _hm(best['arr']) + (24 * 60 if best['arr_date'] > best['dep_date'] else 0) - arrival_min

    dep_m = _hm(best['dep'])
    arr_m = _hm(best['arr']) + (24 * 60 if best['arr_date'] > best['dep_date'] else 0)
    ride = max(1, arr_m - dep_m)

    wa = 0 if a['dist_km'] <= 0.05 else max(1, int(round(a['dist_km'] / 4.5 * 60)) + 1)
    wb = 0 if b['dist_km'] <= 0.05 else max(1, int(round(b['dist_km'] / 4.5 * 60)) + 1)
    total = wa + ride + wb

    dep_hm = _min_hm(dep_m)
    an, bn = _tname(a['name']), _tname(b['name'])
    steps = []
    if a['dist_km'] > 0.05:
        steps.append({'mode': '🚶 도보', 'from': from_name, 'to': an,
                      'detail': f"터미널까지 {int(a['dist_km'] * 1000)}m", 'time_min': wa})
    steps.append({'mode': '🚌 시외버스', 'from': an, 'to': bn,
                  'detail': (f"{best['grade'] or '일반'} · {ride}분 · {best['charge']:,}원"
                             if best['charge'] else f"{best['grade'] or '일반'} · {ride}분"),
                  'time_min': ride, 'departure': dep_hm,
                  'bus_no': '', 'suburb': True, 'fare': best['charge']})
    if b['dist_km'] > 0.05:
        steps.append({'mode': '🚶 도보', 'from': bn, 'to': to_name,
                      'detail': f"도착지까지 {int(b['dist_km'] * 1000)}m", 'time_min': wb})
    return {
        'label': f"시외버스 {an}→{bn} {dep_hm} 출발 · {total}분",
        'steps': steps,
        'total_min': total,
        'distance_km': round(direct_km, 1),
        'estimated': False,
        'departure': _min_hm(dep_m - wa),
        'arrival': _min_hm(arr_m + wb),
        'late_min': int(max(0, best_late)),
        'service_date': f"{day[:4]}-{day[4:6]}-{day[6:8]}",
    }
