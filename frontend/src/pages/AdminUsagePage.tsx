import { useEffect, useMemo, useState } from 'react'
import AdminNav from '../components/AdminNav'

interface Summary { requests: number; users: number; ips: number; last_at: string | null }
interface TopUser { user_id: number; requests: number; last_at: string; real_name?: string; username?: string; town?: string; village?: string; role?: string }
interface TopIp { ip: string; requests: number; users: number; last_at: string; location?: string; tz?: string }
interface HourRow { hour: string; requests: number; users: number }
interface RecentRow { created_at: string; user_id?: number; ip: string; method: string; path: string; status: number; real_name?: string; username?: string; location?: string; tz?: string }
interface PageRow { path: string; requests: number }

interface UsageData {
  days: number
  summary: Summary
  top_users: TopUser[]
  top_ips: TopIp[]
  hourly: HourRow[]
  recent: RecentRow[]
  pages: PageRow[]
  server_time: string
  server_utc?: string
  server_kst?: string
}

const TZ_FIXED: Record<string, string> = {
  'Asia/Seoul': 'KST', 'Asia/Pyongyang': 'KST', 'Asia/Tokyo': 'JST',
  'Asia/Shanghai': 'CST', 'Asia/Taipei': 'CST', 'Asia/Hong_Kong': 'HKT',
  'Asia/Macau': 'CST', 'Asia/Singapore': 'SGT', 'Asia/Kuala_Lumpur': 'MYT',
  'Asia/Manila': 'PHT', 'Asia/Jakarta': 'WIB', 'Asia/Makassar': 'WITA',
  'Asia/Jayapura': 'WIT', 'Asia/Ho_Chi_Minh': 'ICT', 'Asia/Bangkok': 'ICT',
  'Asia/Yangon': 'MMT', 'Asia/Dhaka': 'BST', 'Asia/Kolkata': 'IST',
  'Asia/Kathmandu': 'NPT', 'Asia/Karachi': 'PKT', 'Asia/Dubai': 'GST',
  'Asia/Ulaanbaatar': 'ULAT', 'Asia/Almaty': 'ALMT', 'Asia/Tashkent': 'UZT',
  'Asia/Baku': 'AZT', 'Asia/Tbilisi': 'GET', 'Asia/Yerevan': 'AMT',
  'Asia/Tehran': 'IRST', 'Asia/Baghdad': 'AST', 'Asia/Riyadh': 'AST',
  'Asia/Jerusalem': 'IST', 'Asia/Beirut': 'EET',
  'Asia/Vladivostok': 'VLAT', 'Asia/Khabarovsk': 'VLAT',
  'Asia/Yakutsk': 'YAKT', 'Asia/Irkutsk': 'IRKT',
  'Asia/Krasnoyarsk': 'KRAT', 'Asia/Novosibirsk': 'NOVT',
  'Asia/Yekaterinburg': 'YEKT', 'Asia/Omsk': 'OMST',
  'Asia/Kamchatka': 'PETT', 'Asia/Magadan': 'MAGT', 'Asia/Sakhalin': 'SAKT',
  'Europe/Moscow': 'MSK', 'Europe/Istanbul': 'TRT',
  'America/Sao_Paulo': 'BRT', 'America/Bogota': 'COT', 'America/Lima': 'PET',
  'America/Caracas': 'VET', 'America/Panama': 'EST',
  'America/Argentina/Buenos_Aires': 'ART',
  'Africa/Johannesburg': 'SAST', 'Africa/Lagos': 'WAT', 'Africa/Nairobi': 'EAT',
  'Africa/Casablanca': 'WET',
  'Australia/Perth': 'AWST', 'Pacific/Fiji': 'FJT',
}
const CET_ZONES = new Set([
  'Europe/Paris', 'Europe/Berlin', 'Europe/Madrid', 'Europe/Rome',
  'Europe/Amsterdam', 'Europe/Brussels', 'Europe/Vienna', 'Europe/Zurich',
  'Europe/Stockholm', 'Europe/Oslo', 'Europe/Copenhagen', 'Europe/Warsaw',
  'Europe/Prague', 'Europe/Budapest', 'Europe/Bratislava', 'Europe/Ljubljana',
  'Europe/Zagreb', 'Europe/Belgrade', 'Europe/Sarajevo', 'Europe/Skopje',
  'Europe/Tirane',
])
const EET_ZONES = new Set([
  'Europe/Athens', 'Europe/Helsinki', 'Europe/Kyiv', 'Europe/Kiev',
  'Europe/Bucharest', 'Europe/Sofia', 'Europe/Riga', 'Europe/Tallinn',
  'Europe/Vilnius',
])
const AEST_ZONES = new Set(['Australia/Sydney', 'Australia/Melbourne', 'Australia/Brisbane'])
const ADST_ZONES = new Set(['Australia/Adelaide'])

function parseTime(v?: string | null): Date | null {
  if (!v) return null
  let s = String(v).trim()
  // 서버가 오프셋 없는 KST 벽시계 문자열을 주면 +09:00을 붙여 표준시 기준으로 해석
  if (!/[Zz]$|[+-]\d{2}:?\d{2}$/.test(s)) s = s.replace(' ', 'T') + '+09:00'
  const d = new Date(s)
  return Number.isNaN(d.getTime()) ? null : d
}

function viewerZone(): string {
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Seoul' } catch { return 'Asia/Seoul' }
}

function zoneOffsetHours(zone: string, d: Date): number {
  const s = new Intl.DateTimeFormat('en-US', { timeZone: zone, timeZoneName: 'longOffset' })
    .formatToParts(d).find(p => p.type === 'timeZoneName')?.value || ''
  const m = s.match(/GMT([+-])(\d{1,2})(?::(\d{2}))?/)
  if (!m) return 0
  const sign = m[1] === '-' ? -1 : 1
  return sign * (parseInt(m[2], 10) + parseInt(m[3] || '0', 10) / 60)
}

function zoneAbbr(zone: string, d: Date): string {
  try {
    const short = new Intl.DateTimeFormat('en-US', { timeZone: zone, timeZoneName: 'short' })
      .formatToParts(d).find(p => p.type === 'timeZoneName')?.value || ''
    // EST/EDT, GMT/BST처럼 실제 약어면 그대로 사용 (GMT+9 형태만 아래에서 매핑)
    if (short && !/^(GMT|UTC)[+-]/.test(short)) return short
  } catch { /* noop */ }
  const fixed = TZ_FIXED[zone]
  if (fixed) return fixed
  const off = zoneOffsetHours(zone, d)
  if (CET_ZONES.has(zone)) return off === 2 ? 'CEST' : 'CET'
  if (EET_ZONES.has(zone)) return off === 3 ? 'EEST' : 'EET'
  if (AEST_ZONES.has(zone)) return off === 11 ? 'AEDT' : 'AEST'
  if (ADST_ZONES.has(zone)) return off === 10.5 ? 'ACDT' : 'ACST'
  if (zone === 'Pacific/Auckland') return off === 13 ? 'NZDT' : 'NZST'
  if (zone === 'America/Santiago') return off === -3 ? 'CLST' : 'CLT'
  if (zone === 'Africa/Cairo') return off === 3 ? 'EEST' : 'EET'
  return new Intl.DateTimeFormat('en-US', { timeZone: zone, timeZoneName: 'short' })
    .formatToParts(d).find(p => p.type === 'timeZoneName')?.value || 'UTC'
}

function fmtZone(v: string | null | undefined, zone: string): string {
  const d = parseTime(v)
  if (!d) return '-'
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: zone,
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(d)
  const get = (t: string) => parts.find(x => x.type === t)?.value || ''
  return `${get('year')}-${get('month')}-${get('day')} ${get('hour')}:${get('minute')}:${get('second')} ${zoneAbbr(zone, d)}`
}

function fmt(v?: string | null): string {
  return v ? fmtZone(v, viewerZone()) : '-'
}

function hourLabel(h: string): string {
  const m = String(h).match(/^(\d{2})-(\d{2}) (\d{2}):(\d{2})$/)
  if (!m) return h
  const now = new Date()
  const d = new Date(`${now.getFullYear()}-${m[1]}-${m[2]}T${m[3]}:${m[4]}:00+09:00`)
  if (Number.isNaN(d.getTime())) return h
  const zone = viewerZone()
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: zone, month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).formatToParts(d)
  const get = (t: string) => parts.find(x => x.type === t)?.value || ''
  return `${get('month')}-${get('day')} ${get('hour')}:${get('minute')}`
}

function userName(u: TopUser | RecentRow): string {
  return (u as TopUser).real_name || (u as TopUser).username || `user#${(u as TopUser).user_id ?? '-'}`
}

export default function AdminUsagePage() {
  const [days, setDays] = useState(7)
  const [data, setData] = useState<UsageData | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [auto, setAuto] = useState(true)

  async function load() {
    setError('')
    try {
      const r = await fetch(`/api/admin/usage?days=${days}`, { credentials: 'include' })
      if (r.status === 403) throw new Error('관리자 권한이 필요합니다.')
      if (!r.ok) throw new Error(`HTTP ${r.status}`)
      setData(await r.json())
    } catch (e) {
      setError(e instanceof Error ? e.message : '조회 실패')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { setLoading(true); void load() }, [days])
  useEffect(() => {
    if (!auto) return
    const t = setInterval(() => { void load() }, 30000)
    return () => clearInterval(t)
  }, [auto, days])

  const maxHour = useMemo(() => Math.max(1, ...(data?.hourly || []).map(h => h.requests)), [data])
  const maxPage = useMemo(() => Math.max(1, ...(data?.pages || []).map(p => p.requests)), [data])

  return (
    <div className="container py-4" style={{ maxWidth: 1100 }}>
      <AdminNav />
      <div className="d-flex justify-content-between align-items-center flex-wrap gap-2 mb-3">
        <div>
          <h4 className="fw-bold mb-1">📊 사이트 접속 모니터링</h4>
          <div className="small text-muted">
            로그인 사용자 기준 사용량 · 갱신 {data ? fmt(data.server_time) : '불러오는 중'} · 시간은 접속한 사람의 현지 시간대
            {data?.server_utc && (
              <div style={{ fontSize: 11 }}>
                서버 UTC {fmtZone(data.server_utc, 'UTC')} · KST {data.server_kst ? fmtZone(data.server_kst, 'Asia/Seoul') : '-'}
              </div>
            )}
          </div>
        </div>
        <div className="d-flex gap-1 align-items-center">
          {[1, 7, 30].map(d => (
            <button key={d} className={`btn btn-sm ${days === d ? 'btn-success' : 'btn-outline-secondary'}`} onClick={() => setDays(d)}>
              {d === 1 ? '24시간' : `${d}일`}
            </button>
          ))}
          <div className="form-check form-switch ms-2 mb-0">
            <input className="form-check-input" type="checkbox" id="autoRefresh" checked={auto} onChange={e => setAuto(e.target.checked)} />
            <label className="form-check-label small" htmlFor="autoRefresh">자동</label>
          </div>
          <button className="btn btn-sm btn-outline-secondary" onClick={() => void load()}>새로고침</button>
        </div>
      </div>

      {error && <div className="alert alert-danger py-2 small">{error}</div>}
      {loading && !data && <div className="text-center py-5"><div className="spinner-border text-success" /></div>}

      {data && (
        <>
          <div className="row g-2 mb-3">
            {[
              { label: '총 요청', value: data.summary.requests.toLocaleString(), color: '#0d6efd', small: false },
              { label: '접속 사용자', value: data.summary.users.toLocaleString(), color: '#198754', small: false },
              { label: '접속 IP', value: data.summary.ips.toLocaleString(), color: '#fd7e14', small: false },
              { label: '마지막 접속', value: fmt(data.summary.last_at), color: '#6f42c1', small: true },
            ].map(c => (
              <div className="col-6 col-md-3" key={c.label}>
                <div className="card border-0 shadow-sm h-100">
                  <div className="card-body py-3">
                    <div className="small text-muted">{c.label}</div>
                    <div className="fw-bold" style={{ fontSize: c.small ? 14 : 22, color: c.color }}>{c.value}</div>
                  </div>
                </div>
              </div>
            ))}
          </div>

          <div className="card border-0 shadow-sm mb-3">
            <div className="card-body">
              <div className="fw-bold mb-2">많이 사용한 사용자</div>
              <div className="table-responsive">
                <table className="table table-sm align-middle mb-0">
                  <thead className="table-light">
                    <tr><th style={{ width: 50 }}>#</th><th>사용자</th><th>지역</th><th>권한</th><th className="text-end">요청</th><th className="text-end">마지막 (현지 시간)</th></tr>
                  </thead>
                  <tbody>
                    {data.top_users.map((u, i) => (
                      <tr key={u.user_id}>
                        <td className="text-muted">{i + 1}</td>
                        <td><span className="fw-semibold">{userName(u)}</span>{u.username && u.real_name ? <span className="text-muted small ms-1">({u.username})</span> : null}</td>
                        <td className="small text-muted">{[u.town, u.village].filter(Boolean).join(' ') || '-'}</td>
                        <td className="small">{u.role || '-'}</td>
                        <td className="text-end fw-bold">{u.requests.toLocaleString()}</td>
                        <td className="text-end small text-muted text-nowrap">{fmt(u.last_at)}</td>
                      </tr>
                    ))}
                    {!data.top_users.length && <tr><td colSpan={6} className="text-center text-muted py-4">기록이 없습니다.</td></tr>}
                  </tbody>
                </table>
              </div>
            </div>
          </div>

          <div className="row g-3 mb-3">
            <div className="col-12 col-lg-6">
              <div className="card border-0 shadow-sm h-100">
                <div className="card-body">
                  <div className="fw-bold mb-2">접속 IP</div>
                  <div className="table-responsive" style={{ maxHeight: 300, overflow: 'auto' }}>
                    <table className="table table-sm mb-0">
                      <thead className="table-light"><tr><th>IP</th><th>지역</th><th className="text-end">요청</th><th className="text-end">사용자</th><th className="text-end">마지막 (접속지 시간)</th></tr></thead>
                      <tbody>
                        {data.top_ips.map(ip => (
                          <tr key={ip.ip}>
                            <td className="small">{ip.ip}</td>
                            <td className="small text-muted">{ip.location || '-'}</td>
                            <td className="text-end fw-semibold">{ip.requests.toLocaleString()}</td>
                            <td className="text-end small">{ip.users}</td>
                            <td className="text-end small text-muted text-nowrap">
                              <div>{fmtZone(ip.last_at, ip.tz || viewerZone())}</div>
                              {ip.tz && ip.tz !== viewerZone() && (
                                <div style={{ fontSize: 10 }}>내 시간 {fmt(ip.last_at)}</div>
                              )}
                            </td>
                          </tr>
                        ))}
                        {!data.top_ips.length && <tr><td colSpan={5} className="text-center text-muted py-3">기록 없음</td></tr>}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            </div>
            <div className="col-12 col-lg-6">
              <div className="card border-0 shadow-sm h-100">
                <div className="card-body">
                  <div className="fw-bold mb-2">많이 본 경로</div>
                  <div style={{ maxHeight: 300, overflow: 'auto' }}>
                    {data.pages.map(p => (
                      <div key={p.path} className="mb-1">
                        <div className="d-flex justify-content-between small">
                          <span className="text-truncate" style={{ maxWidth: '75%' }}>{p.path}</span>
                          <span className="fw-semibold">{p.requests.toLocaleString()}</span>
                        </div>
                        <div style={{ height: 6, background: '#e9ecef', borderRadius: 3 }}>
                          <div style={{ width: `${Math.max(2, Math.round(p.requests / maxPage * 100))}%`, height: 6, background: '#198754', borderRadius: 3 }} />
                        </div>
                      </div>
                    ))}
                    {!data.pages.length && <div className="text-center text-muted py-3 small">기록 없음</div>}
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div className="card border-0 shadow-sm mb-3">
            <div className="card-body">
              <div className="fw-bold mb-2">시간대별 접속 (최근 48시간, {zoneAbbr(viewerZone(), new Date())})</div>
              <div className="d-flex align-items-end gap-1" style={{ height: 120, overflowX: 'auto' }}>
                {data.hourly.map(h => (
                  <div key={h.hour} className="text-center" style={{ minWidth: 18 }} title={`${hourLabel(h.hour)} · ${h.requests}건 · 사용자 ${h.users}`}>
                    <div style={{ height: Math.max(3, Math.round(h.requests / maxHour * 100)), background: '#0d6efd', borderRadius: 3 }} />
                    <div className="text-muted" style={{ fontSize: 8, writingMode: 'vertical-rl', margin: '2px auto 0' }}>{hourLabel(h.hour).slice(6)}</div>
                  </div>
                ))}
                {!data.hourly.length && <div className="text-muted small">기록 없음</div>}
              </div>
            </div>
          </div>

          <div className="card border-0 shadow-sm">
            <div className="card-body">
              <div className="fw-bold mb-2">최근 접속</div>
              <div className="table-responsive" style={{ maxHeight: 320, overflow: 'auto' }}>
                <table className="table table-sm mb-0">
                  <thead className="table-light"><tr><th>접속지 시간</th><th>사용자</th><th>IP</th><th>지역</th><th>경로</th><th className="text-end">상태</th></tr></thead>
                  <tbody>
                    {data.recent.map((r, i) => (
                      <tr key={i}>
                        <td className="small text-muted text-nowrap">
                          <div>{fmtZone(r.created_at, r.tz || viewerZone())}</div>
                          {r.tz && r.tz !== viewerZone() && (
                            <div style={{ fontSize: 10 }}>내 시간 {fmt(r.created_at)}</div>
                          )}
                        </td>
                        <td className="small">{r.user_id ? userName(r) : <span className="text-muted">비로그인</span>}</td>
                        <td className="small text-muted">{r.ip}</td>
                        <td className="small text-muted">{r.location || '-'}</td>
                        <td className="small text-truncate" style={{ maxWidth: 260 }} title={r.path}>{r.method} {r.path}</td>
                        <td className={`text-end small ${r.status >= 400 ? 'text-danger' : 'text-success'}`}>{r.status}</td>
                      </tr>
                    ))}
                    {!data.recent.length && <tr><td colSpan={6} className="text-center text-muted py-4">기록 없습니다.</td></tr>}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  )
}
