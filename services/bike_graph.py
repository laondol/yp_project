"""자전거 경로 탐색 (내 자전거) — OSM 자전거도로 기반

- 데이터: OpenStreetMap `highway=cycleway` (양평·여주 회랑), 30일 캐시
- 방식: 도로 선형을 노드 그래프로 만들어 다익스트라 최단경로
- 속도: 전용도로 15km/h, 격자/일반 12km/h, 보행겸용 9km/h
- 접근/이탈: 출발지·도착지에서 가장 가까운 자전거도로까지 도보
- 경사: DEM 미연동 시 0 (추후 확장 지점)
"""
import heapq
import json
import math
import os
import time
from datetime import datetime, timedelta

from models import db, PublicDataCache

OVERPASS = 'https://overpass-api.de/api/interpreter'
BBOX = (37.25, 127.38, 37.55, 127.72)   # 양평↔여주 회랑
CACHE_KEY = 'bike_osm_roads_v2'
CACHE_DAYS = 30
_SNAP = 6        # 좌표 반올림(약 0.1m)
_MAX_ACCESS_KM = 1.2
_MAX_ROUTE_KM = 45.0
_MEM = {'at': 0.0, 'g': None}
_MEM_TTL = 3600


def _dist_km(lat1, lng1, lat2, lng2):
    try:
        r = 6371.0
        p1, p2 = math.radians(lat1), math.radians(lat2)
        dp = p2 - p1
        dl = math.radians(lng2 - lng1)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return 2 * r * math.asin(math.sqrt(a))
    except Exception:
        return 1e9


def _speed(highway, name):
    h = (highway or '').lower()
    n = (name or '')
    if 'cycleway' in h:
        return 17.0
    if h in ('path', 'track'):
        return 13.0
    if h in ('footway', 'pedestrian', 'steps'):
        return 8.0
    if h in ('tertiary', 'secondary'):
        return 18.0
    if '자전거' in n:
        return 14.0
    return 13.0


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


def fetch_ways(force=False):
    """OSM 자전거도로 선형 (30일 캐시)"""
    if not force:
        cached = _cache_get()
        if cached:
            return cached
    s, w, n, e = BBOX
    q = f'''[out:json][timeout:180];
way["highway"~"^(cycleway|path|track|residential|unclassified|living_street|tertiary|secondary)$"]["bicycle"!="no"]["access"!="private"]({s},{w},{n},{e});
out geom;'''
    try:
        import requests
        r = requests.post(OVERPASS, data={'data': q}, timeout=120,
                          headers={'User-Agent': 'unocum-bike/1.0'})
        if r.status_code != 200:
            return _cache_get() or []
        data = r.json()
        rows = []
        for el in data.get('elements') or []:
            geom = el.get('geometry') or []
            if len(geom) < 2:
                continue
            tags = el.get('tags') or {}
            rows.append({
                'id': el.get('id'),
                'name': tags.get('name') or '',
                'highway': tags.get('highway') or '',
                'pts': [[float(p['lat']), float(p['lon'])] for p in geom if p.get('lat') and p.get('lon')],
            })
        if rows:
            _cache_set(rows)
        return rows
    except Exception:
        return _cache_get() or []


def build_graph(force=False):
    """자전거도로 노드/간선 그래프 (1시간 메모리 캐시)"""
    now = time.time()
    if not force and _MEM['g'] and now - _MEM['at'] < _MEM_TTL:
        return _MEM['g']
    ways = fetch_ways(force)
    nodes = {}
    adj = {}
    endpoints = set()

    def nid(lat, lng):
        k = (round(lat, _SNAP), round(lng, _SNAP))
        if k not in nodes:
            nodes[k] = (lat, lng)
            adj.setdefault(k, [])
        return k

    for w in ways:
        pts = w.get('pts') or []
        prev = None
        first_key = None
        for (la, lo) in pts:
            k = nid(la, lo)
            if prev is not None and prev != k:
                a, b = nodes[prev], nodes[k]
                km = _dist_km(a[0], a[1], b[0], b[1])
                if km <= 0:
                    continue
                sp = _speed(w.get('highway'), w.get('name'))
                mins = max(0.001, km / sp * 60)
                if (w.get('highway') or '') != 'cycleway':
                    mins *= 1.05   # 일반도로는 약간 불리하게 (자전거도로 우선)
                adj[prev].append((k, km, mins, w.get('name') or '', w.get('highway') or ''))
                adj[k].append((prev, km, mins, w.get('name') or '', w.get('highway') or ''))
            if first_key is None:
                first_key = k
            prev = k
        if first_key is not None:
            endpoints.add(first_key)
            endpoints.add(prev)

    # 인접 노드 연결 (도로끼리 이어지는 지점, 30m 이내)
    cell = 0.0005   # 약 55m
    grid = {}
    for k, (la, lo) in nodes.items():
        grid.setdefault((int(la / cell), int(lo / cell)), []).append(k)
    linked = 0
    for k in endpoints:
        la, lo = nodes[k]
        cx, cy = int(la / cell), int(lo / cell)
        cand = []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                cand.extend(grid.get((cx + dx, cy + dy), []))
        near = []
        for v in cand:
            if v == k:
                continue
            vla, vlo = nodes[v]
            d = _dist_km(la, lo, vla, vlo)
            if d <= 0.04:
                near.append((d, v))
        near.sort()
        for d, v in near[:4]:
            adj[k].append((v, d, max(0.01, d / 10.0 * 60), '', 'junction'))
            linked += 1

    g = {'nodes': nodes, 'adj': adj, 'ways': len(ways), 'built': time.time(), 'links': linked}
    _MEM['g'] = g
    _MEM['at'] = time.time()
    return g


def _nearest(g, lat, lng):
    best, bk = 1e9, None
    for k, (la, lo) in g['nodes'].items():
        d = _dist_km(lat, lng, la, lo)
        if d < best:
            best, bk = d, k
    return bk, best


def route(from_lat, from_lng, to_lat, to_lng):
    """자전거 경로 {km, min, access_km, egress_km, names, highway} 또는 None"""
    g = build_graph()
    if not g['adj']:
        return None
    a, da = _nearest(g, from_lat, from_lng)
    b, db = _nearest(g, to_lat, to_lng)
    if not a or not b or da > _MAX_ACCESS_KM or db > _MAX_ACCESS_KM:
        return None
    if a == b:
        return None

    dist = {a: 0.0}
    prev = {}
    pq = [(0.0, a)]
    while pq:
        dcur, u = heapq.heappop(pq)
        if u == b:
            break
        if dcur > dist.get(u, 1e18):
            continue
        for (v, km, mins, name, hw) in g['adj'].get(u, []):
            nd = dcur + mins
            if nd < dist.get(v, 1e18):
                dist[v] = nd
                prev[v] = (u, km, name, hw)
                heapq.heappush(pq, (nd, v))
    if b not in dist:
        return None

    # 경로 복원
    path = []
    cur = b
    while cur != a:
        p = prev.get(cur)
        if not p:
            return None
        u, km, name, hw = p
        path.append((u, cur, km, name, hw))
        cur = u
    path.reverse()
    total_km = sum(p[2] for p in path)
    if total_km <= 0 or total_km > _MAX_ROUTE_KM:
        return None

    # 경사 보정 (SRTM DEM)
    total_min = 0.0
    ascent = descent = 0.0
    max_grade = 0.0
    have_dem = False
    try:
        from services import dem
        have_dem = dem.available()
    except Exception:
        dem = None
        have_dem = False

    prev_ele = None
    for (u, v, km, name, hw) in path:
        base = km / max(6.0, _speed(hw, name)) * 60
        factor = 1.0
        if dem is not None and have_dem:
            la, lo = g['nodes'][v]
            ele = dem.elev(la, lo)
            if ele is not None:
                if prev_ele is not None and km > 0.005:
                    d = ele - prev_ele
                    grade = max(-0.15, min(0.15, d / (km * 1000.0)))
                    max_grade = max(max_grade, abs(grade))
                    if d > 0:
                        ascent += d
                        factor = 1.0 + grade * 8.0
                    else:
                        descent += -d
                        factor = max(0.75, 1.0 + grade * 4.0)
                prev_ele = ele
        total_min += base * factor if factor != 1.0 else base

    total_min = int(round(total_min)) + 2
    names = []
    for p in path:
        if p[3] and p[3] not in names:
            names.append(p[3])
    hw = max({p[4] for p in path if p[4]}, key=lambda h: sum(1 for p in path if p[4] == h)) if any(p[4] for p in path) else ''
    return {
        'km': round(total_km, 1),
        'min': int(round(total_min)) + 2,
        'access_km': round(da, 2),
        'egress_km': round(db, 2),
        'names': names[:3],
        'highway': hw,
        'points': len(path),
        'ascent_m': int(round(ascent)),
        'descent_m': int(round(descent)),
        'max_grade_pct': round(max_grade * 100, 1),
        'dem': bool(have_dem),
    }


def stats():
    g = build_graph()
    return {'ways': g.get('ways', 0), 'nodes': len(g['nodes']), 'edges': sum(len(v) for v in g['adj'].values()) // 2}
