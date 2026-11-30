import { useEffect, useMemo, useState } from 'react'
import AdminNav from '../components/AdminNav'

interface Summary { requests: number; users: number; ips: number; last_at: string | null }
interface TopUser { user_id: number; requests: number; last_at: string; real_name?: string; username?: string; town?: string; village?: string; role?: string }
interface TopIp { ip: string; requests: number; users: number; last_at: string }
interface HourRow { hour: string; requests: number; users: number }
interface RecentRow { created_at: string; user_id?: number; ip: string; method: string; path: string; status: number; real_name?: string; username?: string }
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
}

function parseLocal(v?: string | null): Date | null {
  if (!v) return null
  const d = new Date(String(v).replace(' ', 'T'))
  return Number.isNaN(d.getTime()) ? null : d
}

function fmt(v?: string | null): string {
  if (!v) return '-'
  const d = parseLocal(v)
  if (!d) return String(v)
  const now = Date.now()
  const diff = Math.floor((now - d.getTime()) / 60000)
  if (diff >= 0 && diff < 1) return '방금'
  if (diff >= 0 && diff < 60) return `${diff}분 전`
  if (diff >= 0 && diff < 1440) return `${Math.floor(diff / 60)}시간 전`
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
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
          <div className="small text-muted">로그인 사용자 기준 사용량 · {data ? `갱신 ${data.server_time}` : '불러오는 중'}</div>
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
              { label: '총 요청', value: data.summary.requests.toLocaleString(), color: '#0d6efd' },
              { label: '접속 사용자', value: data.summary.users.toLocaleString(), color: '#198754' },
              { label: '접속 IP', value: data.summary.ips.toLocaleString(), color: '#fd7e14' },
              { label: '마지막 접속', value: fmt(data.summary.last_at), color: '#6f42c1' },
            ].map(c => (
              <div className="col-6 col-md-3" key={c.label}>
                <div className="card border-0 shadow-sm h-100">
                  <div className="card-body py-3">
                    <div className="small text-muted">{c.label}</div>
                    <div className="fw-bold" style={{ fontSize: 22, color: c.color }}>{c.value}</div>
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
                    <tr><th style={{ width: 50 }}>#</th><th>사용자</th><th>지역</th><th>권한</th><th className="text-end">요청</th><th className="text-end">마지막</th></tr>
                  </thead>
                  <tbody>
                    {data.top_users.map((u, i) => (
                      <tr key={u.user_id}>
                        <td className="text-muted">{i + 1}</td>
                        <td><span className="fw-semibold">{userName(u)}</span>{u.username && u.real_name ? <span className="text-muted small ms-1">({u.username})</span> : null}</td>
                        <td className="small text-muted">{[u.town, u.village].filter(Boolean).join(' ') || '-'}</td>
                        <td className="small">{u.role || '-'}</td>
                        <td className="text-end fw-bold">{u.requests.toLocaleString()}</td>
                        <td className="text-end small text-muted">{fmt(u.last_at)}</td>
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
                      <thead className="table-light"><tr><th>IP</th><th className="text-end">요청</th><th className="text-end">사용자</th><th className="text-end">마지막</th></tr></thead>
                      <tbody>
                        {data.top_ips.map(ip => (
                          <tr key={ip.ip}>
                            <td className="small">{ip.ip}</td>
                            <td className="text-end fw-semibold">{ip.requests.toLocaleString()}</td>
                            <td className="text-end small">{ip.users}</td>
                            <td className="text-end small text-muted">{fmt(ip.last_at)}</td>
                          </tr>
                        ))}
                        {!data.top_ips.length && <tr><td colSpan={4} className="text-center text-muted py-3">기록 없음</td></tr>}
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
              <div className="fw-bold mb-2">시간대별 접속 (최근 48시간)</div>
              <div className="d-flex align-items-end gap-1" style={{ height: 120, overflowX: 'auto' }}>
                {data.hourly.map(h => (
                  <div key={h.hour} className="text-center" style={{ minWidth: 18 }} title={`${h.hour} · ${h.requests}건 · 사용자 ${h.users}`}>
                    <div style={{ height: Math.max(3, Math.round(h.requests / maxHour * 100)), background: '#0d6efd', borderRadius: 3 }} />
                    <div className="text-muted" style={{ fontSize: 8, writingMode: 'vertical-rl', margin: '2px auto 0' }}>{h.hour.slice(6)}</div>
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
                  <thead className="table-light"><tr><th>시각</th><th>사용자</th><th>IP</th><th>경로</th><th className="text-end">상태</th></tr></thead>
                  <tbody>
                    {data.recent.map((r, i) => (
                      <tr key={i}>
                        <td className="small text-muted text-nowrap">{fmt(r.created_at)}</td>
                        <td className="small">{r.user_id ? userName(r) : <span className="text-muted">비로그인</span>}</td>
                        <td className="small text-muted">{r.ip}</td>
                        <td className="small text-truncate" style={{ maxWidth: 260 }} title={r.path}>{r.method} {r.path}</td>
                        <td className={`text-end small ${r.status >= 400 ? 'text-danger' : 'text-success'}`}>{r.status}</td>
                      </tr>
                    ))}
                    {!data.recent.length && <tr><td colSpan={5} className="text-center text-muted py-4">기록 없습니다.</td></tr>}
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
