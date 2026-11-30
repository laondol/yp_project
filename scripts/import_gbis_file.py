"""경기도 버스 노선·정류소 파일 일괄 적재 (API 한도 소모 없음)

공공데이터포털 **파일데이터**를 내려받아(1회) 그대로 적재한다.
- 경기도_버스 노선 경유정류소 정보 (data.go.kr/data/15124068/fileData.do)
- 경기도_버스 노선 인가정보       (data.go.kr/data/15123951/fileData.do)
- GBIS 정류소/노선 파일(txt)도 동일 형식이면 사용 가능

사용법 (서버/로컬 컨테이너):
  docker exec -i yp_flask python3 /yp_project/scripts/import_gbis_file.py \\
      /yp_project/data/gbis/route_station.csv [--dry-run]

  파일은 호스트에서 `docker cp` 또는 마운트 경로(data/gbis)에 넣으면 된다.

특징
- 외부 API 호출 0회 (일일 한도와 무관)
- 양평·여주 커버리지에 해당하는 행만 적재
- upDown(상/하행)이 있으면 방향별 노선으로 분리 저장
- 이미 있는 노선은 교체(정류소 목록), 노선 메타는 유지
"""
import csv
import io
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from run import app
from models import db, GbisRoute, GbisRouteStop

COVERAGE = (37.18, 37.70, 127.27, 127.85)  # 양평+여주

ROUTE_ID_KEYS = ('routeid', '노선id', '노선아이디', '노선_id')
ROUTE_NAME_KEYS = ('routename', '노선번호', '노선명', '노선')
START_KEYS = ('startstationname', '기점정류소명', '기점', '기점명')
END_KEYS = ('endstationname', '종점정류소명', '종점', '종점명')
UPDOWN_KEYS = ('updown', '상하행', '방향')
SEQ_KEYS = ('staorder', '정류소순번', '순번', '정류장순번', 'seq')
STATION_ID_KEYS = ('stationid', '정류소id', '정류소아이디', '정류장id')
STATION_NAME_KEYS = ('stationname', '정류소명', '정류장명', '정류소')
X_KEYS = ('x', '경도', 'lon', 'lng', 'x좌표', '경도도')
Y_KEYS = ('y', '위도', 'lat', 'y좌표', '위도도')
UP_FIRST_KEYS = ('upfirsttime', '평일기점첫차시간', '첫차')
UP_LAST_KEYS = ('uplasttime', '평일기점막차시간', '막차')


def _norm(h):
    return (h or '').strip().lower().replace(' ', '').replace('_', '')


def _pick(row, keys):
    for k in keys:
        for rk, rv in row.items():
            if _norm(rk) == k:
                return (rv or '').strip()
    return ''


def _read_rows(path):
    raw = open(path, 'rb').read()
    for enc in ('utf-8-sig', 'utf-8', 'cp949', 'euc-kr'):
        try:
            text = raw.decode(enc)
            break
        except Exception:
            text = None
    if text is None:
        raise SystemExit('인코딩을 해석하지 못했습니다.')
    first = text.splitlines()[0] if text.splitlines() else ''
    delim = max([',', '|', '\t'], key=lambda d: first.count(d))
    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    return list(reader)


def in_coverage(lat, lng):
    try:
        return COVERAGE[0] <= float(lat) <= COVERAGE[1] and COVERAGE[2] <= float(lng) <= COVERAGE[3]
    except Exception:
        return False


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    dry = '--dry-run' in sys.argv
    if not args:
        print('사용법: import_gbis_file.py <route_station.csv|txt> [--dry-run]')
        return 1
    path = args[0]
    if not os.path.exists(path):
        print(f'파일 없음: {path}')
        return 1

    rows = _read_rows(path)
    print(f'[import] 파일 {os.path.basename(path)} · {len(rows):,}행 · {"미리보기" if dry else "적재"}')

    # 노선별 정류소 수집 (커버리지 필터)
    routes = {}
    skipped = 0
    for r in rows:
        lat = _pick(r, Y_KEYS)
        lng = _pick(r, X_KEYS)
        if not in_coverage(lat, lng):
            skipped += 1
            continue
        rid = _pick(r, ROUTE_ID_KEYS)
        rname = _pick(r, ROUTE_NAME_KEYS)
        if not rid:
            continue
        updown = _pick(r, UPDOWN_KEYS)
        key = f'{rid}:{updown}' if updown else rid
        seq = int(_pick(r, SEQ_KEYS) or 0) or (len(routes.get(key, {}).get('stops', [])) + 1)
        stop = {
            'seq': seq,
            'station_id': _pick(r, STATION_ID_KEYS)[:20],
            'name': _pick(r, STATION_NAME_KEYS)[:100],
            'lat': float(lat), 'lng': float(lng),
        }
        rec = routes.setdefault(key, {
            'route_id': key,
            'route_name': rname,
            'start': _pick(r, START_KEYS),
            'end': _pick(r, END_KEYS),
            'up_first': _pick(r, UP_FIRST_KEYS),
            'up_last': _pick(r, UP_LAST_KEYS),
            'stops': [],
        })
        if rname and not rec['route_name']:
            rec['route_name'] = rname
        rec['stops'].append(stop)

    print(f'[import] 커버리지 내 노선 {len(routes)}개 · 제외 행 {skipped:,}개')
    if dry:
        for k, v in list(routes.items())[:5]:
            print(f'   {v["route_name"] or k} ({k}) 정류소 {len(v["stops"])}')
        return 0

    added_routes = added_stops = 0
    with app.app_context():
        for rid, rec in routes.items():
            stops = sorted(rec['stops'], key=lambda s: s['seq'])
            if len(stops) < 2:
                continue
            row = GbisRoute.query.filter_by(route_id=rid).first()
            if not row:
                row = GbisRoute(route_id=rid)
                db.session.add(row)
                added_routes += 1
            row.route_name = (rec['route_name'] or row.route_name or '')[:40]
            row.start_name = (rec['start'] or row.start_name or '')[:80]
            row.end_name = (rec['end'] or row.end_name or '')[:80]
            if rec['up_first']:
                row.first_time = rec['up_first'][:10]
            if rec['up_last']:
                row.last_time = rec['up_last'][:10]
            GbisRouteStop.query.filter_by(route_id=rid).delete()
            for s in stops:
                db.session.add(GbisRouteStop(
                    route_id=rid, seq=s['seq'], station_id=s['station_id'],
                    name=s['name'], lat=s['lat'], lng=s['lng']))
                added_stops += 1
            if (added_routes + added_stops) % 5000 < 5:
                db.session.commit()
        db.session.commit()
        print(f'[import] 완료 · 노선 {added_routes} · 정류소 {added_stops:,}')
        print(f'[import] DB 누적: 노선 {GbisRoute.query.count()} · 정류소 {GbisRouteStop.query.count()}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
