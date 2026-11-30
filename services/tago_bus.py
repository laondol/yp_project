"""TAGO 버스노선정보 — 노선 목록·경유정류소 (여주·양평·이천)

- 엔드포인트: https://apis.data.go.kr/1613000/BusRouteInfoInqireService
  · getRouteNoList             도시별 노선 목록(첫차/막차 포함)
  · getRouteAcctoThrghSttnList 노선별 경유 정류소(좌표 포함)
- 일일 한도: 기능별 10,000회 (GBIS 1,000회와 별도)
- routeid/nodeid 규칙: 'GGB' + BMS ID → 우리 route_id/station_id와 그대로 매칭
- 여주시(31320)만으로는 11개뿐이라, 실제 노선이 등록된 이천시(31210)·양평군(31380)도 함께 조회한다.
"""
import os
import time
from datetime import datetime, timedelta

from models import db, PublicDataCache

BASE = 'https://apis.data.go.kr/1613000/BusRouteInfoInqireService'
CITY_CODES = (31210, 31320, 31380)   # 이천시, 여주시, 양평군
CACHE_DAYS = 7


def _key():
    return (os.getenv('TAGO_BUS_API_KEY') or os.getenv('GG_BUS_API_KEY') or '').strip()


def strip(v):
    """'GGB237000108' → '237000108'"""
    s = str(v or '')
    return s[3:] if s.startswith('GGB') else s


def _cache_key(city_code):
    return f'tago_bus_routes_v1:{city_code}'


def _cache_get(key, days=CACHE_DAYS):
    import json
    row = PublicDataCache.query.filter_by(key=key).first()
    if not row or not row.fetched_at:
        return None
    if datetime.now() - row.fetched_at > timedelta(days=days):
        return None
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
    import requests
    key = _key()
    if not key:
        return []
    for _ in range(3):
        try:
            r = requests.get(f'{BASE}/{path}', params={'serviceKey': key, '_type': 'json', **params}, timeout=25)
            if r.status_code != 200:
                time.sleep(0.4)
                continue
            d = r.json()
            if 'OpenAPI_ServiceResponse' in d:
                time.sleep(0.5)
                continue
            body = (d.get('response') or {}).get('body') or {}
            items = (body.get('items') or {}).get('item') or []
            if isinstance(items, dict):
                items = [items]
            return items
        except Exception:
            time.sleep(0.4)
    return []


def _hm(v):
    """'0600' / 2200 → '06:00' / '22:00'"""
    s = str(v or '').strip()
    if len(s) == 4 and s.isdigit():
        return f'{s[:2]}:{s[2:]}'
    if len(s) == 3 and s.isdigit():
        return f'0{s[0]}:{s[1:]}'
    return ''


def city_routes(city_code, force=False):
    """도시별 노선 목록 [{id, no, start, end, first, last, city}]"""
    if not force:
        hit = _cache_get(_cache_key(city_code))
        if hit:
            return hit
    items = _get('getRouteNoList', {'cityCode': city_code, 'numOfRows': 1000})
    out = []
    for x in items:
        rid = strip(x.get('routeid'))
        if not rid:
            continue
        out.append({
            'id': rid,
            'no': str(x.get('routeno') or ''),
            'start': str(x.get('startnodenm') or ''),
            'end': str(x.get('endnodenm') or ''),
            'first': _hm(x.get('startvehicletime')),
            'last': _hm(x.get('endvehicletime')),
            'city': city_code,
        })
    if out:
        _cache_set(_cache_key(city_code), out)
    return out


def all_routes(force=False):
    seen = set()
    out = []
    for cc in CITY_CODES:
        for r in city_routes(cc, force):
            if r['id'] in seen:
                continue
            seen.add(r['id'])
            out.append(r)
    return out


def stops(route_id, city_code):
    """노선 경유 정류소 [{seq, station_id, name, lat, lng}]"""
    items = _get('getRouteAcctoThrghSttnList',
                 {'cityCode': city_code, 'routeId': 'GGB' + str(route_id), 'numOfRows': 1000})
    out = []
    for x in items:
        try:
            lat = float(x.get('gpslati'))
            lng = float(x.get('gpslong'))
            seq = int(x.get('nodeord') or 0)
        except Exception:
            continue
        sid = strip(x.get('nodeid'))
        if not sid or not lat or not lng:
            continue
        out.append({'seq': seq, 'station_id': sid,
                    'name': str(x.get('nodenm') or '')[:100], 'lat': lat, 'lng': lng})
    out.sort(key=lambda s: s['seq'])
    return out
