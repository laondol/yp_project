"""IP 접속 지역 조회 (ip-api.com) + DB 캐시

- 내부 IP(127.0.0.1, 10/8, 172.16/12, 192.168/16)는 '내부'로 표시
- 공인 IP는 ip-api.com batch 조회 후 ip_geo_cache 에 7일 보관
"""
import ipaddress
from datetime import datetime, timedelta

from models import db, IpGeoCache

CACHE_DAYS = 7
_FIELDS = 'status,country,countryCode,regionName,city,org,isp,timezone,query'


def is_private(ip):
    try:
        a = ipaddress.ip_address(str(ip))
        return a.is_private or a.is_loopback or a.is_link_local or a.is_reserved
    except Exception:
        return True


def _cached(ips):
    cutoff = datetime.now() - timedelta(days=CACHE_DAYS)
    rows = IpGeoCache.query.filter(IpGeoCache.ip.in_(ips), IpGeoCache.updated_at >= cutoff).all()
    return {r.ip: r for r in rows}


def lookup_many(ips):
    """{ip: {country, region, city, org}}"""
    uniq = [i for i in dict.fromkeys([str(x or '') for x in ips]) if i]
    out = {}
    public = []
    for ip in uniq:
        if is_private(ip):
            out[ip] = {'country': '내부', 'region': '', 'city': '로컬', 'org': '', 'tz': ''}
        else:
            public.append(ip)
    if not public:
        return out

    hit = _cached(public)
    for ip, r in hit.items():
        out[ip] = {'country': r.country or '', 'region': r.region or '',
                   'city': r.city or '', 'org': r.org or '', 'tz': r.timezone or ''}

    todo = [ip for ip in public if ip not in hit]
    if not todo:
        return out

    data = []
    try:
        import requests
        r = requests.post('http://ip-api.com/batch?fields=' + _FIELDS,
                          json=todo[:100], timeout=4)
        if r.status_code == 200:
            data = r.json() or []
    except Exception:
        data = []

    now = datetime.now()
    for item in data:
        ip = item.get('query') or ''
        if not ip:
            continue
        rec = {
            'country': item.get('country') or '',
            'region': item.get('regionName') or '',
            'city': item.get('city') or '',
            'org': item.get('org') or item.get('isp') or '',
            'tz': item.get('timezone') or '',
        }
        out[ip] = rec
        row = IpGeoCache.query.filter_by(ip=ip).first()
        if not row:
            row = IpGeoCache(ip=ip)
            db.session.add(row)
        row.country, row.region, row.city, row.org, row.timezone = rec['country'], rec['region'], rec['city'], rec['org'], rec['tz']
        row.updated_at = now
    if data:
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()

    for ip in todo:
        out.setdefault(ip, {'country': '', 'region': '', 'city': '', 'org': '', 'tz': ''})
    return out


def location_text(g):
    if not g:
        return ''
    if g.get('country') == '내부':
        return '내부'
    parts = [g.get('country', ''), g.get('region', ''), g.get('city', '')]
    txt = ' / '.join([p for p in parts if p])
    return txt or g.get('org', '')
