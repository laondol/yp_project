"""TAGO 버스노선정보로 여주·양평 노선 적재 (GBIS 한도 사용 안 함)

- 서비스: BusRouteInfoInqireService (10,000회/일, GBIS와 별도)
- 대상: 이천시(31210)·여주시(31320)·양평군(31380) 노선 중
        경유정류소가 양평+여주 커버리지에 들어오는 노선
- 이미 DB에 있는 노선은 건너뛴다(GBIS 적재분 유지).

실행:
  docker exec -i yp_flask python3 /yp_project/scripts/import_tago_bus.py
  docker exec -i yp_flask python3 /yp_project/scripts/import_tago_bus.py --force-list
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from run import app
from models import db, GbisRoute, GbisRouteStop
from services import tago_bus as tb

COVERAGE = (37.18, 37.70, 127.27, 127.85)   # 양평 + 여주


def in_cov(lat, lng):
    try:
        return COVERAGE[0] <= float(lat) <= COVERAGE[1] and COVERAGE[2] <= float(lng) <= COVERAGE[3]
    except Exception:
        return False


def main():
    force = '--force-list' in sys.argv
    with app.app_context():
        print(f'[tago] 키: {"설정됨" if tb._key() else "없음"}')
        print(f'[tago] 현재 DB: 노선 {GbisRoute.query.count()} · 정류장 {GbisRouteStop.query.count()}')
        olds = {r.route_id for r in GbisRoute.query.all()}

        routes = tb.all_routes(force=force)
        print(f'[tago] 노선 후보 {len(routes)}개 (기존 {len(olds)}개는 건너뜀)')

        added_routes = added_stops = 0
        skipped = 0
        for i, r in enumerate(routes, 1):
            if r['id'] in olds:
                continue
            stops = tb.stops(r['id'], r['city'])
            if len(stops) < 2:
                skipped += 1
                continue
            if not any(in_cov(s['lat'], s['lng']) for s in stops):
                skipped += 1
                continue

            row = GbisRoute.query.filter_by(route_id=r['id']).first()
            if not row:
                row = GbisRoute(route_id=r['id'])
                db.session.add(row)
                added_routes += 1
            row.route_name = (r['no'] or row.route_name or '')[:40]
            row.route_type = row.route_type or '일반버스'
            row.start_name = (r['start'] or row.start_name or '')[:80]
            row.end_name = (r['end'] or row.end_name or '')[:80]
            row.first_time = (r['first'] or row.first_time or '')[:10]
            row.last_time = (r['last'] or row.last_time or '')[:10]

            GbisRouteStop.query.filter_by(route_id=r['id']).delete()
            for s in stops:
                db.session.add(GbisRouteStop(
                    route_id=r['id'], seq=s['seq'], station_id=s['station_id'],
                    name=s['name'], lat=s['lat'], lng=s['lng']))
                added_stops += 1
            db.session.commit()
            print(f"  [{i}/{len(routes)}] {r['no']} ({r['id']}) 정류소 {len(stops)}개 · {r['first']}~{r['last']}")
            time.sleep(0.05)

        print(f'[tago] 완료 · 노선 {added_routes} · 정류소 {added_stops} (제외 {skipped})')
        print(f'[tago] DB 누적: 노선 {GbisRoute.query.count()} · 정류소 {GbisRouteStop.query.count()}')


if __name__ == '__main__':
    main()
