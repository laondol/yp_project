"""TAGO 고속버스정보 — 여주 ↔ 서울경부

- 엔드포인트: https://apis.data.go.kr/1613000/ExpBusInfo
  · GetStrtpntAlocFndExpbusInfo  출/도착지기반 고속버스 운행정보
- 일일 한도: 10,000회 (GBIS·시외버스와 별도)
- 여주(NAEK140) ↔ 서울경부(NAEK010): 1일 23회, 70분, 8,600원(우등)
- 터미널 좌표는 API가 주지 않으므로 아래 표 사용
"""
import json
import os
import time
from datetime import datetime

from models import db, PublicDataCache

BASE = 'https://apis.data.go.kr/1613000/ExpBusInfo'
_MIN_GAP = 0.12
_MAX_ACCESS_KM = 3.0
_MIN_DIRECT_KM = 10.0
_LOCK = __import__('threading').Lock()
_LAST = [0.0]
_DEP = {}
_DEP_TTL = 600

# terminalId: (이름, 위도, 경도)
TERMINALS = {
    'NAEK140': ('여주', 37.2903, 127.6353),
    'NAEK010': ('서울경부', 37.5049, 127.0048),
}


def _key():
    return (os.getenv('TAGO_EXPRESS_API_KEY') or os.getenv('GG_BUS_API_KEY') or '').strip()


def _haversine(lat1, lng1, lat2, lng2):
    import math
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _hm(t):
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


def _min_hm(v):
    v = int(v) % (24 * 60)
    return f'{v // 60:02d}:{v % 60:02d}'


def _tname(name):
    if name.endswith('터미널') or '공항' in name:
        return name
    return name + '터미널'


def _get(params):
    import requests
    key = _key()
    if not key:
        return []
    for _ in range(3):
        with _LOCK:
            gap = time.time() - _LAST[0]
            if gap < _MIN_GAP:
                time.sleep(_MIN_GAP - gap)
            _LAST[0] = time.time()
        try:
            r = requests.get(BASE + '/GetStrtpntAlocFndExpbusInfo',
                             params={'serviceKey': key, '_type': 'json', 'numOfRows': 100, **params}, timeout=20)
            d = r.json()
        except Exception:
            time.sleep(0.6)
            continue
        if 'OpenAPI_ServiceResponse' in d:
            time.sleep(1.0)
            continue
        body = (d.get('response') or {}).get('body') or {}
        its = (body.get('items') or {}).get('item') or []
        if isinstance(its, dict):
            its = [its]
        return its
    return []


def departures(dep_id, arr_id, ymd):
    ck = (dep_id, arr_id, ymd)
    hit = _DEP.get(ck)
    if hit and hit[0] + _DEP_TTL > time.time():
        return hit[1]
    rows = _get({'depTerminalId': dep_id, 'arrTerminalId': arr_id, 'depPlandTime': ymd})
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
        })
    out.sort(key=lambda r: r['dep'])
    _DEP[ck] = (time.time(), out)
    return out


def near_terminal(lat, lng, max_km=_MAX_ACCESS_KM):
    best = None
    for tid, (name, tlat, tlng) in TERMINALS.items():
        d = _haversine(lat, lng, tlat, tlng)
        if d <= max_km and (best is None or d < best['dist_km']):
            best = {'id': tid, 'name': name, 'lat': tlat, 'lng': tlng, 'dist_km': d}
    return best


def plan(flat, flng, tlat, tlng, arrival_min, date=None,
         from_name='출발지', to_name='도착지'):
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
    steps.append({'mode': '🚌 고속버스', 'from': an, 'to': bn,
                  'detail': (f"{best['grade'] or '일반'} · {ride}분 · {best['charge']:,}원"
                             if best['charge'] else f"{best['grade'] or '일반'} · {ride}분"),
                  'time_min': ride, 'departure': dep_hm,
                  'bus_no': '', 'express': True, 'fare': best['charge']})
    if b['dist_km'] > 0.05:
        steps.append({'mode': '🚶 도보', 'from': bn, 'to': to_name,
                      'detail': f"도착지까지 {int(b['dist_km'] * 1000)}m", 'time_min': wb})
    return {
        'label': f"고속버스 {an}→{bn} {dep_hm} 출발 · {total}분",
        'steps': steps,
        'total_min': total,
        'distance_km': round(direct_km, 1),
        'estimated': False,
        'departure': _min_hm(dep_m - wa),
        'arrival': _min_hm(arr_m + wb),
        'late_min': int(max(0, best_late)),
        'service_date': f"{day[:4]}-{day[4:6]}-{day[6:8]}",
    }
