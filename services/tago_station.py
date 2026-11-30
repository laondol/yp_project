"""TAGO 버스정류소정보 — 여주·양평 정류소 좌표

- 엔드포인트: https://apis.data.go.kr/1613000/BusSttnInfoInqireService
  · getCtyCodeList        도시코드
  · getSttnNoList         도시별 정류소 목록 (좌표 포함)
- nodeid 규칙: 'GGB' + BMS 정류소ID(9자리)  → 우리 station_id와 그대로 매칭
- 일일 한도: 10,000회 (GBIS와 별도)
- 캐시: PublicDataCache 30일
"""
import json
import os
import time
from datetime import datetime, timedelta

from models import db, PublicDataCache

BASE = 'https://apis.data.go.kr/1613000/BusSttnInfoInqireService'
CACHE_KEY = 'tago_stations_yeoju_yangpyeong_v1'
CACHE_DAYS = 30
CITY_CODES = (31320, 31380)   # 여주시, 양평군


def _key():
    return (os.getenv('TAGO_STATION_API_KEY') or os.getenv('GG_BUS_API_KEY') or '').strip()


def _cache_get():
    row = PublicDataCache.query.filter_by(key=CACHE_KEY).first()
    if not row or not row.fetched_at:
        return None
    if datetime.now() - row.fetched_at > timedelta(days=CACHE_DAYS):
        return None
    try:
        return json.loads(row.payload or '[]')
    except Exception:
        return None


def _cache_set(rows):
    row = PublicDataCache.query.filter_by(key=CACHE_KEY).first()
    payload = json.dumps(rows, ensure_ascii=False)
    if row:
        row.payload = payload
        row.fetched_at = datetime.now()
    else:
        db.session.add(PublicDataCache(key=CACHE_KEY, payload=payload))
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
            r = requests.get(f'{BASE}/{path}', params={'serviceKey': key, '_type': 'json', **params}, timeout=20)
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
            time.sleep(0.5)
    return []


def fetch(force=False):
    """여주·양평 정류소 목록 [{station_id, name, lat, lng, city_code}]"""
    if not force:
        hit = _cache_get()
        if hit:
            return hit
    out = []
    seen = set()
    for cc in CITY_CODES:
        for page in range(1, 8):
            items = _get('getSttnNoList', {'cityCode': cc, 'numOfRows': 1000, 'pageNo': page})
            for x in items:
                nid = str(x.get('nodeid') or '')
                sid = nid[3:] if nid.startswith('GGB') else nid
                if not sid or sid in seen:
                    continue
                try:
                    lat = float(x.get('gpslati'))
                    lng = float(x.get('gpslong'))
                except Exception:
                    continue
                if not (36.9 <= lat <= 38.0 and 126.5 <= lng <= 128.2):
                    continue
                seen.add(sid)
                out.append({
                    'station_id': sid, 'name': str(x.get('nodenm') or '')[:100],
                    'lat': lat, 'lng': lng, 'city_code': cc,
                })
            if len(items) < 1000:
                break
            time.sleep(0.2)
    if out:
        _cache_set(out)
    return out


def station_map(force=False):
    """{station_id: {name, lat, lng}}"""
    return {s['station_id']: s for s in fetch(force)}


def in_coverage(lat, lng):
    return 37.15 <= lat <= 37.75 and 127.2 <= lng <= 127.9


def stats():
    rows = fetch()
    yj = [r for r in rows if r['station_id'].startswith('237')]
    yp = [r for r in rows if r['station_id'].startswith('240')]
    return {'total': len(rows), 'yeoju': len(yj), 'yangpyeong': len(yp)}
