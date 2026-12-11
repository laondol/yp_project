from flask import Blueprint, render_template, request, redirect, url_for, jsonify, session, current_app, send_file
from datetime import datetime, timezone, timedelta
import json
from urllib.parse import quote
from sqlalchemy import or_
from models import db, ConstructionNotice, StoreInfo, VillageAlert, HeritageStamp, User, Message, ShareReport, VillageCache, PublicFacility, FacilityReport, StoreSuggestion, StoreMenu, StoreNameVote, StoreInfoVote, StoreInfoReview, StoreVote, BikeRide, YardPost
from services.construction import sync_construction_notices, sync_traffic_incidents, sync_congestion_info, sync_building_permits
from services.transit import haversine_km
from config import Config
from route_modules.common import view_email, display_author, has_page_access

construction_bp = Blueprint('construction', __name__)

_ADDR_BACKFILL_RUNNING = False
HERITAGE_RADIUS_M = 6000
HERITAGE_MAX_BIKE_MINUTES = 30


def _place_key(value):
    return ''.join(ch for ch in str(value or '').lower() if ch.isalnum())


def _event_matches_place(event, place):
    event_place = _place_key(event.event_place)
    place_name = _place_key(place.get('name'))
    if len(event_place) >= 2 and len(place_name) >= 2:
        if event_place in place_name or place_name in event_place:
            return True
    if event.latitude and event.longitude and place.get('lat') and place.get('lng'):
        return haversine_km(event.latitude, event.longitude, place['lat'], place['lng']) <= 0.3
    return False


def _current_place_events():
    now = datetime.now()
    events = []
    for event in YardPost.query.filter_by(is_active=True, is_approved=True, category='event').all():
        if event.event_end and event.event_end < now:
            continue
        if not event.event_end and event.event_date and event.event_date < now - timedelta(days=30):
            continue
        events.append(event)
    return events

def _serve_spa():
    import os
    path = os.path.join(current_app.root_path, 'frontend', 'dist', 'index.html')
    if os.path.exists(path):
        return send_file(path)
    return render_template('intro.html')

@construction_bp.route('/construction')
def construction():
    return _serve_spa()

@construction_bp.route('/compass')
def compass():
    return _serve_spa()


@construction_bp.route('/construction/place/<path:place_key>')
def construction_place(place_key):
    return _serve_spa()

@construction_bp.route('/construction/heritage')
def construction_heritage():
    lat = request.args.get('lat', type=float)
    lng = request.args.get('lng', type=float)
    uid = session.get('user_id')
    user = User.query.get(uid) if uid else None
    if not lat or not lng:
        if user and user.curr_town and user.curr_village:
            from services.transit import lookup_village_coords
            hc = lookup_village_coords(user.curr_town, user.curr_village)
            if hc:
                lat, lng = hc
    if not lat or not lng:
        return jsonify([])

    from services.tour_api import get_nearby_attractions
    from services.transit import haversine_km
    items = get_nearby_attractions(lat, lng, radius=HERITAGE_RADIUS_M)
    # TourAPI가 키/할당량/네트워크 문제로 실패하면 공식 장소만 남는다.
    # 이때도 지역 유산 fallback을 합쳐 추천이 3곳으로 줄어들지 않게 한다.
    if not items or all(x.get('source') == 'official' for x in items):
        from services.local_sources import get_nearby_heritage
        local_items = get_nearby_heritage(lat, lng, max_km=HERITAGE_RADIUS_M / 1000)
        seen_names = {_place_key(x.get('name')) for x in items}
        seen_coords = [
            (x.get('lat'), x.get('lng')) for x in items
            if x.get('lat') and x.get('lng')
        ]
        for item in local_items:
            name_key = _place_key(item.get('name'))
            if name_key and name_key in seen_names:
                continue
            if item.get('lat') and item.get('lng') and any(
                haversine_km(item['lat'], item['lng'], slat, slng) < 0.05
                for slat, slng in seen_coords
            ):
                continue
            items.append(dict(item))
            if name_key:
                seen_names.add(name_key)
            if item.get('lat') and item.get('lng'):
                seen_coords.append((item['lat'], item['lng']))
    items = [dict(x) for x in items]

    home_lat = home_lng = None
    stamped_names = set()
    if uid:
        if user and user.curr_town and user.curr_village:
            from services.transit import lookup_village_coords
            hc = lookup_village_coords(user.curr_town, user.curr_village)
            if hc:
                home_lat, home_lng = hc
        stamps = HeritageStamp.query.filter_by(user_id=uid).all()
        stamped_names = {s.heritage_name for s in stamps}
    from services.bike_route import analyze_bike_route
    from concurrent.futures import ThreadPoolExecutor
    def _bike_analysis(item):
        return analyze_bike_route(lat, lng, item.get('lat'), item.get('lng'))
    with ThreadPoolExecutor(max_workers=6) as pool:
        analyses = list(pool.map(_bike_analysis, items))
    for h, bike in zip(items, analyses):
        h['origin_lat'] = lat
        h['origin_lng'] = lng
        h['stamped'] = h['name'] in stamped_names
        if bike:
            h['bike_minutes'] = bike.get('duration_min')
            h['bike_road_pct'] = bike.get('bike_road_pct')
            h['max_grade_deg'] = bike.get('max_grade_deg')
            h['bike_friendly'] = bike.get('bike_friendly')
            h['bike_friendly_label'] = bike.get('bike_friendly_label')
        else:
            h['bike_minutes'] = max(1, int(round(float(h.get('dist') or 0) / 15 * 60)))
        if home_lat and home_lng:
            d_home = round(haversine_km(h['lat'], h['lng'], home_lat, home_lng), 1)
            h['dist_from_home'] = d_home
            h['near_home'] = d_home <= 5
        else:
            h['near_home'] = False
    items = [h for h in items if (h.get('bike_minutes') or 999) <= HERITAGE_MAX_BIKE_MINUTES]
    place_events = _current_place_events()
    for h in items:
        matched = [p for p in place_events if _event_matches_place(p, h)]
        matched.sort(key=lambda p: p.event_date or datetime.max)
        h['events'] = [
            {
                'id': p.id,
                'title': p.title,
                'event_date': p.event_date.isoformat() if p.event_date else '',
                'event_date_display': p.event_date.strftime('%m/%d %H:%M') if p.event_date else (p.repeat_text or ''),
                'event_place': p.event_place or '',
            }
            for p in matched
        ]
    return jsonify(items)


@construction_bp.route('/construction/heritage/detail')
def construction_heritage_detail():
    from services.tour_api import get_place_detail, find_official_place
    from services.bike_route import analyze_bike_route

    content_id = (request.args.get('content_id') or '').strip()
    content_type_id = (request.args.get('content_type_id') or '').strip()
    name = (request.args.get('name') or '').strip()
    official = find_official_place(content_id, name)
    fallback = dict(official) if official else {}
    if not fallback:
        fallback = {
            'name': name,
            'lat': request.args.get('lat', type=float),
            'lng': request.args.get('lng', type=float),
        }
    detail = get_place_detail(
        content_id or fallback.get('content_id', ''),
        content_type_id or fallback.get('content_type_id', ''),
        fallback,
    )
    if not detail.get('name'):
        return jsonify({'error': '장소 정보를 찾을 수 없습니다.'}), 404

    from_lat = request.args.get('from_lat', type=float)
    from_lng = request.args.get('from_lng', type=float)
    uid = session.get('user_id')
    user = User.query.get(uid) if uid else None
    if (not from_lat or not from_lng) and user and user.curr_town and user.curr_village:
        from services.transit import lookup_village_coords
        home = lookup_village_coords(user.curr_town, user.curr_village)
        if home:
            from_lat, from_lng = home

    dest_lat = detail.get('lat')
    dest_lng = detail.get('lng')
    bike = None
    if from_lat and from_lng and dest_lat and dest_lng:
        bike = analyze_bike_route(from_lat, from_lng, dest_lat, dest_lng)
    detail['bike'] = bike
    detail['origin_lat'] = from_lat
    detail['origin_lng'] = from_lng
    detail['stamped'] = False
    if uid:
        detail['stamped'] = HeritageStamp.query.filter_by(
            user_id=uid, heritage_name=detail['name']
        ).first() is not None
    return jsonify(detail)


@construction_bp.route('/construction/heritage/stamp', methods=['POST'])
def heritage_stamp():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    data = request.get_json()
    name = data.get('name', '').strip()
    lat = data.get('lat', type=float)
    lng = data.get('lng', type=float)
    gps_lat = data.get('gps_lat', type=float)
    gps_lng = data.get('gps_lng', type=float)
    if not name or not lat or not lng:
        return jsonify({"success": False, "error": "정보가 부족합니다."})
    from services.transit import haversine_km
    if gps_lat and gps_lng:
        dist = haversine_km(gps_lat, gps_lng, lat, lng)
        if dist > 0.2:
            return jsonify({"success": False, "error": f"현장에서만 찍을 수 있어요! 약 {round(dist*1000)}m 떨어져 있습니다. 가까이 가서 다시 시도해 주세요.", "distance_m": round(dist*1000)})
    existing = HeritageStamp.query.filter_by(user_id=uid, heritage_name=name).first()
    if existing:
        return jsonify({"success": False, "error": "이미 방문 완료한 장소입니다."})
    stamp = HeritageStamp(user_id=uid, heritage_name=name, heritage_lat=lat, heritage_lng=lng)
    db.session.add(stamp)
    db.session.commit()
    return jsonify({"success": True, "message": "⭐ 스탬프가 찍혔습니다!"})

@construction_bp.route('/construction/bike-detail')
def construction_bike_detail():
    from services.tour_api import get_place_hours
    from services.bike_route import analyze_bike_route
    from_lat = request.args.get('from_lat', type=float)
    from_lng = request.args.get('from_lng', type=float)
    to_lat = request.args.get('to_lat', type=float)
    to_lng = request.args.get('to_lng', type=float)
    content_id = (request.args.get('content_id') or '').strip()
    content_type_id = (request.args.get('content_type_id') or '').strip()
    hours = get_place_hours(content_id, content_type_id) if content_id and content_type_id else {
        'opening_hours': '', 'closed_days': '', 'tel': '',
    }
    bike = analyze_bike_route(from_lat, from_lng, to_lat, to_lng) if from_lat and from_lng and to_lat and to_lng else None
    return jsonify({
        'opening_hours': hours.get('opening_hours', ''),
        'closed_days': hours.get('closed_days', ''),
        'tel': hours.get('tel', ''),
        'bike': bike,
    })


def _bike_ride_dict(ride):
    return {
        'id': ride.id,
        'ride_type': ride.ride_type,
        'place_name': ride.place_name or '',
        'place_lat': ride.place_lat,
        'place_lng': ride.place_lng,
        'distance_m': ride.distance_m,
        'duration_sec': ride.duration_sec,
        'avg_speed_kmh': ride.avg_speed_kmh,
        'bike_road_pct': ride.bike_road_pct,
        'dedicated_pct': ride.dedicated_pct,
        'lane_pct': ride.lane_pct,
        'shared_pct': ride.shared_pct,
        'max_grade_pct': ride.max_grade_pct,
        'max_grade_deg': ride.max_grade_deg,
        'max_grade_length_m': ride.max_grade_length_m,
        'ascent_m': ride.ascent_m,
        'descent_m': ride.descent_m,
        'bike_friendly': ride.bike_friendly,
        'memo': ride.memo or '',
        'has_track': bool(ride.track_json),
        'started_at': ride.started_at.isoformat() if ride.started_at else None,
        'ended_at': ride.ended_at.isoformat() if ride.ended_at else None,
        'created_at': ride.created_at.isoformat() if ride.created_at else None,
    }


@construction_bp.route('/construction/bike-rides', methods=['GET'])
def bike_rides():
    uid = session.get('user_id')
    if not uid:
        return jsonify({'error': '로그인이 필요합니다.'}), 401
    rows = BikeRide.query.filter_by(user_id=uid).order_by(BikeRide.created_at.desc()).limit(30).all()
    return jsonify({'rides': [_bike_ride_dict(x) for x in rows]})


@construction_bp.route('/construction/bike-rides', methods=['POST'])
def bike_ride_save():
    uid = session.get('user_id')
    if not uid:
        return jsonify({'error': '로그인이 필요합니다.'}), 401
    data = request.get_json(silent=True) or {}
    bike = data.get('bike') if isinstance(data.get('bike'), dict) else data

    def number(key):
        try:
            value = bike.get(key)
            if value in (None, '') and isinstance(data, dict):
                value = data.get(key)
            return float(value or 0)
        except (TypeError, ValueError):
            return 0.0

    distance_m = number('distance_m')
    if distance_m <= 0:
        return jsonify({'error': '코스 분석 정보가 없습니다.'}), 400
    duration_sec = int(number('duration_sec') or number('duration_min') * 60)
    if duration_sec <= 0:
        duration_sec = max(60, int(distance_m / 1000 / 15 * 3600))
    memo = str(data.get('memo') or '').strip()[:1000]
    now = datetime.now()
    ride = BikeRide(
        user_id=uid,
        ride_type='course',
        place_name=str(data.get('place_name') or bike.get('place_name') or '')[:200],
        place_lat=number('place_lat'),
        place_lng=number('place_lng'),
        origin_lat=number('origin_lat'),
        origin_lng=number('origin_lng'),
        distance_m=distance_m,
        duration_sec=duration_sec,
        avg_speed_kmh=number('avg_speed_kmh'),
        bike_road_pct=number('bike_road_pct'),
        dedicated_pct=number('dedicated_pct'),
        lane_pct=number('lane_pct'),
        shared_pct=number('shared_pct'),
        max_grade_pct=number('max_grade_pct'),
        max_grade_deg=number('max_grade_deg'),
        max_grade_length_m=number('max_grade_length_m'),
        max_grade_at_m=number('max_grade_at_m'),
        ascent_m=number('ascent_m'),
        descent_m=number('descent_m'),
        bike_friendly=str(bike.get('bike_friendly_label') or bike.get('bike_friendly') or '')[:20],
        memo=memo,
        started_at=now,
        ended_at=now,
    )
    db.session.add(ride)
    db.session.commit()
    return jsonify({'ok': True, 'ride': _bike_ride_dict(ride)})


@construction_bp.route('/construction/bike-rides/gps', methods=['POST'])
def bike_ride_gps_save():
    uid = session.get('user_id')
    if not uid:
        return jsonify({'error': '로그인이 필요합니다.'}), 401
    data = request.get_json(silent=True) or {}
    raw_points = data.get('points')
    if not isinstance(raw_points, list) or not raw_points:
        return jsonify({'error': '주행 좌표가 없습니다.'}), 400
    if len(raw_points) > 20000:
        return jsonify({'error': '주행 좌표가 너무 많습니다.'}), 400

    points = []
    distance_m = 0.0
    prev = None
    from services.transit import haversine_km
    for point in raw_points:
        if not isinstance(point, dict):
            continue
        try:
            lat = float(point.get('lat'))
            lng = float(point.get('lng'))
        except (TypeError, ValueError):
            continue
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            continue
        try:
            ts = int(point.get('t') or 0)
        except (TypeError, ValueError):
            ts = 0
        if prev:
            distance_m += haversine_km(prev[0], prev[1], lat, lng) * 1000
        prev = (lat, lng)
        points.append({'lat': round(lat, 6), 'lng': round(lng, 6), 't': ts})
    if not points:
        return jsonify({'error': '유효한 주행 좌표가 없습니다.'}), 400

    try:
        started_ms = int(data.get('started_at_ms') or 0)
        ended_ms = int(data.get('ended_at_ms') or 0)
    except (TypeError, ValueError):
        started_ms = ended_ms = 0
    if started_ms and ended_ms and ended_ms > started_ms:
        started_at = datetime.fromtimestamp(started_ms / 1000)
        ended_at = datetime.fromtimestamp(ended_ms / 1000)
        duration_sec = int((ended_ms - started_ms) / 1000)
    else:
        started_at = ended_at = datetime.now()
        duration_sec = int(data.get('duration_sec') or 0)
    duration_sec = max(1, min(duration_sec or 1, 86400))
    place_name = str(data.get('place_name') or '자전거 주행')[:200]
    memo = str(data.get('memo') or '').strip()[:1000]
    ride = BikeRide(
        user_id=uid,
        ride_type='gps',
        place_name=place_name,
        place_lat=points[-1]['lat'],
        place_lng=points[-1]['lng'],
        origin_lat=points[0]['lat'],
        origin_lng=points[0]['lng'],
        distance_m=round(distance_m, 1),
        duration_sec=duration_sec,
        avg_speed_kmh=round(distance_m / 1000 / (duration_sec / 3600), 1) if duration_sec else 0,
        memo=memo,
        track_json=json.dumps(points, ensure_ascii=False),
        started_at=started_at,
        ended_at=ended_at,
    )
    db.session.add(ride)
    db.session.commit()
    return jsonify({'ok': True, 'ride': _bike_ride_dict(ride)})


@construction_bp.route('/construction/bike-rides/<int:ride_id>', methods=['DELETE'])
def bike_ride_delete(ride_id):
    uid = session.get('user_id')
    if not uid:
        return jsonify({'error': '로그인이 필요합니다.'}), 401
    ride = BikeRide.query.filter_by(id=ride_id, user_id=uid).first()
    if not ride:
        return jsonify({'error': '기록을 찾을 수 없습니다.'}), 404
    db.session.delete(ride)
    db.session.commit()
    return jsonify({'ok': True})


@construction_bp.route('/construction/transit')
def construction_transit():
    from_lat = request.args.get('from_lat', type=float)
    from_lng = request.args.get('from_lng', type=float)
    if not from_lat or not from_lng:
        return jsonify({"error": "출발 위치가 필요합니다."}), 400
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    from models import User
    user = User.query.get(user_id)
    if not user or (not user.village and not user.curr_village):
        return jsonify({"error": "등록된 주소가 없습니다. 마이페이지에서 설정해 주세요."}), 400
    home_town = user.town or user.curr_town or ''
    home_village = user.village or user.curr_village or ''
    # 위치보정된 주소를 집 주소로 사용
    if user.curr_latitude and user.curr_longitude:
        to_address = user.address or f"경기 양평군 {home_town} {home_village}".strip()
        dest = {"lat": user.curr_latitude, "lng": user.curr_longitude, "address": to_address}
    else:
        to_address = f"경기 양평군 {home_town} {home_village}".strip()
        dest = None
    from config import Config
    kakao_key = Config.KAKAO_REST_API_KEY
    naver_id = Config.NAVER_SEARCH_CLIENT_ID or Config.NAVER_CLIENT_ID
    naver_secret = Config.NAVER_SEARCH_CLIENT_SECRET or Config.NAVER_CLIENT_SECRET
    from services.transit import reverse_geocode, geocode_address, estimate_transit_time_rough, haversine_km, lookup_village_coords
    dep = reverse_geocode(from_lat, from_lng, kakao_key, naver_id, naver_secret)
    if not dest:
        dest = geocode_address(to_address, kakao_key, naver_id, naver_secret)
    if not dest or not dest.get("lat"):
        lc = lookup_village_coords(user.curr_town, user.curr_village)
        if lc:
            dest = {"lat": lc[0], "lng": lc[1], "address": to_address}
    result = {
        "departure": dep or {"lat": from_lat, "lng": from_lng, "address": f"{from_lat:.5f}, {from_lng:.5f}"},
        "destination": dest or {"lat": 0, "lng": 0, "address": to_address},
        "distance_km": 0,
    }
    if dest and dest["lat"]:
        from services.transit import haversine_km
        result["distance_km"] = round(haversine_km(from_lat, from_lng, dest["lat"], dest["lng"]), 1)
    if not result.get("transit_routes"):
        from services.transit import estimate_transit_time_rough
        rough_min = estimate_transit_time_rough(from_lat, from_lng, (dest or {}).get("lat") or from_lat, (dest or {}).get("lng") or from_lng)
        result["rough_estimate_min"] = rough_min
    # 대중교통 막차 정보 (추정)
    if dest and dest.get("lat"):
        from services.transit import estimate_last_transit
        last_info = estimate_last_transit(from_lat, from_lng, dest["lat"], dest["lng"])
        if last_info:
            result["last_transit"] = [last_info]
    if dest and dest.get("lng"):
        dep_addr = quote(dep["address"] if dep else f"{from_lat},{from_lng}")
        dest_addr = quote(dest["address"])
        result["deep_links"] = {
            "kakao": f"https://map.kakao.com/?sX={from_lng}&sY={from_lat}&sName={dep_addr}&eX={dest['lng']}&eY={dest['lat']}&eName={dest_addr}",
            "naver": f"https://map.naver.com/index.nhn?slat={from_lat}&slng={from_lng}&stitle={dep_addr}&elat={dest['lat']}&elng={dest['lng']}&etitle={dest_addr}&pathType=1"
        }
    else:
        dep_addr = quote(dep["address"] if dep else f"{from_lat},{from_lng}")
        dest_addr = quote(to_address)
        result["deep_links"] = {
            "kakao": f"https://map.kakao.com/?sName={dep_addr}&eName={dest_addr}",
            "naver": f"https://map.naver.com/index.nhn?stitle={dep_addr}&etitle={dest_addr}&pathType=1"
        }
    return jsonify(result)

@construction_bp.route('/construction/transit/suggest')
def construction_transit_suggest():
    from_lat = request.args.get('from_lat', type=float)
    from_lng = request.args.get('from_lng', type=float)
    if not from_lat or not from_lng:
        return jsonify({"error": "출발 위치가 필요합니다."}), 400
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    from models import User
    user = User.query.get(uid)
    if not user or (not user.village and not user.curr_village):
        return jsonify({"error": "등록된 주소가 없습니다."}), 400
    home_town = user.town or user.curr_town or ''
    home_village = user.village or user.curr_village or ''
    corrected_lat = from_lat + (user.curr_offset_lat or 0)
    corrected_lng = from_lng + (user.curr_offset_lng or 0)
    from services.transit import suggest_optimal_departure, lookup_village_coords, haversine_km
    from services.geocode import gps_to_town_village
    gps_result = gps_to_town_village(corrected_lat, corrected_lng)
    gps_town = gps_result[0] if gps_result else ""
    gps_village = gps_result[1] if gps_result else ""
    user_home_lat = user.curr_latitude or user.reg_latitude or 0
    user_home_lng = user.curr_longitude or user.reg_longitude or 0
    is_home = False
    if user_home_lat and user_home_lng:
        d = haversine_km(corrected_lat, corrected_lng, user_home_lat, user_home_lng)
        is_home = d <= 0.2

    from config import Config
    kakao_key = Config.KAKAO_REST_API_KEY
    naver_id = Config.NAVER_SEARCH_CLIENT_ID or Config.NAVER_CLIENT_ID
    naver_secret = Config.NAVER_SEARCH_CLIENT_SECRET or Config.NAVER_CLIENT_SECRET

    current_addr = ""
    from services.transit import reverse_geocode
    rg = reverse_geocode(from_lat, from_lng, kakao_key, naver_id, naver_secret)
    if rg:
        current_addr = rg.get("address", "")

    home_address = user.curr_address or f"경기 양평군 {home_town} {home_village}".strip()

    if is_home:
        return jsonify({
            "already_home": True,
            "message": f"🏠 집입니다! 현재 위치가 {home_address} 근처입니다.",
            "home_address": home_address,
            "current_address": current_addr,
        })

    suggestion = suggest_optimal_departure(from_lat, from_lng, home_town, home_village)
    if not suggestion:
        return jsonify({"error": "경로를 찾을 수 없습니다."}), 404

    if user.curr_latitude and user.curr_longitude:
        home_coords = {"lat": user.curr_latitude, "lng": user.curr_longitude}
    else:
        hc = lookup_village_coords(home_town, home_village)
        home_coords = {"lat": hc[0], "lng": hc[1]} if hc else None
    if home_coords:
        suggestion["home_coords"] = home_coords
        suggestion["home_distance_km"] = round(haversine_km(
            suggestion["station_coords"]["lat"], suggestion["station_coords"]["lng"],
            home_coords["lat"], home_coords["lng"]
        ), 1)
    suggestion["home_town"] = user.curr_town or home_town
    suggestion["home_village"] = user.curr_village or home_village
    suggestion["home_address"] = home_address
    suggestion["current_address"] = current_addr
    suggestion["already_home"] = False
    suggestion["corrected"] = bool(user.curr_offset_lat or user.curr_offset_lng)
    suggestion["corrected_lat"] = corrected_lat
    suggestion["corrected_lng"] = corrected_lng
    from urllib.parse import quote
    sc = suggestion["station_coords"]
    sname = quote(suggestion["transfer_station"])
    suggestion["deep_links"] = {
        "kakao": f"https://map.kakao.com/?sX={from_lng}&sY={from_lat}&eX={sc['lng']}&eY={sc['lat']}&eName={sname}",
        "naver": f"https://map.naver.com/index.nhn?slat={from_lat}&slng={from_lng}&elat={sc['lat']}&elng={sc['lng']}&etitle={sname}&pathType=1"
    }
    if home_coords:
        suggestion["home_deep_links"] = {
            "kakao": f"https://map.kakao.com/?sX={sc['lng']}&sY={sc['lat']}&eX={home_coords['lng']}&eY={home_coords['lat']}",
            "naver": f"https://map.naver.com/index.nhn?slat={sc['lat']}&slng={sc['lng']}&elat={home_coords['lat']}&elng={home_coords['lng']}&pathType=1"
        }
    return jsonify(suggestion)

@construction_bp.route('/construction/traffic/gg')
def construction_traffic_gg():
    import json
    # 캐시 우선 조회
    cache = VillageCache.query.filter_by(data_type='traffic').order_by(VillageCache.updated_at.desc()).first()
    if cache and cache.updated_at and (datetime.now() - cache.updated_at).seconds < 600:
        data = json.loads(cache.data_json or '[]')
        return jsonify({"available":True,"yangpyeong":cache.data_count,"incidents":data,"cached":True})
    from services.utic_traffic import traffic_summary as utic_summary
    return jsonify(utic_summary())

def _resolve_canonical_store_name(report):
    """네이버 역지오코딩으로 건물명 조회 (Smartplace 대체), 실패시 카카오"""
    if not report.latitude or not report.longitude:
        return
    try:
        import requests
        best_name = None
        best_source = None
        smartplace = None

        # 1) 네이버 Reverse Geocoding: 좌표 → 건물명
        ncp_id = current_app.config.get('NAVER_SEARCH_CLIENT_ID','')
        ncp_secret = current_app.config.get('NAVER_SEARCH_CLIENT_SECRET','')
        if ncp_id and ncp_secret:
            resp = requests.get('https://maps.apigw.ntruss.com/map-reversegeocode/v2/gc', params={
                'coords': f'{report.longitude},{report.latitude}',
                'orders': 'roadaddr',
                'output': 'json'
            }, headers={
                'x-ncp-apigw-api-key-id': ncp_id,
                'x-ncp-apigw-api-key': ncp_secret,
            }, timeout=3)
            if resp.status_code == 200:
                data = resp.json()
                for r in data.get('results', []):
                    if r.get('name') == 'roadaddr':
                        land = r.get('land', {})
                        bldg = next((a.get('value','') for a in [land.get('addition0',{}), land.get('addition1',{}), land.get('addition2',{}), land.get('addition3',{}), land.get('addition4',{})] if a.get('type') == 'building'), '')
                        if bldg:
                            best_name = bldg
                            best_source = 'naver'
                        # 네이버 지도 링크 생성
                        smartplace = f'https://map.naver.com/p?c={report.longitude},{report.latitude},16,0,0,0,dh'
                        break

        # 2) 카카오 키워드 검색 (fallback)
        if not best_name:
            kakao_key = current_app.config.get('KAKAO_REST_API_KEY','')
            if kakao_key:
                resp = requests.get('https://dapi.kakao.com/v2/local/search/keyword.json', params={
                    'query': (report.title or '').strip()[:30],
                    'x': str(report.longitude),
                    'y': str(report.latitude),
                    'radius': 1000,
                    'size': 1
                }, headers={'Authorization': f'KakaoAK {kakao_key}'}, timeout=3)
                if resp.status_code == 200:
                    docs = resp.json().get('documents', [])
                    if docs:
                        from services.transit import haversine_km
                        p = docs[0]
                        d = haversine_km(report.latitude, report.longitude, float(p.get('y',0)), float(p.get('x',0)))
                        if d <= 1.0:
                            best_name = p.get('place_name','')
                            best_source = 'kakao'
                            smartplace = p.get('place_url','') or f'https://map.naver.com/p?c={report.longitude},{report.latitude},16,0,0,0,dh'

        if best_name:
            report.canonical_name = best_name
            report.canonical_source = best_source
        if smartplace:
            report.smartplace_url = smartplace
    except:
        pass

def _normalize_store_name(title):
    """이름 정규화: 공백+특수문자 제거, 앞20자"""
    import re
    return re.sub(r'[\s\-_.,·]+', '', (title or '제목없음'))[:20]

@construction_bp.route('/construction/local-stores')
def construction_local_stores():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    user = User.query.get(uid)
    if not user or (not user.town and not user.curr_town):
        return jsonify({"error": "등록된 주소가 없습니다."}), 400
    town = user.town or user.curr_town
    village = user.village or user.curr_village
    # 등록 가게(StoreInfo) 기준으로 승인 사진을 배정 (가게 상세와 같은 기준)
    from services.transit import haversine_km
    store_infos = StoreInfo.query.filter_by(town=town).all()
    if not store_infos:
        store_infos = StoreInfo.query.all()
    store_infos = [si for si in store_infos if not (si.town and town and si.town != town)]

    # 사용자 리 마을 공유글 + 마을 가게 150m 내 공유글(마을 필드 오류 보정)
    town_shares = ShareReport.query.filter_by(
        town=town, status='approved'
    ).order_by(ShareReport.created_at.desc()).limit(200).all()
    near_store_infos = [
        si for si in store_infos
        if not si.village or not village or si.village == village
    ] or store_infos

    def _near_village_store(s):
        if not s.latitude or not s.longitude:
            return False
        return any(
            si.latitude and si.longitude and
            haversine_km(si.latitude, si.longitude, s.latitude, s.longitude) <= 0.15
            for si in near_store_infos
        )

    stores = [
        s for s in town_shares
        if (s.village or '') == (village or '') or _near_village_store(s)
    ]

    def _store_link_info(si):
        if si.our_link:
            return si.our_link, '🏠 가게소개'
        if si.store_homepage:
            return si.store_homepage, '🌐 홈페이지'
        if si.smartplace:
            return si.smartplace, '📍 스마트플레이스'
        return None, None

    from sqlalchemy import func
    photo_like_counts = {}
    if stores:
        rows = (
            db.session.query(StoreInfoVote.photo_id, func.count(StoreInfoVote.id))
            .filter(StoreInfoVote.photo_id.in_([s.id for s in stores]),
                    StoreInfoVote.vote_type == 'up')
            .group_by(StoreInfoVote.photo_id)
            .all()
        )
        photo_like_counts = {pid: cnt for pid, cnt in rows}

    def _post_dict(s):
        return {
            "id": s.id, "title": s.title, "desc": (s.description or "")[:100],
            "user": display_author(getattr(s, "user_id", None), s.author_name) or "익명",
            "image": s.image_path,
            "like_count": photo_like_counts.get(s.id, 0),
            "date": s.created_at.strftime("%m/%d") if s.created_at else ""
        }

    grouped = {}
    for si in store_infos:
        link, label = _store_link_info(si)
        grouped[f"store-{si.id}"] = {
            "name": si.name,
            "name_status": "confirmed",
            "store_key": f"si:{si.id}",
            "store_info_id": si.id,
            "posts": [],
            "image": None,
            "lat": si.latitude, "lng": si.longitude,
            "town": si.town or town,
            "village": si.village or village,
            "phone": si.phone or None,
            "store_link": link,
            "link_label": label,
        }

    def _nearest_store(s):
        slat = s.latitude or 0
        slng = s.longitude or 0
        if not slat or not slng:
            return None
        # 작성자가 가게명을 명시한 경우 해당 등록 가게 우선
        if s.store_name:
            sname = _normalize_store_name(s.store_name)
            for si in store_infos:
                if sname and _normalize_store_name(si.name) == sname:
                    return si
        best = None
        best_d = None
        for si in store_infos:
            if si.latitude and si.longitude:
                d = haversine_km(si.latitude, si.longitude, slat, slng)
                if d <= 0.15 and (best_d is None or d < best_d):
                    best, best_d = si, d
        return best

    unassigned = []
    for s in stores:
        si = _nearest_store(s)
        if not si:
            unassigned.append(s)
            continue
        g = grouped[f"store-{si.id}"]
        g["posts"].append(_post_dict(s))
        if s.image_path and not g["image"]:
            g["image"] = s.image_path

    # 등록 가게에 속하지 않는 공유글은 150m 단위로 묶어 표시
    unknown_idx = 0
    for s in unassigned:
        slat = s.latitude or 0
        slng = s.longitude or 0
        if not slat or not slng:
            continue
        matched_key = None
        for gk, gv in grouped.items():
            if not gk.startswith("unknown-"):
                continue
            if gv["lat"] and gv["lng"]:
                d = haversine_km(float(gv["lat"]), float(gv["lng"]), slat, slng)
                if d <= 0.15:
                    matched_key = gk
                    break
        if matched_key:
            g = grouped[matched_key]
            g["posts"].append(_post_dict(s))
            if s.image_path and not g["image"]:
                g["image"] = s.image_path
            n = len(g["posts"])
            g["lat"] = float(g["lat"]) * (n - 1) / n + slat / n
            g["lng"] = float(g["lng"]) * (n - 1) / n + slng / n
        else:
            grouped[f"unknown-{unknown_idx}"] = {
                "name": "위치 확인 불가",
                "name_status": "unknown",
                "posts": [_post_dict(s)],
                "image": s.image_path,
                "lat": s.latitude, "lng": s.longitude,
            }
            unknown_idx += 1

    # StoreSuggestion 매칭: 등록 가게에 없는 위치는 회원 제안(카카오) 가게에서 찾기
    all_sugs = StoreSuggestion.query.filter(
        StoreSuggestion.lat.isnot(None), StoreSuggestion.lon.isnot(None)
    ).all()
    for gk, gv in grouped.items():
        if not gv.get("lat") or not gv.get("lng"):
            continue
        # 이미 StoreInfo로 확정된 가게는 이름을 덮어쓰지 않음
        if gv.get("name_status") == "confirmed":
            continue
        for sg in all_sugs:
            if sg.lat and sg.lon:
                d = haversine_km(sg.lat, sg.lon, float(gv["lat"]), float(gv["lng"]))
                if d <= 0.15:
                    gv["name"] = sg.top_name or sg.name
                    if sg.phone:
                        gv["phone"] = sg.phone
                    if sg.address:
                        gv["address"] = sg.address
                    if sg.place_url:
                        gv["place_url"] = sg.place_url
                        if not gv.get("store_link"):
                            gv["store_link"] = sg.place_url
                            gv["link_label"] = "📍 카카오맵"
                    break

    # 투표 정보 추가 (StoreInfo 미매칭 그룹)
    from sqlalchemy import func
    for gk, gv in grouped.items():
        if gv.get("name_status") == "confirmed":
            continue
        if not gv.get("lat") or not gv.get("lng"):
            continue
        gkey = f"{round(float(gv['lat']), 3)}_{round(float(gv['lng']), 3)}"
        rows = (
            db.session.query(StoreNameVote.name, func.count(StoreNameVote.id).label('votes'))
            .filter_by(group_key=gkey)
            .group_by(StoreNameVote.name)
            .order_by(func.count(StoreNameVote.id).desc())
            .all()
        )
        total_users = db.session.query(func.count(db.distinct(StoreNameVote.user_id))).filter_by(group_key=gkey).scalar() or 0
        if rows:
            top_name = rows[0][0]
            top_votes = rows[0][1]
            gv["name"] = top_name
            gv["name_status"] = "voting"
            gv["name_votes"] = top_votes
            gv["name_total"] = total_users
            gv["name_options"] = [{"name": r[0], "votes": r[1]} for r in rows]

    # StoreMenu 매칭: 가게 메뉴 정보 추가
    for gk, gv in grouped.items():
        if not gv.get("lat") or not gv.get("lng"):
            continue
        for sg in all_sugs:
            if sg.lat and sg.lon:
                d = haversine_km(sg.lat, sg.lon, float(gv["lat"]), float(gv["lng"]))
                if d <= 0.15 and sg.place_id:
                    menus = StoreMenu.query.filter_by(place_id=sg.place_id).order_by(StoreMenu.sub_category).limit(10).all()
                    if menus:
                        gv["menus"] = [{"name": m.name, "category": m.sub_category, "price": m.price} for m in menus]
                    break

    # 사진 펼치기(대표+추가 이미지) + 좋아요순 정렬
    share_by_id = {s.id: s for s in stores}
    for gv in grouped.values():
        seen = set()
        photos = []
        for p in gv.get("posts", []):
            s = share_by_id.get(p["id"])
            if not s:
                continue
            imgs = []
            if s.image_path:
                imgs.append(s.image_path)
            if s.extra_images:
                imgs.extend([e.strip() for e in s.extra_images.split(',') if e.strip()])
            for img in imgs:
                if img in seen:
                    continue
                seen.add(img)
                photos.append({
                    "image": img,
                    "post_id": s.id,
                    "title": s.title or "",
                    "like_count": photo_like_counts.get(s.id, 0),
                })
        photos.sort(key=lambda x: (-x["like_count"], -x["post_id"]))
        gv["photos"] = photos
        gv["photo_count"] = len(photos)
        gv["image"] = photos[0]["image"] if photos else None

    # 가게 자체 좋아요/나빠요 집계
    store_keys = [gv.get("store_key") for gv in grouped.values() if gv.get("store_key")]
    store_up_counts, store_down_counts, my_store_votes = {}, {}, {}
    if store_keys:
        for v in StoreVote.query.filter(StoreVote.store_key.in_(store_keys)).all():
            if v.vote_type == 'up':
                store_up_counts[v.store_key] = store_up_counts.get(v.store_key, 0) + 1
            else:
                store_down_counts[v.store_key] = store_down_counts.get(v.store_key, 0) + 1
            if v.user_id == uid:
                my_store_votes[v.store_key] = v.vote_type
    for gv in grouped.values():
        k = gv.get("store_key")
        gv["store_up"] = store_up_counts.get(k, 0)
        gv["store_down"] = store_down_counts.get(k, 0)
        gv["my_store_vote"] = my_store_votes.get(k)

    lat_arg = request.args.get('lat')
    lng_arg = request.args.get('lng')
    try:
        ref_lat = float(lat_arg) if lat_arg else (user.curr_latitude or user.reg_latitude)
        ref_lng = float(lng_arg) if lng_arg else (user.curr_longitude or user.reg_longitude)
    except (TypeError, ValueError):
        ref_lat = ref_lng = None
    stores_out = list(grouped.values())

    def _dist_key(gv):
        if ref_lat and ref_lng and gv.get("lat") and gv.get("lng"):
            return haversine_km(ref_lat, ref_lng, float(gv["lat"]), float(gv["lng"]))
        return float("inf")

    # 좋아요 많은 순 → 등록 순 → 거리 순
    stores_out.sort(key=lambda gv: (
        -(gv.get("store_up") or 0),
        gv.get("store_info_id") if gv.get("store_info_id") is not None else 10**9,
        _dist_key(gv),
    ))

    result = {
        "town": town, "village": village,
        "stores": stores_out,
    }
    return jsonify(result)

@construction_bp.route('/construction/store/<string:store_name>')
def construction_store_detail(store_name):
    """가게 상세 — React SPA(StoreDetailPage)가 store_name으로 조회.
    이름이 StoreInfo/StoreSuggestion에 있으면 SPA 서빙, 없으면 404."""
    from urllib.parse import unquote
    decoded = unquote(store_name).strip()
    si = StoreInfo.query.filter(StoreInfo.name == decoded).first()
    sg_match = any(ss.top_name == decoded for ss in StoreSuggestion.query.all())
    if si or sg_match:
        return _serve_spa()

    uid = session.get('user_id')
    town = request.args.get('town','')
    village = request.args.get('village','')
    target_lat = request.args.get('lat','0')
    target_lng = request.args.get('lng','0')
    stores = ShareReport.query.filter_by(
        town=town, village=village, status='approved'
    ).order_by(ShareReport.created_at.desc()).all()
    from services.transit import haversine_km
    target_lat_f = float(target_lat)
    target_lng_f = float(target_lng)
    grouped = []
    for s in stores:
        if s.latitude and s.longitude and target_lat_f and target_lng_f:
            d = haversine_km(target_lat_f, target_lng_f, s.latitude, s.longitude)
            if d <= 0.15:
                grouped.append(s)
    if not grouped:
        name = _normalize_store_name(decoded)
        grouped = [s for s in stores if _normalize_store_name(s.canonical_name or s.title) == name]
    if not grouped:
        return _serve_spa()  # 이름이 DB에 없어도 SPA에서 적절히 안내

    # StoreInfo 매칭
    store_link = None
    link_label = None
    display_name = store_name
    store_phone = None
    store_address = ''
    if target_lat_f and target_lng_f:
        sis = StoreInfo.query.filter_by(town=town).all()
        if not sis:
            sis = StoreInfo.query.all()
        for si in sis:
            if si.latitude and si.longitude:
                if haversine_km(si.latitude, si.longitude, target_lat_f, target_lng_f) <= 0.005:
                    display_name = si.name
                    store_link = si.our_link or si.store_homepage or si.smartplace or None
                    link_label = "🏠 가게소개" if si.our_link else ("🌐 홈페이지" if si.store_homepage else ("📍 스마트플레이스" if si.smartplace else None))
                    store_phone = si.phone
                    break
        # StoreSuggestion 매칭 (StoreInfo에 없으면)
        if not store_link:
            sugs = StoreSuggestion.query.filter(
                StoreSuggestion.lat.isnot(None), StoreSuggestion.lon.isnot(None)
            ).all()
            for sg in sugs:
                if sg.lat and sg.lon and haversine_km(sg.lat, sg.lon, target_lat_f, target_lng_f) <= 0.005:
                    display_name = sg.top_name or sg.name
                    store_phone = sg.phone or store_phone
                    store_address = sg.address or ''
                    store_link = sg.place_url or store_link
                    link_label = link_label or ("📍 카카오맵" if sg.place_url else None)
                    break

    naver_map = f'https://map.naver.com/p?c={target_lng},{target_lat},16,0,0,0,dh' if target_lat_f and target_lng_f else None
    # 갤러리 이미지 수집
    gallery = []
    for p in grouped:
        if p.image_path and p.image_path not in gallery:
            gallery.append(p.image_path)
    # 주소: 공유글 address → location → GPS 역지오코딩
    store_address = ''
    if grouped:
        store_address = grouped[0].address or grouped[0].location or ''
    if not store_address and target_lat_f and target_lng_f:
        from services.transit import reverse_geocode
        from config import Config
        geo = reverse_geocode(target_lat_f, target_lng_f,
            kakao_key=Config.KAKAO_REST_API_KEY,
            naver_id=Config.NAVER_CLIENT_ID or Config.NAVER_SEARCH_CLIENT_ID,
            naver_secret=Config.NAVER_CLIENT_SECRET or Config.NAVER_SEARCH_CLIENT_SECRET)
        if geo and geo.get('address'):
            store_address = geo['address']
    if not store_address:
        store_address = f'{town} {village}'
    return _serve_spa()


# ─── 가게 상세 JSON API ────────────────────────────────────────────────
@construction_bp.route('/construction/store-info-json')
def store_info_json():
    """가게 상세 정보 JSON: 사진, StoreInfo, 투표 현황, 메뉴
    좌표(lat/lng) 또는 시설 이름(store_name)으로 조회"""
    uid = session.get('user_id')
    lat = request.args.get('lat', type=float)
    lng = request.args.get('lng', type=float)
    town = request.args.get('town', '')
    village = request.args.get('village', '')
    store_name = request.args.get('store_name', '').strip()

    # 이름 기반 조회: StoreInfo → StoreSuggestion에서 좌표 획득
    store_info = None
    suggestion = None
    if store_name:
        store_info = StoreInfo.query.filter(StoreInfo.name == store_name).first()
        if store_info:
            lat = store_info.latitude
            lng = store_info.longitude
        if not lat:
            # StoreSuggestion에서 이름 매칭
            for sg in StoreSuggestion.query.all():
                if sg.top_name == store_name and sg.lat and sg.lon:
                    suggestion = sg
                    lat = sg.lat
                    lng = sg.lon
                    break

    if not lat or not lng:
        return jsonify({"error": "좌표 또는 시설 이름이 필요합니다."}), 400

    # 150m 이내 사진 + 투표 현황 (클러스터링 반경과 동일) — 시간순(최신순)
    # 다른 시설/위치 사진 제외: ① 다른 시설이 사진에 더 가까우면 제외 ② 다른 시설로 명시 연결된 사진 제외
    cur_name_n = _normalize_store_name(
        store_info.name if store_info else (suggestion.top_name if suggestion else store_name))
    other_store_coords = [
        (si.latitude, si.longitude) for si in StoreInfo.query.all()
        if si.latitude and si.longitude and not (store_info and si.id == store_info.id)
    ]
    other_sug_coords = [
        (sg.lat, sg.lon) for sg in StoreSuggestion.query.all()
        if sg.lat and sg.lon and not (suggestion and sg.id == suggestion.id)
    ]

    photos = ShareReport.query.filter_by(status='approved') \
        .order_by(ShareReport.created_at.desc()).all()
    gallery = []
    seen_images = set()
    for p in photos:
        if not (p.latitude and p.longitude):
            continue
        d = haversine_km(lat, lng, p.latitude, p.longitude)
        if d > 0.15:
            continue
        # 회원이 가게명을 명시한 경우: 현재 시설 이름과 다르면 제외 (위치와 무관)
        # 현재 시설 이름과 일치하면 다른 시설이 더 가까워도 포함
        explicit_store_match = False
        if p.store_name:
            pname_n = _normalize_store_name(p.store_name)
            if cur_name_n and pname_n:
                if pname_n != cur_name_n:
                    continue
                explicit_store_match = True
        # 더 가까운 다른 시설이 있으면 이 사진은 그 시설 소유 → 제외 (명시 일치가 아닐 때만)
        if not explicit_store_match and any(haversine_km(p.latitude, p.longitude, olat, olng) < d
               for olat, olng in other_store_coords + other_sug_coords):
            continue
        # 다른 시설로 명시 연결(store_suggestion_id)된 사진 제외
        if p.store_suggestion_id:
            linked_sg = StoreSuggestion.query.get(p.store_suggestion_id)
            if linked_sg:
                lname = _normalize_store_name(linked_sg.top_name or linked_sg.name)
                if cur_name_n and lname and lname != cur_name_n:
                    continue
        # 메인 사진 + 추가 사진 모두 갤러리에 포함
        all_imgs = []
        if p.image_path:
            all_imgs.append(p.image_path)
        if p.extra_images:
            all_imgs.extend([e.strip() for e in p.extra_images.split(',') if e.strip()])
        for img_path in all_imgs:
            if img_path in seen_images:
                continue
            seen_images.add(img_path)
            up = StoreInfoVote.query.filter_by(photo_id=p.id, vote_type='up').count()
            down = StoreInfoVote.query.filter_by(photo_id=p.id, vote_type='down').count()
            my_vote = None
            my_comment = None
            if uid:
                v = StoreInfoVote.query.filter_by(photo_id=p.id, user_id=uid).first()
                my_vote = v.vote_type if v else None
                my_comment = v.comment if v else None
            comments = StoreInfoVote.query.filter_by(
                photo_id=p.id, vote_type='down'
            ).filter(StoreInfoVote.comment.isnot(None), StoreInfoVote.comment != '').order_by(StoreInfoVote.created_at.desc()).limit(5).all()
            comment_list = [{"user": User.query.get(c.user_id).username if User.query.get(c.user_id) else "익명", "text": c.comment, "date": c.created_at.strftime('%m/%d') if c.created_at else ""} for c in comments]

            _au = User.query.get(p.user_id) if p.user_id else None
            gallery.append({
                "image": img_path, "title": p.title or "", "id": p.id,
                "description": (p.description or "")[:200],
                "author": display_author(getattr(p, "user_id", None), p.author_name) or "익명",
                "author_email": view_email(_au.id, _au.email) if _au else None,
                "user_id": p.user_id,
                "created_at": p.created_at.strftime('%Y-%m-%d') if p.created_at else "",
                "meal_note": p.meal_note or "",
                "share_url": f"/share/detail/{p.id}",
                "up_count": up, "down_count": down, "my_vote": my_vote,
                "my_comment": my_comment, "comments": comment_list,
            })

    # StoreInfo 매칭 (이름 기반 조회가 이미 찾았으면 유지)
    if not store_info:
        all_si = StoreInfo.query.all()
        for si in all_si:
            if si.latitude and si.longitude and haversine_km(lat, lng, si.latitude, si.longitude) <= 0.15:
                store_info = si
                break

    # StoreSuggestion 매칭 (StoreInfo 없으면, 이름 기반 조회가 이미 찾았으면 유지)
    if not store_info and not suggestion:
        all_sugs = StoreSuggestion.query.filter(
            StoreSuggestion.lat.isnot(None), StoreSuggestion.lon.isnot(None)
        ).all()
        for sg in all_sugs:
            if sg.lat and sg.lon and haversine_km(lat, lng, sg.lat, sg.lon) <= 0.15:
                suggestion = sg
                break

    # 메뉴 정보 (StoreSuggestion 기준)
    menus = []
    all_sugs_for_menu = StoreSuggestion.query.filter(
        StoreSuggestion.lat.isnot(None), StoreSuggestion.lon.isnot(None)
    ).all()
    target_sg = suggestion
    if not target_sg:
        for sg in all_sugs_for_menu:
            if sg.lat and sg.lon and haversine_km(lat, lng, sg.lat, sg.lon) <= 0.15:
                target_sg = sg
                break
    if target_sg and target_sg.place_id:
        menus = StoreMenu.query.filter_by(place_id=target_sg.place_id).order_by(StoreMenu.sub_category).limit(20).all()

    # 투표 현황 (전체 합산)
    # down 투표 중 comment가 현재 시설 이름을 언급하는 것은 "다른 가게 아님, 이 가게" 확인이므로 틀린정보에서 제외
    photo_ids = list(set(g["id"] for g in gallery))
    if photo_ids:
        correct_count = StoreInfoVote.query.filter(StoreInfoVote.photo_id.in_(photo_ids), StoreInfoVote.vote_type=='up').count()
        down_votes = StoreInfoVote.query.filter(StoreInfoVote.photo_id.in_(photo_ids), StoreInfoVote.vote_type=='down').all()
        wrong_count = 0
        for dv in down_votes:
            dv_comment_n = _normalize_store_name(dv.comment or '')
            if cur_name_n and dv_comment_n and dv_comment_n == cur_name_n:
                continue  # 현재 시설 이름 확인 = 틀린정보 아님
            wrong_count += 1
    else:
        correct_count = 0
        wrong_count = 0

    # 회원 공유글 기반 기본정보 (StoreInfo가 없으면 위치로 묶인 공유글 제목/내용이 시설 기본정보)
    member_basic = None
    gallery_last_at = gallery[0].get('created_at') if gallery else None
    if not store_info and gallery:
        titles = [g["title"] for g in gallery if g.get("title")][:5]
        first_desc = next((g["description"] for g in gallery if g.get("description")), "")
        member_basic = {
            "titles": titles,
            "summary": first_desc[:200],
            "content_count": len(gallery),
            "last_share_at": gallery_last_at,
        }
    # StoreInfo가 있어도 마지막 영업공유시간이 비어있으면 갤러리 최신으로 표시
    last_share_display = None
    if store_info and store_info.last_share_at:
        last_share_display = store_info.last_share_at.strftime('%Y-%m-%d %H:%M')
    elif gallery_last_at:
        last_share_display = gallery_last_at

    user_points = 0
    if uid:
        u = User.query.get(uid)
        user_points = u.points if u else 0

    manager_info = None
    if store_info:
        if store_info.manager_user_id:
            mu = User.query.get(store_info.manager_user_id)
            manager_info = {
                "username": mu.username if mu else '?',
                "verified": bool(store_info.manager_verified),
                "requested": bool(store_info.manager_requested_at and not store_info.manager_verified),
                "verified_at": store_info.manager_verified_at.strftime('%Y-%m-%d') if store_info.manager_verified_at else None,
            }
        else:
            manager_info = {"username": None, "verified": False, "requested": False, "verified_at": None}

    # 편집 권한: 책임자(인증) 또는 리더/관리자
    can_edit = False
    if store_info and uid:
        if session.get('role') in ('admin', 'leader'):
            can_edit = True
        elif store_info.manager_verified and store_info.manager_user_id == uid:
            can_edit = True

    gallery.sort(key=lambda g: g.get('up_count', 0), reverse=True)

    return jsonify({
        "store_name": store_info.name if store_info else (suggestion.top_name if suggestion else (store_name or '')),
        "store_info_id": store_info.id if store_info else None,
        "category": (store_info.category if store_info else None) or '음식점',
        "phone": store_info.phone if store_info else (suggestion.phone if suggestion else None),
        "address": ((store_info.town or '') + ' ' + (store_info.village or '')).strip() if store_info else (suggestion.address if suggestion else ""),
        "store_link": (store_info.our_link or store_info.smartplace) if store_info else (suggestion.place_url if suggestion else None),
        "ai_profile": store_info.ai_profile if store_info else None,
        "business_hours": store_info.business_hours if store_info else None,
        "reservation_url": store_info.reservation_url if store_info else None,
        "detail_info": store_info.detail_info if store_info else None,
        "last_share_at": last_share_display,
        "member_basic": member_basic,
        "can_edit": can_edit,
        "lat": lat, "lng": lng,
        "manager": manager_info,
        "gallery": gallery,
        "menus": [{"name": m.name, "category": m.sub_category, "price": m.price} for m in menus],
        "correct_count": correct_count,
        "wrong_count": wrong_count,
        "user_points": user_points,
    })


@construction_bp.route('/construction/store-vote', methods=['POST'])
def store_info_vote():
    """사진 정보 맞/틀림 투표 (1니아 소모)"""
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401

    data = request.get_json(force=True)
    photo_id = data.get('photo_id')
    vote_type = data.get('vote_type', '')
    comment = (data.get('comment') or '').strip()

    if vote_type not in ('up', 'down'):
        return jsonify({"error": "잘못된 투표 유형입니다."}), 400
    if not photo_id:
        return jsonify({"error": "사진이 없습니다."}), 400

    user = User.query.get(uid)
    if not user or (user.points or 0) < 1:
        return jsonify({"error": "니아가 부족합니다."}), 400

    existing = StoreInfoVote.query.filter_by(photo_id=photo_id, user_id=uid).first()
    if existing:
        if existing.vote_type == vote_type and existing.comment == comment:
            return jsonify({"error": "이미 투표하셨습니다."}), 400
        existing.vote_type = vote_type
        if comment:
            existing.comment = comment
    else:
        v = StoreInfoVote(photo_id=photo_id, user_id=uid, vote_type=vote_type, comment=comment or None, cost=1)
        db.session.add(v)

    user.points = (user.points or 0) - 1
    db.session.commit()

    # 틀린정보 + 코멘트 → 관리자 검토 요청 생성
    review_msg = ""
    if vote_type == 'down' and comment:
        existing_review = StoreInfoReview.query.filter_by(photo_id=photo_id, reporter_id=uid, status='pending').first()
        if not existing_review:
            review = StoreInfoReview(photo_id=photo_id, reporter_id=uid, comment=comment)
            db.session.add(review)
            db.session.commit()
            review_msg = " → 관리자 검토 요청 전송"

    return jsonify({
        "success": True,
        "msg": f"투표 완료 (1니아 차감, 잔여 {user.points}니아){review_msg}",
        "user_points": user.points,
    })

@construction_bp.route('/construction/store-like', methods=['POST'])
def store_like():
    """가게 자체 좋아요/나빠요 토글 (무료)"""
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401

    data = request.get_json(force=True)
    store_key = (data.get('store_key') or '').strip()
    vote_type = data.get('vote_type', '')
    if not store_key or vote_type not in ('up', 'down'):
        return jsonify({"error": "잘못된 요청입니다."}), 400
    if not store_key.startswith('si:'):
        return jsonify({"error": "지원하지 않는 가게입니다."}), 400
    try:
        store_info_id = int(store_key[3:])
    except ValueError:
        return jsonify({"error": "잘못된 가게입니다."}), 400
    if not StoreInfo.query.get(store_info_id):
        return jsonify({"error": "가게를 찾을 수 없습니다."}), 404

    existing = StoreVote.query.filter_by(store_key=store_key, user_id=uid).first()
    if existing:
        if existing.vote_type == vote_type:
            db.session.delete(existing)
        else:
            existing.vote_type = vote_type
    else:
        db.session.add(StoreVote(store_key=store_key, user_id=uid, vote_type=vote_type))
    db.session.commit()

    up = StoreVote.query.filter_by(store_key=store_key, vote_type='up').count()
    down = StoreVote.query.filter_by(store_key=store_key, vote_type='down').count()
    mine = StoreVote.query.filter_by(store_key=store_key, user_id=uid).first()
    return jsonify({
        "success": True,
        "up_count": up,
        "down_count": down,
        "my_vote": mine.vote_type if mine else None,
    })

@construction_bp.route('/construction/local-scenery')
def construction_local_scenery():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    user = User.query.get(uid)
    if not user or not user.curr_town or not user.curr_village:
        return jsonify({"error": "등록된 주소(리)가 없습니다."}), 400
    now = datetime.now()
    cur_month = now.month
    season_months = {1,2,12} if cur_month in (1,2,12) else {3,4,5} if cur_month in (3,4,5) else {6,7,8} if cur_month in (6,7,8) else {9,10,11}
    season_name = '겨울' if cur_month in (1,2,12) else '봄' if cur_month in (3,4,5) else '여름' if cur_month in (6,7,8) else '가을'
    all_approved = ShareReport.query.filter_by(
        town=user.curr_town,
        village=user.curr_village,
        status='approved'
    ).order_by(ShareReport.created_at.desc()).all()

    # 장소 사전 (배지용): StoreSuggestion + StoreInfo 이름→(카테고리,전화) 매핑
    store_map = {}
    for ss in StoreSuggestion.query.all():
        store_map[ss.id] = {"name": ss.top_name, "category": ss.category or '음식점', "phone": ss.phone}
    from services.geocode import haversine as _hv
    store_infos = StoreInfo.query.all()

    def _place_of(s):
        """공유글의 연결 장소 반환 (ssid 우선, 없으면 150m 내 탐색)"""
        if s.store_suggestion_id and s.store_suggestion_id in store_map:
            p = dict(store_map[s.store_suggestion_id]); p['id'] = s.store_suggestion_id; return p
        if s.latitude and s.longitude:
            best = None; best_d = 0.16
            for si in store_infos:
                if si.latitude is None or si.longitude is None: continue
                d = _hv(s.latitude, s.longitude, si.latitude, si.longitude)
                if d < best_d:
                    best_d = d; best = {"id": None, "name": si.name, "category": si.category or '음식점', "phone": si.phone}
            if best: return best
        return None

    scenery = []
    for s in all_approved:
        if not s.image_path:
            continue
        if s.created_at and s.created_at.month in season_months and s.id:
            scenery.append(s)

    return jsonify({
        "town": user.curr_town,
        "village": user.curr_village,
        "season": season_name,
        "sceneries": [{
            "id": s.id,
            "title": s.title or "제목없음",
            "image_path": s.image_path,
            "description": (s.description or "")[:100],
            "created_at": s.created_at.strftime("%Y-%m-%d") if s.created_at else "",
            "latitude": s.latitude,
            "longitude": s.longitude,
            "meal_note": s.meal_note or '',
            "place": _place_of(s),
        } for s in scenery[:30]],
    })

# ---- 동네가게 관리 (Admin) ----
@construction_bp.route('/admin/stores')
def admin_stores():
    if session.get('role') not in ('admin','leader'):
        return "권한 없음", 403
    return _serve_spa()

@construction_bp.route('/admin/stores/new', methods=['GET','POST'])
def admin_stores_new():
    if session.get('role') not in ('admin','leader'):
        return "권한 없음", 403
    if request.method == 'POST':
        s = StoreInfo(
            name=request.form.get('name','').strip(),
            latitude=float(request.form.get('latitude',0) or 0),
            longitude=float(request.form.get('longitude',0) or 0),
            town=request.form.get('town','').strip(),
            village=request.form.get('village','').strip(),
            our_link=request.form.get('our_link','').strip(),
            store_homepage=request.form.get('store_homepage','').strip(),
            smartplace=request.form.get('smartplace','').strip(),
        )
        db.session.add(s)
        db.session.commit()
        return redirect('/admin/stores')
    return _serve_spa()

@construction_bp.route('/admin/stores/edit/<int:store_id>', methods=['GET','POST'])
def admin_stores_edit(store_id):
    if session.get('role') not in ('admin','leader'):
        return "권한 없음", 403
    s = StoreInfo.query.get_or_404(store_id)
    if request.method == 'POST':
        s.name = request.form.get('name','').strip()
        s.latitude = float(request.form.get('latitude',0) or 0)
        s.longitude = float(request.form.get('longitude',0) or 0)
        s.town = request.form.get('town','').strip()
        s.village = request.form.get('village','').strip()
        s.our_link = request.form.get('our_link','').strip()
        s.store_homepage = request.form.get('store_homepage','').strip()
        s.smartplace = request.form.get('smartplace','').strip()
        db.session.commit()
        return redirect('/admin/stores')
    return _serve_spa()

@construction_bp.route('/admin/stores/delete/<int:store_id>', methods=['POST'])
def admin_stores_delete(store_id):
    if session.get('role') not in ('admin','leader'):
        return jsonify({"status":"error"}), 403
    s = StoreInfo.query.get_or_404(store_id)
    db.session.delete(s)
    db.session.commit()
    return jsonify({"status":"success"})

@construction_bp.route('/admin/alerts')
def admin_alerts():
    if session.get('role') not in ('admin', 'leader', 'village_leader'):
        return "권한 없음", 403
    return _serve_spa()

@construction_bp.route('/admin/alerts/new', methods=['GET', 'POST'])
def admin_alerts_new():
    if session.get('role') not in ('admin', 'leader', 'village_leader'):
        return "권한 없음", 403
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        content = request.form.get('content', '').strip()
        alert_type = request.form.get('alert_type', 'general')
        urgency = request.form.get('urgency', 'normal')
        town = request.form.get('town', '').strip()
        village = request.form.get('village', '').strip()
        if not title:
            return "<script>alert('제목을 입력하세요.'); history.back();</script>"
        alert = VillageAlert(
            title=title, content=content, alert_type=alert_type, urgency=urgency,
            town=town, village=village,
            author_id=session.get('user_id'),
            author_name=session.get('username', '')
        )
        db.session.add(alert)
        db.session.flush()
        # 마을주민 자동 쪽지
        if town:
            recipients = User.query.filter(User.village_notify != False, User.town == town)
            if village:
                recipients = recipients.filter(User.village == village)
            for r in recipients.all():
                db.session.add(Message(sender_id=session.get('user_id'), sender_name='함께사는양평',
                    receiver_id=r.id, subject=f'🚨 마을소식: {title}',
                    content=f'[{town} {village}] {title}\n\n{content}\n\n자세한 내용은 위치기반안내 > 알림에서 확인하세요.',
                    sender_role=session.get('role','admin'), is_notice=True))
        db.session.commit()
        return redirect('/admin/alerts')
    user_town = session.get('town', '')
    user_village = session.get('village', '')
    towns = db.session.query(VillageAlert.town).distinct().all() if session.get('role') == 'admin' else [(user_town,)]
    return _serve_spa()

@construction_bp.route('/admin/alerts/edit/<int:alert_id>', methods=['GET', 'POST'])
def admin_alerts_edit(alert_id):
    if session.get('role') not in ('admin', 'leader', 'village_leader'):
        return "권한 없음", 403
    alert = VillageAlert.query.get_or_404(alert_id)
    if request.method == 'POST':
        alert.title = request.form.get('title', '').strip()
        alert.content = request.form.get('content', '').strip()
        alert.alert_type = request.form.get('alert_type', 'general')
        alert.urgency = request.form.get('urgency', 'normal')
        alert.is_active = request.form.get('is_active') == '1'
        if session.get('role') == 'admin':
            alert.town = request.form.get('town', '').strip()
            alert.village = request.form.get('village', '').strip()
        alert.updated_at = datetime.now()
        db.session.commit()
        return redirect('/admin/alerts')
    return _serve_spa()

@construction_bp.route('/admin/alerts/delete/<int:alert_id>', methods=['POST'])
def admin_alerts_delete(alert_id):
    if session.get('role') not in ('admin', 'leader', 'village_leader'):
        return "권한 없음", 403
    alert = VillageAlert.query.get_or_404(alert_id)
    db.session.delete(alert)
    db.session.commit()
    return redirect('/admin/alerts')

@construction_bp.route('/admin/construction-notices')
def admin_construction_notices():
    if not (has_page_access('admin_construction') or has_page_access('construction')):
        return "권한 없음", 403
    return _serve_spa()

@construction_bp.route('/api/admin/construction-notices')
def api_admin_construction_notices():
    if not (has_page_access('admin_construction') or has_page_access('construction')):
        return jsonify({"error": "forbidden"}), 403
    notices = ConstructionNotice.query.order_by(
        ConstructionNotice.start_date.is_(None),
        ConstructionNotice.start_date.desc()
    ).all()
    out = [{
        "id": n.id, "title": n.title, "location": n.location,
        "notice_type": n.notice_type, "source": n.source,
        "start_date": n.start_date.strftime('%Y-%m-%d') if n.start_date else None,
        "end_date": n.end_date.strftime('%Y-%m-%d') if n.end_date else None,
        "is_active": n.is_active,
        "latitude": n.latitude, "longitude": n.longitude,
    } for n in notices]
    return jsonify({"notices": out})

@construction_bp.route('/api/admin/construction-notices/<int:notice_id>/toggle', methods=['POST'])
def api_admin_construction_notices_toggle(notice_id):
    if not (has_page_access('admin_construction') or has_page_access('construction')):
        return jsonify({"error": "forbidden"}), 403
    n = ConstructionNotice.query.get_or_404(notice_id)
    n.is_active = not n.is_active
    db.session.commit()
    return jsonify({"id": n.id, "is_active": n.is_active})

@construction_bp.route('/api/user/unread')
def api_user_unread():
    uid = session.get('user_id')
    if not uid: return jsonify({"count": 0})
    count = Message.query.filter_by(receiver_id=uid, is_read=False, receiver_deleted=False).count()
    return jsonify({"count": count})

@construction_bp.route('/api/construction/unread')
def api_construction_unread():
    uid = session.get('user_id')
    user = User.query.get(uid) if uid else None
    alerts = 0
    if user and user.town:
        alerts = VillageAlert.query.filter_by(is_active=True, town=user.town).count()
    return jsonify({"alerts": alerts, "heritage": 0, "scenery": 0})

@construction_bp.route('/construction/safetydata')
def construction_safetydata():
    from services.safetydata import get_yangpyeong_safety, TYPE_NAMES
    data = get_yangpyeong_safety()
    total = sum(len(v) for v in data.values())
    return jsonify({"available": True, "total": total, "types": {k: {"name": TYPE_NAMES.get(k,k), "items": v[:10]} for k, v in data.items() if v}}) 

@construction_bp.route('/api/user/location', methods=['GET','POST'])
def api_user_location():
    if request.method == 'POST':
        uid = session.get('user_id')
        if not uid: return jsonify({"status":"error","msg":"login"})
        user = User.query.get(uid)
        loc = request.get_json().get('manual_loc','')
        if not loc: return jsonify({"status":"error","msg":"need location"})
        parts = loc.strip().split()
        if len(parts) >= 2:
            user.curr_town = parts[0]
            user.curr_village = parts[1]
            user.location_updated_at = datetime.now()
            db.session.commit()
            return jsonify({"status":"success","msg":"ok"})
        return jsonify({"status":"error","msg":"format"})
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "login"}), 401
    from models import User
    user = User.query.get(uid)
    if not user:
        return jsonify({"error": "not_found"}), 404
    return jsonify({"town": user.curr_town or "", "village": user.curr_village or "", "address": user.curr_address or "", "home_town": user.town or "", "home_village": user.village or ""})

@construction_bp.route('/construction/refresh')
def construction_refresh():
    if session.get('role') not in ('admin', 'leader'):
        return "권한 없음", 403
    from flask import current_app
    from config import Config
    dg_key = getattr(Config, 'DATA_GO_KR_API_KEY', '')
    gg_key = getattr(Config, 'GG_TRAFFIC_API_KEY', '')
    build_key = getattr(Config, 'GG_BUILDING_API_KEY', '')
    arch_hub_key = getattr(Config, 'ARCH_HUB_API_KEY', '')
    odcloud_key = getattr(Config, 'ODCLOUD_API_KEY', '')
    if not dg_key and not gg_key and not build_key and not arch_hub_key:
        return "<script>alert('API 키가 설정되지 않았습니다. config.py를 확인하세요.'); history.back();</script>"
    import threading
    if dg_key:
        threading.Thread(target=sync_construction_notices, args=(current_app._get_current_object(), dg_key)).start()
    if gg_key:
        threading.Thread(target=sync_traffic_incidents, args=(current_app._get_current_object(), gg_key)).start()
        threading.Thread(target=sync_congestion_info, args=(current_app._get_current_object(), gg_key)).start()
    if build_key:
        from services.construction import sync_building_permits
        threading.Thread(target=sync_building_permits, args=(current_app._get_current_object(), build_key)).start()
    if arch_hub_key:
        from services.construction import sync_architecture_hub
        threading.Thread(target=sync_architecture_hub, args=(current_app._get_current_object(), arch_hub_key)).start()
    if odcloud_key:
        from services.construction import sync_odcloud_building
        threading.Thread(target=sync_odcloud_building, args=(current_app._get_current_object(), odcloud_key)).start()
    from services.construction import geocode_missing_notices
    threading.Thread(target=geocode_missing_notices, args=(current_app._get_current_object(),)).start()
    return "<script>alert('정보 갱신이 시작되었습니다.'); location.href='/construction';</script>"

# --- [상시 서비스 3종] ---


def _unit_of(loc):
    if not loc:
        return ''
    s = str(loc).replace('경기도', '').replace('양평군', '')
    for suf in ('면', '읍', '동', '리'):
        i = s.find(suf)
        if i >= 0:
            return s[max(0, i - 4):i + 1].strip()
    return ''

@construction_bp.route('/api/construction/notices')
def api_construction_notices():
    # 도로명 주소 누락 시 백그라운드 역지오코딩 1회 자동 수행
    global _ADDR_BACKFILL_RUNNING
    if not _ADDR_BACKFILL_RUNNING:
        try:
            missing = ConstructionNotice.query.filter(
                ConstructionNotice.is_active == True,
                db.or_(ConstructionNotice.address.is_(None), ConstructionNotice.address == ''),
            ).first()
            if missing:
                _ADDR_BACKFILL_RUNNING = True
                from services.construction import geocode_missing_notices
                import threading
                def _run():
                    try:
                        geocode_missing_notices(current_app._get_current_object())
                    finally:
                        global _ADDR_BACKFILL_RUNNING
                        _ADDR_BACKFILL_RUNNING = False
                threading.Thread(target=_run).start()
        except Exception:
            _ADDR_BACKFILL_RUNNING = False
    notices = ConstructionNotice.query.filter(
        ConstructionNotice.is_active == True
    ).all()
    gps_lat = request.args.get('lat', type=float)
    gps_lng = request.args.get('lng', type=float)
    ref_lat = ref_lng = None
    town = village = ''
    uid = session.get('user_id')
    user = User.query.get(uid) if uid else None
    if gps_lat and gps_lng:
        ref_lat, ref_lng = gps_lat, gps_lng
        try:
            from services.geocode import gps_to_town_village
            t, v = gps_to_town_village(gps_lat, gps_lng)
            town, village = t or '', v or ''
        except Exception:
            pass
    else:
        if user and (user.curr_latitude or user.reg_latitude):
            ref_lat = user.curr_latitude or user.reg_latitude
            ref_lng = user.curr_longitude or user.reg_longitude
            town = user.curr_town or ''
            village = user.curr_village or ''
    user_unit = _unit_of(village or (getattr(user, 'curr_address', '') if user else '') or '')
    out = []
    for n in notices:
        d = None
        if ref_lat and n.latitude and n.longitude:
            d = round(haversine_km(ref_lat, ref_lng, n.latitude, n.longitude), 1)
        out.append({
            "id": n.id, "title": n.title, "description": n.description,
            "location": n.location, "address": n.address, "latitude": n.latitude, "longitude": n.longitude,
            "notice_type": n.notice_type, "source": n.source,
            "start_date": n.start_date.strftime('%Y-%m-%d') if n.start_date else None,
            "end_date": n.end_date.strftime('%Y-%m-%d') if n.end_date else None,
            "distance_km": d,
            "unit": _unit_of(n.location),
        })
    if ref_lat:
        out.sort(key=lambda x: (
            0 if (user_unit and x['unit'] == user_unit) else 1,
            x['distance_km'] if x['distance_km'] is not None else 999,
            -int((x['start_date'] or '0000-00-00').replace('-', '') or 0),
        ))
    return jsonify({"notices": out, "town": town, "village": village,
                    "based_on": "gps" if (gps_lat and gps_lng) else "home"})

@construction_bp.route('/api/construction/alerts')
def api_construction_alerts():
    alerts = VillageAlert.query.filter_by(is_active=True).order_by(VillageAlert.created_at.desc()).limit(20).all()
    out = [{
        "id": a.id, "title": a.title, "content": a.content,
        "alert_type": a.alert_type, "urgency": a.urgency,
        "town": a.town, "village": a.village,
        "created_at": a.created_at.strftime('%Y-%m-%d %H:%M') if a.created_at else None,
    } for a in alerts]
    return jsonify({"alerts": out})

@construction_bp.route('/api/facilities')
def api_facilities():
    ftype = request.args.get('type', 'toilet')
    facs = PublicFacility.query.filter_by(facility_type=ftype, is_active=True).all()
    uid = session.get('user_id')
    home_lat = home_lng = None
    if uid:
        user = User.query.get(uid)
        if user and (user.curr_latitude or user.reg_latitude):
            home_lat = user.curr_latitude or user.reg_latitude
            home_lng = user.curr_longitude or user.reg_longitude
    out = []
    for f in facs:
        d = None
        if home_lat and f.latitude and f.longitude:
            d = round(haversine_km(home_lat, home_lng, f.latitude, f.longitude), 1)
        out.append({
            "id": f.id, "name": f.name, "address": f.address,
            "latitude": f.latitude, "longitude": f.longitude,
            "open_hr": f.open_hr, "tel": f.tel, "manager": f.manager,
            "emergency_bell": f.emergency_bell, "cctv": f.cctv,
            "facility_type": f.facility_type, "distance_km": d,
            "is_community": f.is_community, "status": f.status,
            "verified_count": f.verified_count, "reject_count": f.reject_count,
            "notes": f.notes, "photo_url": f.photo_url,
            "submitted_by": f.submitted_by,
        })
    if home_lat:
        out.sort(key=lambda x: x['distance_km'] if x['distance_km'] is not None else 999)
    return jsonify({"facilities": out, "type": ftype})


@construction_bp.route('/api/geocode')
def api_geocode():
    q = request.args.get('q', '').strip()
    if not q:
        return jsonify({"error": "주소를 입력하세요."}), 400
    from config import Config
    from services.transit import geocode_address
    geo = geocode_address(q, Config.KAKAO_REST_API_KEY, Config.NAVER_SEARCH_CLIENT_ID or Config.NAVER_CLIENT_ID, Config.NAVER_SEARCH_CLIENT_SECRET or Config.NAVER_CLIENT_SECRET)
    if not geo or not geo.get("lat"):
        return jsonify({"error": "주소를 찾지 못했습니다."}), 404
    return jsonify({"lat": geo["lat"], "lng": geo["lng"], "address": geo.get("address") or q})


@construction_bp.route('/api/facilities/map')
def api_facilities_map():
    ftype = request.args.get('type', 'toilet')
    facs = PublicFacility.query.filter_by(is_active=True)
    if ftype and ftype not in ('all', 'ALL'):
        types = [t.strip() for t in ftype.split(',') if t.strip()]
        if types:
            facs = facs.filter(PublicFacility.facility_type.in_(types))
    facs = facs.all()
    uid = session.get('user_id')
    user_reports = {}
    home_lat = home_lng = None
    if uid:
        user = User.query.get(uid)
        if user and (user.curr_latitude or user.reg_latitude):
            home_lat = user.curr_latitude or user.reg_latitude
            home_lng = user.curr_longitude or user.reg_longitude
        reports = FacilityReport.query.filter_by(user_id=uid).all()
        for r in reports:
            user_reports[r.facility_id] = r.report_type
    items = []
    for f in facs:
        d = None
        if home_lat and f.latitude and f.longitude:
            d = round(haversine_km(home_lat, home_lng, f.latitude, f.longitude), 1)
        items.append({
            "id": f.id, "name": f.name, "lat": f.latitude, "lng": f.longitude,
            "address": f.address, "status": f.status or 'active',
            "is_community": f.is_community, "source": f.source,
            "verified_count": f.verified_count or 0, "reject_count": f.reject_count or 0,
            "open_hr": f.open_hr, "tel": f.tel, "notes": f.notes,
            "my_report": user_reports.get(f.id), "distance_km": d,
            "gender_type": f.gender_type or 'mixed', "accessible": f.accessible or False,
            "facility_type": f.facility_type or 'toilet',
        })
    if home_lat:
        items.sort(key=lambda x: x['distance_km'] if x['distance_km'] is not None else 999)
    items = items[:200]
    from config import Config
    return jsonify({"facilities": items, "type": ftype,
                    "naver_map_key": Config.NAVER_MAP_CLIENT_ID})


@construction_bp.route('/api/facilities', methods=['POST'])
def api_facilities_create():
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    data = request.get_json()
    name = (data.get('name') or '').strip()
    try:
        lat = float(data.get('latitude'))
        lng = float(data.get('longitude'))
    except (TypeError, ValueError):
        lat = lng = None
    if not name or not lat or not lng:
        return jsonify({"error": "이름과 위치가 필요합니다."}), 400
    f = PublicFacility(
        facility_type=data.get('facility_type', 'toilet'),
        name=name, address=(data.get('address') or '').strip(),
        latitude=lat, longitude=lng,
        open_hr=(data.get('open_hr') or '').strip(),
        tel=(data.get('tel') or '').strip(),
        notes=(data.get('notes') or '').strip(),
        gender_type=data.get('gender_type') or 'mixed',
        accessible=bool(data.get('accessible', False)),
        source='community', is_community=True, submitted_by=uid,
        status='active',
    )
    db.session.add(f)
    db.session.commit()
    return jsonify({"success": True, "id": f.id, "msg": "화장실이 등록되었습니다."})


@construction_bp.route('/api/facilities/<int:fid>', methods=['PUT'])
def api_facilities_update(fid):
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    f = PublicFacility.query.get_or_404(fid)
    role = session.get('role', '')
    if f.is_community:
        # 주민 등록 시설은 등록자 본인 또는 관리자/마을지기만 수정 가능
        if f.submitted_by != uid and role not in ('admin', 'leader'):
            return jsonify({"error": "수정 권한이 없습니다."}), 403
    else:
        # 공공 시설은 관리자/마을지기만 수정 가능
        if role not in ('admin', 'leader'):
            return jsonify({"error": "수정 권한이 없습니다."}), 403
    data = request.get_json()
    for field in ['name', 'address', 'open_hr', 'tel', 'notes', 'status', 'photo_url', 'gender_type']:
        if field in data:
            setattr(f, field, (data[field] or '').strip() if isinstance(data[field], str) else data[field])
    if 'accessible' in data:
        f.accessible = bool(data['accessible'])
    for field in ['latitude', 'longitude']:
        if field in data and data[field] is not None:
            setattr(f, field, float(data[field]))
    f.updated_at = datetime.now()
    db.session.commit()
    return jsonify({"success": True, "msg": "수정되었습니다."})


@construction_bp.route('/api/facilities/<int:fid>/report', methods=['POST'])
def api_facilities_report(fid):
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    f = PublicFacility.query.get_or_404(fid)
    data = request.get_json()
    report_type = data.get('report_type', '')
    comment = (data.get('comment') or '').strip()
    if report_type not in ('verify', 'reject', 'memo'):
        return jsonify({"error": "잘못된 보고 유형입니다."}), 400
    existing = FacilityReport.query.filter_by(facility_id=fid, user_id=uid, report_type=report_type).first()
    if existing:
        existing.comment = comment
        existing.created_at = datetime.now()
    else:
        r = FacilityReport(facility_id=fid, user_id=uid, report_type=report_type, comment=comment)
        db.session.add(r)
    if report_type == 'verify':
        f.verified_count = (f.verified_count or 0) + (0 if existing else 1)
    elif report_type == 'reject':
        f.reject_count = (f.reject_count or 0) + (0 if existing else 1)
    db.session.commit()
    return jsonify({"success": True, "msg": "보고가 접수되었습니다.",
                    "verified_count": f.verified_count, "reject_count": f.reject_count})

@construction_bp.route('/construction/refresh-facilities', methods=['POST'])
def refresh_facilities():
    if session.get('role') not in ('admin', 'leader'):
        return jsonify({"error": "권한 없음"}), 403
    from config import Config
    key = getattr(Config, 'GG_PUBLTOLT_API_KEY', '') or getattr(Config, 'SAFEMAP_API_KEY', '')
    if not key:
        return jsonify({"error": "API 키 미설정"}), 400
    from services.construction import sync_public_facilities
    sync_public_facilities(current_app._get_current_object(), key)
    return jsonify({"status": "success", "msg": "편의시설 동기화 완료"})


# ── 네이버 플레이스 자동 검색 ──

@construction_bp.route('/construction/naver-search')
def naver_place_search():
    """좌표 기반 네이버 로컬 검색 — 가게 자동 등록용"""
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    lat = request.args.get('lat', type=float)
    lng = request.args.get('lng', type=float)
    query = request.args.get('query', '').strip()
    if not lat or not lng:
        return jsonify({"error": "좌표가 필요합니다."}), 400

    naver_id = Config.NAVER_SEARCH_CLIENT_ID or getattr(Config, 'NAVER_CLIENT_ID', '')
    naver_secret = Config.NAVER_SEARCH_CLIENT_SECRET or getattr(Config, 'NAVER_CLIENT_SECRET', '')

    # 1) 역지오코딩으로 주소 획득
    from services.transit import reverse_geocode
    geo = reverse_geocode(lat, lng, naver_id=naver_id, naver_secret=naver_secret)
    address = geo.get('address', '') if geo else ''

    # 2) 네이버 로컬 검색
    results = []
    if naver_id and naver_secret:
        import requests as _req
        search_query = query or address or f"양평 음식점"
        try:
            r = _req.get(
                'https://openapi.naver.com/v1/search/local.json',
                headers={
                    'X-Naver-Client-Id': naver_id,
                    'X-Naver-Client-Secret': naver_secret,
                },
                params={'query': search_query, 'display': 10,
                        'x': str(lng), 'y': str(lat)},
                timeout=10,
            )
            if r.status_code == 200:
                items = r.json().get('items', [])
                for item in items:
                    results.append({
                        'name': item.get('title', '').replace('<b>', '').replace('</b>', ''),
                        'category': item.get('category', ''),
                        'address': item.get('address', '') or item.get('roadAddress', ''),
                        'phone': item.get('telephone', ''),
                        'link': item.get('link', ''),
                        'mapx': item.get('mapx', ''),
                        'mapy': item.get('mapy', ''),
                        'dist': item.get('distance', ''),
                    })
        except Exception as e:
            current_app.logger.warning(f"네이버 로컬 검색 실패: {e}")

    return jsonify({
        'address': address,
        'results': results,
    })


@construction_bp.route('/construction/photo-nearby-stores')
def photo_nearby_stores():
    """사진 좌표 기반 네이버맵 100m 이내 가게 검색 (전체 또는 특정 사진)"""
    naver_id = Config.NAVER_SEARCH_CLIENT_ID or getattr(Config, 'NAVER_CLIENT_ID', '')
    naver_secret = Config.NAVER_SEARCH_CLIENT_SECRET or getattr(Config, 'NAVER_CLIENT_SECRET', '')
    if not naver_id or not naver_secret:
        return jsonify({"error": "네이버 API 키가 설정되지 않았습니다."}), 500

    import requests as _req

    photo_id = request.args.get('photo_id', type=int)
    town = request.args.get('town', '')
    village = request.args.get('village', '')

    if photo_id:
        photos = [ShareReport.query.get(photo_id)]
        photos = [p for p in photos if p and p.latitude and p.longitude]
    else:
        q = ShareReport.query.filter_by(status='approved')
        if town:
            q = q.filter_by(town=town)
        if village:
            q = q.filter_by(village=village)
        photos = q.filter(ShareReport.latitude.isnot(None), ShareReport.longitude.isnot(None)).all()

    results = []
    for p in photos[:30]:  # 최대 30장
        try:
            r = _req.get(
                'https://openapi.naver.com/v1/search/local.json',
                headers={
                    'X-Naver-Client-Id': naver_id,
                    'X-Naver-Client-Secret': naver_secret,
                },
                params={
                    'query': f'{p.town or "양평"} 음식점 카페',
                    'display': 10,
                    'x': str(p.longitude),
                    'y': str(p.latitude),
                },
                timeout=8,
            )
            if r.status_code == 200:
                items = r.json().get('items', [])
                stores = []
                for item in items:
                    mapx = int(item.get('mapx', 0)) / 1e7  # 네이버 microdegree → 도
                    mapy = int(item.get('mapy', 0)) / 1e7
                    dist_m = int(haversine_km(mapy, mapx, p.latitude, p.longitude) * 1000)
                    if dist_m <= 100:
                        stores.append({
                            'name': item.get('title', '').replace('<b>', '').replace('</b>', ''),
                            'category': item.get('category', ''),
                            'phone': item.get('telephone', ''),
                            'address': item.get('address', '') or item.get('roadAddress', ''),
                            'distance': dist_m,
                        })
                results.append({
                    'photo_id': p.id,
                    'title': p.title,
                    'lat': p.latitude,
                    'lng': p.longitude,
                    'stores': stores,
                })
        except Exception as e:
            current_app.logger.warning(f"사진 {p.id} 네이버 검색 실패: {e}")

    return jsonify({"results": results, "total": len(results)})


@construction_bp.route('/construction/auto-register-store', methods=['POST'])
def auto_register_store():
    """네이버 플레이스 검색 결과로 StoreInfo 자동 등록"""
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    user = User.query.get(uid)
    if not user:
        return jsonify({"error": "사용자 없음"}), 400
    town = user.town or user.curr_town
    village = user.village or user.curr_village

    data = request.get_json() or {}
    name = data.get('name', '').strip()
    phone = data.get('phone', '').strip()
    address = data.get('address', '').strip()
    link = data.get('link', '').strip()
    mapx = data.get('mapx')  # 경도 (네이버 API 형식: 정수 * 10000000)
    mapy = data.get('mapy')  # 위도

    if not name:
        return jsonify({"error": "가게 이름이 필요합니다."}), 400

    # 네이버 좌표 → 십진수 변환
    lng = float(mapx) / 1e7 if mapx else None
    lat = float(mapy) / 1e7 if mapy else None

    # 중복 체크 (같은 이름 + 같은 동네)
    existing = StoreInfo.query.filter_by(name=name, town=town, village=village).first()
    if existing:
        return jsonify({"error": "이미 등록된 가게입니다.", "id": existing.id}), 409

    si = StoreInfo(
        name=name,
        latitude=lat,
        longitude=lng,
        town=town,
        village=village,
        phone=phone or None,
        our_link=link or None,
    )
    db.session.add(si)
    db.session.commit()
    return jsonify({"success": True, "id": si.id, "msg": f"'{name}' 가게가 등록되었습니다."})


# ─── 가게 이름 추천/투표 ───────────────────────────────────────────────
def _make_group_key(lat, lng):
    """좌표를 소수점 3자리로 반올림하여 그룹 키 생성 (约 110m 격자)"""
    return f"{round(float(lat), 3)}_{round(float(lng), 3)}"


@construction_bp.route('/construction/store-name-recommendations')
def store_name_recommendations():
    """특정 좌표 근처 가게 이름 추천 목록 반환"""
    lat = request.args.get('lat', '0')
    lng = request.args.get('lng', '0')
    group_key = _make_group_key(lat, lng)

    # 투표된 이름 목록 (vote_count 기준)
    from sqlalchemy import func
    rows = (
        db.session.query(StoreNameVote.name, func.count(StoreNameVote.id).label('votes'))
        .filter_by(group_key=group_key)
        .group_by(StoreNameVote.name)
        .order_by(func.count(StoreNameVote.id).desc())
        .all()
    )
    # 사용자 투표 현황
    uid = session.get('user_id')
    my_votes = set()
    if uid:
        my_votes = {v.name for v in StoreNameVote.query.filter_by(group_key=group_key, user_id=uid).all()}

    total_users = db.session.query(func.count(db.distinct(StoreNameVote.user_id))).filter_by(group_key=group_key).scalar() or 0

    recommendations = []
    for r in rows:
        pct = round(r.votes / total_users * 100, 1) if total_users else 0
        recommendations.append({
            "name": r.name,
            "votes": r.votes,
            "pct": pct,
            "voted": r.name in my_votes,
        })

    return jsonify({
        "group_key": group_key,
        "recommendations": recommendations,
        "total_users": total_users,
        "my_votes": list(my_votes),
    })


@construction_bp.route('/construction/store-name-suggest', methods=['POST'])
def store_name_suggest():
    """가게 이름 추천 등록 (또는 기존 이름에 투표)"""
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다"}), 401

    data = request.get_json(force=True)
    name = (data.get('name') or '').strip()
    lat = data.get('lat', 0)
    lng = data.get('lng', 0)

    if not name:
        return jsonify({"error": "이름을 입력하세요"}), 400
    if len(name) > 50:
        return jsonify({"error": "이름은 50자 이내로 입력하세요"}), 400

    group_key = _make_group_key(lat, lng)

    # 이미 해당 가게에서 이 이름을 추천했는지 확인
    existing = StoreNameVote.query.filter_by(group_key=group_key, name=name, user_id=uid).first()
    if existing:
        return jsonify({"error": "이미 추천하셨습니다", "voted": True}), 200

    vote = StoreNameVote(group_key=group_key, name=name, user_id=uid)
    db.session.add(vote)
    db.session.commit()
    return jsonify({"success": True, "msg": f"'{name}'을(를) 추천했습니다."})


@construction_bp.route('/construction/store-name-cancel-vote', methods=['POST'])
def store_name_cancel_vote():
    """추천 취소"""
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다"}), 401

    data = request.get_json(force=True)
    name = (data.get('name') or '').strip()
    lat = data.get('lat', 0)
    lng = data.get('lng', 0)
    group_key = _make_group_key(lat, lng)

    vote = StoreNameVote.query.filter_by(group_key=group_key, name=name, user_id=uid).first()
    if vote:
        db.session.delete(vote)
        db.session.commit()
    return jsonify({"success": True})


@construction_bp.route('/construction/store-name-apply', methods=['POST'])
def store_name_apply():
    """최다 득표 이름을 StoreInfo 이름으로 반영 (관리자 또는 일정 투표 수 이상)"""
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다"}), 401

    data = request.get_json(force=True)
    lat = data.get('lat', 0)
    lng = data.get('lng', 0)
    town = data.get('town', '')
    village = data.get('village', '')
    group_key = _make_group_key(lat, lng)

    # 최다 득표 이름 찾기
    from sqlalchemy import func
    top = (
        db.session.query(StoreNameVote.name, func.count(StoreNameVote.id).label('votes'))
        .filter_by(group_key=group_key)
        .group_by(StoreNameVote.name)
        .order_by(func.count(StoreNameVote.id).desc())
        .first()
    )
    if not top:
        return jsonify({"error": "추천된 이름이 없습니다"}), 400

    # 150m 이내 StoreInfo 찾아서 이름 업데이트
    store_infos = StoreInfo.query.filter_by(town=town, village=village).all()
    target = None
    for si in store_infos:
        if si.latitude and si.longitude:
            d = haversine_km(si.latitude, si.longitude, float(lat), float(lng))
            if d <= 0.15:
                target = si
                break

    if target:
        target.name = top[0]
        db.session.commit()
        return jsonify({"success": True, "name": top[0], "msg": f"가게 이름이 '{top[0]}'(으)로 변경되었습니다."})

    # StoreInfo 없으면 새로 생성
    si = StoreInfo(name=top[0], town=town, village=village, latitude=float(lat), longitude=float(lng))
    db.session.add(si)
    db.session.commit()
    return jsonify({"success": True, "name": top[0], "msg": f"가게 '{top[0]}'이(가) 새로 등록되었습니다."})


# ─── 관리자: 사진 정보 수정 검토 ──────────────────────────────────────
@construction_bp.route('/construction/admin/reviews')
def admin_store_reviews():
    """관리자용 검토 대기 목록"""
    uid = session.get('user_id')
    user = User.query.get(uid) if uid else None
    if not user or not user.is_admin:
        return jsonify({"error": "관리자만 접근 가능합니다."}), 403

    status = request.args.get('status', 'pending')
    reviews = StoreInfoReview.query.filter_by(status=status).order_by(StoreInfoReview.created_at.desc()).all()

    result = []
    for r in reviews:
        photo = ShareReport.query.get(r.photo_id)
        reporter = User.query.get(r.reporter_id)
        result.append({
            "id": r.id,
            "photo_id": r.photo_id,
            "photo_image": photo.image_path if photo else None,
            "photo_title": photo.title if photo else "",
            "store_name": "",
            "comment": r.comment,
            "reporter_name": reporter.nickname if reporter else "익명",
            "status": r.status,
            "created_at": r.created_at.strftime('%m/%d %H:%M') if r.created_at else "",
        })
        # 사진 좌표로 StoreInfo 매칭
        if photo and photo.latitude and photo.longitude:
            for si in StoreInfo.query.all():
                if si.latitude and si.longitude and haversine_km(photo.latitude, photo.longitude, si.latitude, si.longitude) <= 0.15:
                    result[-1]["store_name"] = si.name
                    break

    return jsonify({"reviews": result, "total": len(result)})


@construction_bp.route('/construction/admin/review/<int:review_id>/<string:action>', methods=['POST'])
def admin_review_action(review_id, action):
    """관리자 검토 반영/반려"""
    uid = session.get('user_id')
    user = User.query.get(uid) if uid else None
    if not user or not user.is_admin:
        return jsonify({"error": "관리자만 접근 가능합니다."}), 403

    review = StoreInfoReview.query.get(review_id)
    if not review:
        return jsonify({"error": "검토 요청을 찾을 수 없습니다."}), 404
    if review.status != 'pending':
        return jsonify({"error": "이미 처리된 요청입니다."}), 400

    review.status = 'approved' if action == 'approve' else 'rejected'
    review.reviewed_by = uid
    review.reviewed_at = datetime.now()

    # 반영 시: 정보 제공자에게 1니아 보상
    if action == 'approve':
        reporter = User.query.get(review.reporter_id)
        if reporter:
            reporter.points = (reporter.points or 0) + 1
            review.reward_given = True

    db.session.commit()

    return jsonify({
        "success": True,
        "msg": f"{'반영' if action == 'approve' else '반려'} 완료" + (f" (제공자 {review.reporter_id}번에게 1니아 지급)" if action == "approve" else ""),
    })


@construction_bp.route('/construction/store-ai-profile/<int:store_info_id>', methods=['POST'])
def store_ai_profile(store_info_id):
    """AI가 같은 가게이름 정보를 모아 가게 프로필 통합 생성 (admin/leader 전용)"""
    uid = session.get('user_id')
    if not uid:
        return jsonify({"error": "로그인이 필요합니다."}), 401
    user = User.query.get(uid)
    if not user or user.role not in ('admin', 'leader'):
        return jsonify({"error": "관리자/리더만 가능합니다."}), 403

    si = StoreInfo.query.get_or_404(store_info_id)

    # 같은 이름의 모든 소스 수집
    sources = {
        "store_info": {"id": si.id, "name": si.name, "phone": si.phone, "address": f"{si.town} {si.village}"},
        "store_suggestions": [],
        "store_menus": [],
        "share_reports": [],
    }

    # StoreSuggestion에서 같은 이름 검색
    sugs = StoreSuggestion.query.filter(StoreSuggestion.name.ilike(f'%{si.name}%')).all()
    for sg in sugs:
        sources["store_suggestions"].append({
            "name": sg.name, "votes": sg.vote_count, "phone": sg.phone,
            "address": sg.address, "place_url": sg.place_url,
        })
        # 해당 suggestion의 메뉴도 수집
        menus = StoreMenu.query.filter_by(place_id=sg.place_id).all()
        for m in menus:
            sources["store_menus"].append({"name": m.name, "category": m.sub_category, "price": m.price})

    # ShareReport에서 같은 위치(150m)의 후기 수집
    last_share = None
    if si.latitude and si.longitude:
        nearby = ShareReport.query.filter_by(status='approved') \
            .order_by(ShareReport.created_at.desc()).all()
        for r in nearby:
            if r.latitude and r.longitude and haversine_km(si.latitude, si.longitude, r.latitude, r.longitude) <= 0.15:
                sources["share_reports"].append({
                    "title": r.title, "description": (r.description or "")[:300],
                    "author": display_author(getattr(r, "user_id", None), r.author_name), "likes": r.like_count,
                    "meal_note": r.meal_note or '',
                    "created_at": r.created_at.strftime('%Y-%m-%d') if r.created_at else '',
                })
                if not last_share:
                    last_share = r.created_at

    # AI 프로필 생성 (Gemini API) — JSON으로 받아 구조화
    import json as _json
    import requests as _requests
    prompt = f"""다음은 "{si.name}" 시설({si.category or '음식점'})에 대한 수집된 정보입니다.
회원 공유글·메뉴·제안 정보를 종합해 시설 프로필을 정리해주세요.

반드시 아래 JSON 형식으로만 반환하세요 (마크다운 코드블록 없이):
{{
  "profile": "3-5문장 시설 소개 (특징, 분위기, 회원 후기 요약)",
  "business_hours": "영업시간 추정 (공유글/메뉴 정보에서 유추. 없으면 빈 문자열)",
  "menu_highlights": "대표 메뉴 3-5개 (가격 포함, 없으면 빈 문자열)",
  "reservation_info": "예약 관련 정보 (없으면 빈 문자열)"
}}

수집된 정보:
{_json.dumps(sources, ensure_ascii=False, indent=2)}
"""

    from config import Config
    api_key = getattr(Config, 'MOTIF_API_KEY', '')
    ai_profile = None
    if api_key:
        try:
            r = _requests.post(getattr(Config, 'MOTIF_BASE_URL', 'https://api.groq.com/openai/v1').rstrip('/') + '/chat/completions',
                headers={'Authorization': 'Bearer ' + api_key, 'Content-Type': 'application/json'},
                json={'model': getattr(Config, 'GROQ_MODEL', 'openai/gpt-oss-120b'),
                      'messages': [{'role': 'user', 'content': prompt}],
                      'temperature': 0.3}, timeout=45)
            raw = r.json()['choices'][0]['message']['content'].strip()
            # JSON 파싱 시도 (코드블록 제거)
            cleaned = raw
            if cleaned.startswith('```'):
                cleaned = cleaned.split('\n', 1)[1].rsplit('```', 1)[0].strip()
            try:
                parsed = _json.loads(cleaned)
                ai_profile = (parsed.get('profile') or '').strip()
                # 구조화 필드 자동 저장 (비어있지 않을 때만)
                if parsed.get('business_hours') and not si.business_hours:
                    si.business_hours = parsed['business_hours'].strip()[:200]
                if parsed.get('reservation_info') and not si.reservation_url:
                    # reservation_info가 URL이면 그대로, 아니면 detail에 기록
                    ri = parsed['reservation_info'].strip()
                    if ri.startswith('http'):
                        si.reservation_url = ri[:500]
                if parsed.get('menu_highlights'):
                    mh = parsed['menu_highlights'].strip()
                    if mh and not si.detail_info:
                        si.detail_info = f"<p><b>대표 메뉴:</b> {mh}</p>"
            except Exception:
                ai_profile = raw  # JSON 아니면 텍스트 그대로
            if last_share:
                si.last_share_at = last_share
        except Exception as e:
            ai_profile = f"AI 생성 실패: {str(e)[:100]}"

    if ai_profile:
        si.ai_profile = ai_profile
        si.ai_profile_at = datetime.now()
        si.ai_sources = _json.dumps(sources, ensure_ascii=False)
        db.session.commit()

    return jsonify({
        "success": True,
        "ai_profile": ai_profile,
        "business_hours": si.business_hours,
        "reservation_url": si.reservation_url,
        "detail_info": si.detail_info,
        "last_share_at": si.last_share_at.strftime('%Y-%m-%d %H:%M') if si.last_share_at else None,
        "sources_count": {
            "suggestions": len(sources["store_suggestions"]),
            "menus": len(sources["store_menus"]),
            "reports": len(sources["share_reports"]),
        }
    })


# ---- 시설 책임자 인증 ----
@construction_bp.route('/construction/store-manager/request/<int:store_info_id>', methods=['POST'])
def store_manager_request(store_info_id):
    """주민인증 회원이 시설 책임자 신청 (승인은 리더/관리자)"""
    uid = session.get('user_id')
    if not uid:
        return jsonify({"success": False, "msg": "로그인이 필요합니다."}), 401
    user = User.query.get(uid)
    if not user:
        return jsonify({"success": False, "msg": "사용자를 찾을 수 없습니다."}), 404
    # 주민인증 확인: town/village 존재 = 주민인증 완료
    if not (user.town or user.curr_town):
        return jsonify({"success": False, "msg": "주민인증 회원만 신청할 수 있습니다."}), 403
    si = StoreInfo.query.get_or_404(store_info_id)
    if si.manager_user_id and si.manager_verified:
        return jsonify({"success": False, "msg": "이미 책임자가 인증되어 있습니다."}), 409
    if si.manager_user_id == uid:
        return jsonify({"success": False, "msg": "이미 신청한 시설입니다. 승인 대기 중입니다."}), 409
    si.manager_user_id = uid
    si.manager_requested_at = datetime.now()
    db.session.commit()
    return jsonify({"success": True, "msg": "책임자 신청이 접수되었습니다. 리더/관리자 승인 후 인증됩니다."})


@construction_bp.route('/construction/store-manager/verify/<int:store_info_id>', methods=['POST'])
def store_manager_verify(store_info_id):
    """리더/관리자가 시설 책임자 승인/취소"""
    if session.get('role') not in ('admin', 'leader'):
        return jsonify({"success": False, "msg": "권한 없음"}), 403
    data = request.get_json(silent={}) or {}
    approve = data.get('approve', True)
    si = StoreInfo.query.get_or_404(store_info_id)
    if approve:
        if not si.manager_user_id:
            return jsonify({"success": False, "msg": "신청자가 없습니다."}), 400
        si.manager_verified = True
        si.manager_verified_at = datetime.now()
        si.manager_requested_at = None
        # 신청자에게 통보
        try:
            mu = User.query.get(si.manager_user_id)
            if mu:
                db.session.add(Message(
                    sender_id=None,
                    sender_name='함께사는양평', sender_role='admin',
                    receiver_id=mu.id,
                    subject=f'[{si.name}] 시설 책임자 인증 완료',
                    content=f'{si.name}의 시설 책임자로 인증되었습니다. 이제 시설 정보 관리 권한이 있습니다.',
                    is_notice=True
                ))
        except Exception:
            pass
        msg = '책임자로 인증했습니다.'
    else:
        si.manager_verified = False
        si.manager_verified_at = None
        si.manager_user_id = None
        si.manager_requested_at = None
        msg = '책임자 인증을 취소했습니다.'
    db.session.commit()
    return jsonify({"success": True, "msg": msg})


@construction_bp.route('/construction/store-manager/pending')
def store_manager_pending():
    """승인 대기 중인 책임자 신청 목록 (리더/관리자용)"""
    if session.get('role') not in ('admin', 'leader'):
        return jsonify({"success": False, "msg": "권한 없음"}), 403
    rows = StoreInfo.query.filter(
        StoreInfo.manager_requested_at.isnot(None),
        StoreInfo.manager_verified == False  # noqa: E712
    ).order_by(StoreInfo.manager_requested_at.desc()).all()
    items = []
    for si in rows:
        mu = User.query.get(si.manager_user_id) if si.manager_user_id else None
        items.append({
            "store_info_id": si.id, "name": si.name,
            "category": si.category or '음식점',
            "applicant": mu.username if mu else '?',
            "applicant_id": si.manager_user_id,
            "requested_at": si.manager_requested_at.strftime('%Y-%m-%d %H:%M') if si.manager_requested_at else '',
        })
    return jsonify({"success": True, "pending": items})


@construction_bp.route('/construction/store-info-edit/<int:store_info_id>', methods=['POST'])
def store_info_edit(store_info_id):
    """시설 상세정보 편집 — 인증 책임자 또는 리더/관리자"""
    uid = session.get('user_id')
    if not uid:
        return jsonify({"success": False, "msg": "로그인이 필요합니다."}), 401
    si = StoreInfo.query.get_or_404(store_info_id)
    is_admin_leader = session.get('role') in ('admin', 'leader')
    is_verified_manager = si.manager_verified and si.manager_user_id == uid
    if not (is_admin_leader or is_verified_manager):
        return jsonify({"success": False, "msg": "편집 권한이 없습니다. 시설 책임자 인증 또는 리더/관리자만 편집할 수 있습니다."}), 403

    data = request.get_json(silent=True) or {}
    if 'business_hours' in data:
        si.business_hours = (data.get('business_hours') or '').strip() or None
    if 'reservation_url' in data:
        si.reservation_url = (data.get('reservation_url') or '').strip() or None
    if 'detail_info' in data:
        si.detail_info = (data.get('detail_info') or '').strip() or None
    if 'phone' in data:
        si.phone = (data.get('phone') or '').strip() or None
    if 'category' in data:
        cat = (data.get('category') or '').strip()
        if cat:
            si.category = cat
    db.session.commit()
    return jsonify({"success": True, "msg": "시설 정보가 저장되었습니다."})
