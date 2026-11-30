import { useState, useEffect, useCallback, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import Loading from '../components/common/Loading'
import ErrorMessage from '../components/common/ErrorMessage'
import EmptyState from '../components/common/EmptyState'
import RouteEditorModal from '../components/RouteEditorModal'
import { samePlace, canonicalPlace } from '../lib/routeChain'
import { formatKST } from '../utils/format';

interface ScheduleItem {
  id: number | string; title: string; description?: string; memo?: string; location?: string
  event_date: string; end_date?: string; color?: string; is_allday?: boolean; busy?: boolean
  is_recurring?: boolean; repeat_type?: string; repeat_interval?: number
  repeat_infinite?: boolean; repeat_weekdays?: number; repeat_week_of_month?: number
  repeat_month_of_year?: number; reminder_minutes?: number; exceptions?: string
  content?: string; departure_location?: string; return_location?: string
  estimated?: boolean; route_source?: string; kind?: string
}

const DAYS = ['일', '월', '화', '수', '목', '금', '토']
const COLOR_MAP: Record<string, string> = { red: '#dc3545', blue: '#0d6efd', green: '#198754', gray: '#adb5bd', info: '#0dcaf0' }

export default function SchedulePage() {
  const navigate = useNavigate()
  const [schedules, setSchedules] = useState<ScheduleItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [year, setYear] = useState(new Date().getFullYear())
  const [month, setMonth] = useState(new Date().getMonth() + 1)
  const [selectedDay, setSelectedDay] = useState<number | null>(new Date().getDate())
  const [showForm, setShowForm] = useState(false)
  const [editingId, setEditingId] = useState<number | string | null>(null)
  const [showDelModal, setShowDelModal] = useState<number | string | null>(null)
  const [expandedRoute, setExpandedRoute] = useState<number | string | null>(null)
  const [liveDetail, setLiveDetail] = useState<Record<string, any>>({})
  const [routeEditor, setRouteEditor] = useState<ScheduleItem | null>(null)
  const [tracking, setTracking] = useState<any>(null)
  const [saving, setSaving] = useState(false)

  const refreshRoute = async (s: ScheduleItem) => {
    if (!window.confirm('저장된 경로를 최신 버스·정류장 정보로 다시 계산할까요?')) return
    try {
      const d = await fetch(`/api/bot/route/${s.id}/refresh`, {
        method: 'POST', credentials: 'include',
      }).then(r => r.json())
      if (d?.success) {
        await load()
        setExpandedRoute(s.id)
      } else {
        alert(d?.error || '경로 갱신에 실패했습니다.')
      }
    } catch {
      alert('경로 갱신에 실패했습니다.')
    }
  }
  const [shareSchedule, setShareSchedule] = useState<ScheduleItem | null>(null)
  const [shareUsers, setShareUsers] = useState<{id:number;username:string;real_name?:string}[]>([])
  const [shareSelectedIds, setShareSelectedIds] = useState<number[]>([])
  const [shareSending, setShareSending] = useState(false)
  const [feedSending, setFeedSending] = useState(false)
  const [feedInfo, setFeedInfo] = useState<{ url: string; token: string } | null>(null)
  const formRef = useRef<HTMLDivElement>(null)

  const [formTitle, setFormTitle] = useState('')
  const [formDate, setFormDate] = useState('')
  const [formEndDate, setFormEndDate] = useState('')
  const [formStartTime, setFormStartTime] = useState('00:00')
  const [formEndTime, setFormEndTime] = useState('00:00')
  const [formLocation, setFormLocation] = useState('')
  const [formMemo, setFormMemo] = useState('')
  const [formAccommodation, setFormAccommodation] = useState('')
  const [showAccommodation, setShowAccommodation] = useState(false)
  const [formAllDay, setFormAllDay] = useState(false)
  const [formFree, setFormFree] = useState(false)
  const [formRecurring, setFormRecurring] = useState(false)
  const [formRepeatType, setFormRepeatType] = useState('')
  const [formReminder, setFormReminder] = useState(0)

  const load = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const d = await fetch('/api/bot/schedule').then(r => r.json())
      setSchedules(Array.isArray(d.schedules) ? d.schedules : [])
      const scheds: ScheduleItem[] = Array.isArray(d.schedules) ? d.schedules : []
      scheds.forEach((s: ScheduleItem) => {
        try {
          const rc = JSON.parse(s.content || '{}')
          const hasRail = Array.isArray(rc.steps) && rc.steps.some((st: any) => /지하철|전철|기차|열차/.test(st.mode || ''))
          if (hasRail) {
            fetch(`/api/bot/route/${s.id}`).then(r => r.json()).then(dd => {
              setLiveDetail(prev => ({ ...prev, [String(s.id)]: dd }))
            }).catch(() => {})
          }
        } catch {}
      })
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : '불러오기 실패')
    } finally { setLoading(false) }
  }, [])

  useEffect(() => { load() }, [load])

  const toggleLiveDetail = async (sid: number | string) => {
    const nid = expandedRoute === sid ? null : sid
    setExpandedRoute(nid)
    if (nid !== null) {
      try {
        const d = await fetch(`/api/bot/route/${typeof sid === 'string' ? parseInt(sid.split('_')[0]) : sid}`).then(r => r.json())
        setLiveDetail(prev => ({ ...prev, [String(sid)]: d }))
      } catch {}
    }
  }

  const daysInMonth = new Date(year, month, 0).getDate()
  const firstDay = new Date(year, month - 1, 1).getDay()

  const eventsForDay = (day: number) => {
    const dateStr = `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
    return schedules.filter(s => {
      const sd = (s.event_date || '').slice(0, 10)
      if ((s.event_date || '').startsWith(dateStr)) return true
      if (s.is_recurring) return false
      const ed = (s.end_date || '').slice(0, 10)
      if (ed > sd) return sd <= dateStr && dateStr <= ed
      return false
    })
  }

  const changeMonth = (delta: number) => {
    let m = month + delta
    let y = year
    if (m < 1) { m = 12; y-- }
    if (m > 12) { m = 1; y++ }
    setYear(y); setMonth(m)
  }

  const shareFeed = async () => {
    if (feedSending) return
    setFeedSending(true)
    const ctrl = new AbortController()
    const timer = setTimeout(() => ctrl.abort(), 10000)
    try {
      const res = await fetch('/api/bot/schedule/share-feed', { signal: ctrl.signal })
      const data = await res.json().catch(() => ({}))
      if (res.ok && data.url) {
        setFeedInfo({ url: data.url, token: data.token || '' })
      } else {
        alert('공유 링크를 만들지 못했습니다.')
      }
    } catch {
      alert('공유 링크를 만들지 못했습니다. 잠시 후 다시 시도해주세요.')
    } finally {
      clearTimeout(timer)
      setFeedSending(false)
    }
  }

  const openAdd = (day?: number) => {
    setEditingId(null)
    setFormTitle(''); setFormLocation(''); setFormMemo(''); setFormAccommodation(''); setShowAccommodation(false)
    setFormAllDay(false)
    setFormFree(false)
    setFormRecurring(false); setFormRepeatType(''); setFormReminder(0)
    setFormStartTime(''); setFormEndTime('')
    const d = day || selectedDay || 1
    const ds = `${year}-${String(month).padStart(2, '0')}-${String(d).padStart(2, '0')}`
    setFormDate(ds)
    setFormEndDate(ds)
    setShowForm(true)
    setTimeout(() => formRef.current?.scrollIntoView({ behavior: 'smooth' }), 100)
  }

  const openEdit = (s: ScheduleItem) => {
    setEditingId(s.id)
    setFormTitle(s.title)
    const dt = s.event_date || ''
    const edStr = s.end_date ? s.end_date.slice(0, 10) : dt.slice(0, 10)
    setFormDate(dt.slice(0, 10))
    setFormStartTime(dt.length > 10 ? dt.slice(11, 16) : '')
    if (s.end_date) {
      setFormEndDate(edStr)
      setFormEndTime(s.end_date.length > 10 ? s.end_date.slice(11, 16) : '')
    } else {
      setFormEndDate(edStr); setFormEndTime('')
    }
    setFormLocation(s.location || '')
    const am = (s.memo || '').match(/\[숙소:([^\]]+)\]/)
    setFormAccommodation(am ? am[1] : '')
    setFormMemo((s.memo || '').replace(/\[숙소:[^\]]+\]/g, '').replace(/^\s*<br>\s*/i, '').trim())
    setShowAccommodation(!!am || (!!edStr && edStr !== dt.slice(0, 10)))
    setFormAllDay(s.is_allday || false)
    setFormFree(s.busy === false)
    setFormRecurring(s.is_recurring || false)
    setFormRepeatType(s.repeat_type || '')
    setFormReminder(s.reminder_minutes || 0)
    setShowForm(true)
    setTimeout(() => formRef.current?.scrollIntoView({ behavior: 'smooth' }), 100)
  }

  const startTrack = async (s: any) => {
    let r: any = null
    try { r = JSON.parse(s.content || 'null') } catch { r = null }
    if (!r || !r.from_lat) { alert('경로 좌표가 없습니다.'); return }
    if (!navigator.geolocation) { alert('이 브라우저는 위치를 지원하지 않습니다.'); return }
    try {
      const d = await fetch(`/api/bot/route/${s.id}/track/start`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'include',
        body: JSON.stringify({ from_name: s.departure_location, to_name: s.location,
          from_lat: r.from_lat, from_lng: r.from_lng, to_lat: r.to_lat, to_lng: r.to_lng }),
      }).then(x => x.json())
      if (!d.id) { alert(d.error || '기록 시작 실패'); return }
      const buf: any[] = []
      const last = { t: 0 }
      const watchId = navigator.geolocation.watchPosition(pos => {
        const now = Date.now()
        if (now - last.t < 10000) return
        last.t = now
        buf.push({ lat: pos.coords.latitude, lng: pos.coords.longitude, ts: now })
      }, () => {}, { enableHighAccuracy: true, maximumAge: 5000, timeout: 15000 })
      const timer = setInterval(() => {
        if (!buf.length) return
        const points = buf.splice(0, buf.length)
        fetch(`/api/bot/route/track/${d.id}/append`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'include',
          body: JSON.stringify({ points }),
        }).catch(() => {})
      }, 30000)
      setTracking({ rid: d.id, sid: s.id, watchId, timer, startedAt: Date.now() })
    } catch { alert('기록 시작 실패') }
  }

  const stopTrack = async () => {
    if (!tracking) return
    navigator.geolocation.clearWatch(tracking.watchId)
    clearInterval(tracking.timer)
    try {
      const d = await fetch(`/api/bot/route/track/${tracking.rid}/stop`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'include',
        body: '{}',
      }).then(x => x.json())
      if (d.status === 'ok') alert(`기록 완료: ${d.duration_min}분 / ${d.distance_km}km`)
    } catch { alert('기록 종료 실패') }
    setTracking(null)
  }

  const showActuals = async (s: any) => {
    try {
      const d = await fetch(`/api/bot/route/${s.id}/actuals`, { credentials: 'include' }).then(x => x.json())
      if (d.stats) alert(`내 실측 기록\n평균 ${d.stats.avg}분 · 중앙값 ${d.stats.median}분\n${d.stats.count}회 (최근 6개월)`)
      else alert('아직 이 경로의 실측 기록이 없습니다.')
    } catch { alert('조회 실패') }
  }

  // 경로 일정과 같은 날짜의 모일정(도착 목표) 시각을 찾는다.
  const routeTargetTime = (r: ScheduleItem): string => {
    const day = (r.event_date || '').slice(0, 10)
    if (!day) return ''
    const baseTitle = (r.title || '').replace(/\s*이동$/, '').trim()
    const base = schedules.find(x => {
      if (String(x.id) === String(r.id)) return false
      if (!x.event_date || x.event_date.slice(0, 10) !== day) return false
      if (/이동|귀가/.test(x.title || '')) return false
      return (!!r.location && x.location === r.location) || (!!baseTitle && x.title === baseTitle)
    })
    return base?.event_date?.slice(11, 16) || ''
  }

  const handleSave = async () => {
    if (!formTitle.trim()) return alert('제목을 입력하세요')
    setSaving(true)
    try {
      let memo = formMemo.trim()
      const accommodation = formAccommodation.trim()
      if (accommodation) memo = (memo ? memo + '<br>' : '') + '[숙소:' + accommodation + ']'
      const body: Record<string, unknown> = {
        title: formTitle.trim(),
        location: formLocation,
        memo,
        is_allday: formAllDay,
        busy: !formFree,
        is_recurring: formRecurring,
        repeat_type: formRepeatType,
        reminder_minutes: formReminder,
      }
      const eventDate = formDate + (formStartTime && !formAllDay ? `T${formStartTime}:00` : 'T00:00:00')
      body.event_date = eventDate
      if (formEndDate && (formEndDate !== formDate || (formEndTime && !formAllDay))) {
        body.end_date = formEndDate + (formEndTime && !formAllDay ? `T${formEndTime}:00` : 'T23:59:00')
      }
      if (editingId) {
        body.id = typeof editingId === 'string' ? parseInt(editingId.split('_')[0]) : editingId
        const r = await fetch('/api/bot/schedule/update', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }).then(r => r.json())
        if (r && r.error) { alert(r.error); return }
        if (r && r.route_parsed) alert('✅ 메모를 바탕으로 이동 경로를 만들었습니다.')
      } else {
        const r = await fetch('/api/bot/schedule', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }).then(r => r.json())
        if (r && r.error) { alert(r.error); return }
      }
      setShowForm(false); setEditingId(null); load()
    } catch { alert('저장 실패') }
    finally { setSaving(false) }
  }

  const handleDelete = async (mode?: string) => {
    const id = showDelModal
    if (!id) return
    try {
      const body: Record<string, unknown> = { id: typeof id === 'string' ? parseInt(id.split('_')[0]) : id }
      const isRecurring = schedules.find(s => s.id === id)?.is_recurring
      if (isRecurring && mode) body.mode = mode
      if (!isRecurring || mode) {
        await fetch('/api/bot/schedule/delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }).then(r => r.json())
        setShowDelModal(null); load()
      }
    } catch { alert('삭제 실패') }
  }

  const deleteClick = (id: number | string) => {
    const s = schedules.find(s => s.id === id)
    if (s?.is_recurring) { setShowDelModal(id) }
    else if (confirm('삭제하시겠습니까?')) {
      fetch('/api/bot/schedule/delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }) })
        .then(r => r.json()).then(() => load())
    }
  }

  const openShare = async (s: ScheduleItem) => {
    setShareSchedule(s)
    setShareSelectedIds([])
    try {
      const data = await fetch('/api/message/users').then(r => r.json())
      setShareUsers(data)
    } catch { setShareUsers([]) }
  }

  const handleShare = async () => {
    if (!shareSchedule || shareSelectedIds.length === 0) return
    setShareSending(true)
    try {
      const dateStr = shareSchedule.event_date ? formatKST(shareSchedule.event_date, { month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : ''
      const content = `<div style="padding:10px;"><strong>📅 ${shareSchedule.title}</strong><br>🕐 ${dateStr}${shareSchedule.location ? `<br>📍 ${shareSchedule.location}` : ''}${shareSchedule.description ? `<br><br>${shareSchedule.description}` : ''}</div>`
      const fd = new FormData()
      fd.append('receiver_ids', shareSelectedIds.join(','))
      fd.append('subject', `📅 일정 공유: ${shareSchedule.title}`)
      fd.append('content', content)
      const res = await fetch('/api/message/send', { method: 'POST', body: fd }).then(r => r.json())
      if (res.status === 'success') {
        alert(`${shareSelectedIds.length}명에게 일정을 공유했습니다!`)
        setShareSchedule(null)
      } else {
        alert(res.msg || '전송 실패')
      }
    } catch { alert('오류가 발생했습니다.') }
    finally { setShareSending(false) }
  }

  if (loading) return <Loading />
  if (error) return <ErrorMessage message={error} onRetry={load} />

  return (
    <div style={{ maxWidth: 1140, margin: '0 auto' }}>
      <div className="d-flex gap-2 mb-3">
        <button className="btn btn-sm btn-outline-secondary" onClick={() => setShowForm(false)}>달력</button>
        <button className="btn btn-sm btn-success" onClick={() => openAdd()}>+ 일정등록</button>
        <button className="btn btn-sm btn-outline-primary" onClick={shareFeed} disabled={feedSending}>
          {feedSending ? '준비 중...' : '일정 공유'}
        </button>
        <button className="btn btn-sm btn-outline-secondary ms-auto" onClick={() => navigate('/user/' + (window as unknown as Record<string, unknown>).userId || '')}>내 프로필</button>
      </div>

      {!showForm ? (
        <>
          <div className="d-flex justify-content-between align-items-center mb-2">
            <button className="btn btn-sm btn-outline-secondary" onClick={() => changeMonth(-1)}>◀</button>
            <span className="fw-bold">{year}년 {month}월</span>
            <button className="btn btn-sm btn-outline-secondary" onClick={() => changeMonth(1)}>▶</button>
          </div>

          <div className="d-grid mb-2" style={{ gridTemplateColumns: 'repeat(7, 1fr)', gap: 2, position: 'relative' }}>
            {DAYS.map(d => <div key={d} className="text-center small fw-bold text-muted py-1">{d}</div>)}
            {Array.from({ length: firstDay }).map((_, i) => <div key={`e${i}`} />)}
            {Array.from({ length: daysInMonth }).map((_, i) => {
              const day = i + 1
              const today = new Date()
              const isToday = year === today.getFullYear() && month === today.getMonth() + 1 && day === today.getDate()
              const isSelected = selectedDay === day
              return (
                <div key={day}
                  onClick={() => setSelectedDay(day)}
                  style={{
                    textAlign: 'center', padding: '6px 2px', borderRadius: 8, cursor: 'pointer',
                    background: isSelected ? '#0d6efd' : isToday ? '#d4f4ec' : undefined,
                    color: isSelected ? '#fff' : undefined,
                    fontWeight: isToday ? 700 : undefined,
                  }}>
                  {day}
                  {(() => {
                    const dateStr = `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`
                    const covering = eventsForDay(day)
                    if (!covering.length) return null
                    const specs = covering.slice(0, 4).map((e, ei) => {
                      const sd = (e.event_date || '').slice(0, 10)
                      const ed = (e.end_date || sd).slice(0, 10)
                      const st = parseInt((e.event_date || '').slice(11, 13)) || 0
                      const et = parseInt((e.end_date || '').slice(11, 13)) || 0
                      const color = COLOR_MAP[e.color || 'gray'] || '#adb5bd'
                      const isAllDay = !!e.is_allday
                      const multiDay = ed > sd
                      const isStart = sd === dateStr
                      const isEnd = ed === dateStr
                      if (!multiDay && !isAllDay && !e.is_recurring) {
                        return { key: ei, z: 3, kind: 'dot' as const, color }
                      }
                      let width = 1, align: 'left' | 'right' | 'center' = 'center', z = 2
                      if (isAllDay) { width = 1; align = 'center'; z = 1 }
                      else if (e.is_recurring) { width = 0.5; align = 'center'; z = 2 }
                      else if (multiDay) {
                        if (isStart) { width = st > 0 ? (24 - st) / 24 : 1; align = 'right' }
                        else if (isEnd) { width = et > 0 ? et / 24 : 1; align = 'left' }
                        else { width = 1; align = 'center' }
                      }
                      return { key: ei, z, kind: 'bar' as const, width, align, color }
                    })
                    const sorted = [...specs].sort((a, b) => a.z - b.z)
                    return (
                      <div style={{ position: 'relative', height: 6, marginTop: 2 }}>
                        {sorted.map(s =>
                          s.kind === 'dot' ? (
                            <div key={s.key} style={{ position: 'absolute', top: 0, left: '50%', transform: 'translateX(-50%)', width: 5, height: 5, borderRadius: 999, background: s.color, zIndex: 3 }} />
                          ) : (
                            <div key={s.key} style={{
                              position: 'absolute', top: 0, height: 4, zIndex: s.z,
                              width: `${s.width * 100}%`,
                              left: s.align === 'right' ? `${(1 - s.width) * 100}%` : s.align === 'center' ? `${(1 - s.width) * 50}%` : 0,
                              background: s.color, borderRadius: 999, opacity: 0.9,
                            }} />
                          )
                        )}
                      </div>
                    )
                  })()}
                </div>
              )
            })}
          </div>

          <div className="d-flex justify-content-between align-items-center mb-2">
            <strong>{selectedDay ? `${year}년 ${month}월 ${selectedDay}일` : ''}</strong>
            <button className="btn btn-sm btn-outline-success" onClick={() => openAdd()}>+ 추가</button>
          </div>

          <div>
            {selectedDay && eventsForDay(selectedDay).length === 0 && (
              <EmptyState icon="📅" title="등록된 일정이 없습니다." />
            )}
            {selectedDay && (() => {
              const dayScheds = eventsForDay(selectedDay).sort((a, b) => (a.event_date || '').localeCompare(b.event_date || ''))
              return dayScheds.length === 0 ? (
                <EmptyState icon="📅" title="등록된 일정이 없습니다." />
              ) : dayScheds.map((s) => {
                let transitBtns: React.ReactNode = null
                let routeDetail: React.ReactNode = null
                let summaryEl: React.ReactNode = null
                let route: any = null
                try { route = JSON.parse(s.content || 'null') } catch {}
                const isTransit = (s.title && (s.title.includes('이동') || s.title.includes('집으로'))) && route && Array.isArray(route.steps) && route.steps.length > 0
                if (isTransit) {
                  try {
                    const r = route
                    const dl = encodeURIComponent(s.departure_location || '출발')
                    const al = encodeURIComponent(s.return_location || s.location || '도착')
                    const hasCoords = !!(r.from_lat && r.to_lat && r.from_lng && r.to_lng)
                    const fromLat = hasCoords ? parseFloat(r.from_lat).toFixed(7) : ''
                    const fromLng = hasCoords ? parseFloat(r.from_lng).toFixed(7) : ''
                    const toLat = hasCoords ? parseFloat(r.to_lat).toFixed(7) : ''
                    const toLng = hasCoords ? parseFloat(r.to_lng).toFixed(7) : ''
                    const ts = s.end_date || s.event_date
                    let arrTs = ''
                    if (ts) {
                      try {
                        const parts = ts.split(' ')
                        const dp = parts[0].split('-')
                        const tp = parts[1].split(':')
                        const d = new Date(Date.UTC(parseInt(dp[0]), parseInt(dp[1]) - 1, parseInt(dp[2]), parseInt(tp[0]), parseInt(tp[1])))
                        if (!isNaN(d.getTime())) arrTs = Math.floor(d.getTime() / 1000).toString()
                      } catch {}
                    }
                    const isHome = s.title.includes('집으로')
                    const dataParam = isHome
                      ? '!3m1!4b1!4m4!4m3!2m1!6e2!3e3'
                      : '!3m1!4b1!4m6!4m5!2m3!6e1!7e2!8j' + (arrTs || '') + '!3e3'
                    // 도보 단계가 있으면 해당 단계 도착 좌표를 나침반 목적지/경유점으로 자동 입력
                    const steps = r.steps || []
                    // 구간별 승차/하차 시각 (없으면 출발시각 기준으로 계산)
                    const _toMin = (t: any) => {
                      const m = String(t || '').match(/^(\d{1,2}):(\d{2})/)
                      return m ? Number(m[1]) * 60 + Number(m[2]) : null
                    }
                    const _toHM = (m: number) => `${String(Math.floor(m / 60) % 24).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
                    let _cursor = _toMin(r.departure)
                    const stepTicks = steps.map((st: any) => {
                      const dm = _toMin(st.departure) ?? _cursor
                      if (dm == null) return { dep: '', arr: '' }
                      const am = _toMin(st.arrival) ?? (dm + (Number(st.time_min) || 0))
                      _cursor = am
                      return { dep: st.departure || _toHM(dm), arr: st.arrival || _toHM(am) }
                    })
                    const rideSteps = steps
                      .map((st: any, i: number) => ({ st, i }))
                      .filter(({ st }: any) => /버스|지하철|전철|기차|열차/.test(st.mode || ''))
                    const walkSteps = steps.filter((st: any) => (st.mode || '').includes('도보'))
                    const compassWaypoints: any[] = []
                    walkSteps.forEach((st: any, wi: number) => {
                      const wlat = (st.to_lat != null && !isNaN(parseFloat(st.to_lat))) ? parseFloat(st.to_lat) : parseFloat(r.to_lat)
                      const wlng = (st.to_lng != null && !isNaN(parseFloat(st.to_lng))) ? parseFloat(st.to_lng) : parseFloat(r.to_lng)
                      compassWaypoints.push({ lat: wlat, lng: wlng, name: st.to || st.from || `도보 ${wi + 1}`, mode: st.mode, detail: st.detail })
                    })
                    const hasWalk = walkSteps.length > 0
                    if (!hasWalk && steps.length > 0) {
                      const st = steps[steps.length - 1]
                      compassWaypoints.push({
                        lat: (st.to_lat != null && !isNaN(parseFloat(st.to_lat))) ? parseFloat(st.to_lat) : parseFloat(r.to_lat),
                        lng: (st.to_lng != null && !isNaN(parseFloat(st.to_lng))) ? parseFloat(st.to_lng) : parseFloat(r.to_lng),
                        name: st.to || st.from || '목적지', mode: st.mode, detail: st.detail,
                      })
                    }
                    const wpParam = encodeURIComponent(JSON.stringify(compassWaypoints))
                    transitBtns = (
                      <div className="d-flex gap-1 mt-1 flex-wrap">
                        {hasCoords && <>
                        <a className="btn btn-sm btn-outline-danger py-0" target="_blank" rel="noopener noreferrer"
                          href={`https://www.google.co.kr/maps/dir/${fromLat},${fromLng}/${toLat},${toLng}/data=${dataParam}`}>🌐Google</a>
                        <a className="btn btn-sm btn-outline-info py-0" target="_blank" rel="noopener noreferrer"
                          href={`https://map.naver.com/p/directions/${r.from_lng},${r.from_lat},${dl}/${r.to_lng},${r.to_lat},${al}/-/transit`}>🗺️네이버</a>
                        <a className="btn btn-sm btn-outline-success py-0" target="_blank" rel="noopener noreferrer"
                          href={`https://map.kakao.com/link/by/traffic/${dl},${r.from_lat},${r.from_lng}/${al},${r.to_lat},${r.to_lng}`}>📱카카오</a>
                        <a className={`btn btn-sm py-0 ${hasWalk ? 'btn-primary' : 'btn-outline-primary'}`} target="_blank" rel="noopener noreferrer"
                          href={`/compass?popup=1&lat=${r.to_lat}&lng=${r.to_lng}&name=${encodeURIComponent(s.title || '목적지')}&waypoints=${wpParam}`}>
                          {hasWalk ? '🧭 도보 나침반' : '🧭나침반'}
                        </a>
                        </>}
                      </div>
                    )
                    // 접이식 상세 도식 카드
                    const stripRegion = (name: string) => (name || '').replace(/^(서울|수도권|부산|대구|대전|광주|인천|경기|세종|울산)\s*/i, '')
                    const isTrain = (t: string) => /기차|열차|KTX|ITX|SRT|무궁화|새마을|누리로|NURIR|RAIL|TRAIN|특급|고속철/i.test(t)
                    const LINE_COLORS: Record<string, string> = {
                      '1호선': '#0052A4', '2호선': '#00A84D', '3호선': '#EF7C1C', '4호선': '#00A5DE',
                      '5호선': '#996CAC', '6호선': '#CD7C2F', '7호선': '#747F00', '8호선': '#E6186C', '9호선': '#BB8336',
                      '경의중앙선': '#77C4A3', '수인분당선': '#FABE00', '신분당선': '#D4003B', '공항철도': '#0090D2',
                      '서해선': '#8FC31F', '경강선': '#003DA5', '경춘선': '#178C72',
                    }
                    const lineColorOf = (name: string) => {
                      const n = stripRegion(name)
                      const m = n.match(/(\d+)\s*호선/)
                      if (m) return LINE_COLORS[`${m[1]}호선`] || '#525252'
                      return LINE_COLORS[n.trim()] || '#3b6ea5'
                    }
                    const railBadge = (name: string) => {
                      const n = stripRegion(name)
                      const m = n.match(/(\d+)\s*호선/)
                      const color = lineColorOf(name)
                      if (m) {
                        return (
                          <span style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
                            width: 26, height: 26, borderRadius: '50%', background: color, color: '#fff',
                            fontSize: 14, fontWeight: 800, lineHeight: 1 }}>{m[1]}</span>
                        )
                      }
                      return (
                        <span style={{ display: 'inline-block', background: color, color: '#fff', borderRadius: 999,
                          padding: '3px 14px', fontSize: 12, fontWeight: 700 }}>{n}</span>
                      )
                    }
                    const busBadge = (no: string) => (
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 3, background: '#3b7cdd',
                        color: '#fff', borderRadius: 8, padding: '2px 9px', fontSize: 12, fontWeight: 700 }}>
                        <span style={{ fontSize: 13 }}>🚌</span>
                        {(no || '').replace(/[^0-9\-]/g, '')}
                      </span>
                    )
                    const trainBadge = (name: string) => (
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, background: '#2C3E50',
                        color: '#fff', borderRadius: 999, padding: '2px 12px', fontSize: 12, fontWeight: 700 }}>
                        <span style={{ fontSize: 14 }}>🚄</span>
                        {stripRegion(name)}
                      </span>
                    )
                    const modeBadge = (st: any) => {
                      const mode = st.mode || ''
                      const nm = st.subway_name || ''
                      if (mode.includes('자전거')) return <span style={{ fontSize: 20 }}>🚲</span>
                      if (mode.includes('택시')) return <span style={{ fontSize: 20 }}>🚕</span>
                      if (mode.includes('도보')) return <span style={{ fontSize: 20, color: '#6c757d' }}>🚶</span>
                      if (mode.includes('버스')) return busBadge(st.bus_no)
                      if (isTrain(mode) || isTrain(nm)) return trainBadge(nm || (st.detail || '').split(' ')[0] || '기차')
                      if (mode.includes('지하철') || mode.includes('전철')) return railBadge(nm || (st.detail || '').split(' ')[0] || '전철')
                      return railBadge(nm || st.mode || '')
                    }
                    const startName = s.departure_location || '출발'
                    const destName = s.return_location || s.location || '도착'
                    const nodes: any[] = []
                    let lastPlace = ''
                    steps.forEach((st: any, i: number) => {
                      const fromName = st.from || (i > 0 ? steps[i - 1].to : startName)
                      if (fromName && !samePlace(fromName, lastPlace)) {
                        nodes.push({ kind: 'place', name: fromName }); lastPlace = fromName
                      } else if (fromName && lastPlace) {
                        lastPlace = canonicalPlace(lastPlace, fromName)
                      }
                      nodes.push({ kind: 'badge', st })
                      const toName = st.to || (i === steps.length - 1 ? destName : '')
                      if (toName && !samePlace(toName, lastPlace)) {
                        nodes.push({ kind: 'place', name: toName }); lastPlace = toName
                      } else if (toName && lastPlace) {
                        lastPlace = canonicalPlace(lastPlace, toName)
                      }
                    })
                    const lastNode = nodes[nodes.length - 1]
                    const ld = liveDetail[String(s.id)] || {}
                    const stationTimes: Record<string, any[]> = {}
                    Object.values(ld.train_times || {}).forEach((t: any) => {
                      if (t && t.station && Array.isArray(t.trains)) {
                        stationTimes[t.station] = t.trains
                      }
                    })
                    const busStops: Record<string, any> = {}
                    Object.values(ld.bus_stops || {}).forEach((b: any) => {
                      if (b && b.stop) busStops[b.stop] = b
                    })
                    const stopInfoEl = (nm: string) => {
                      const b = busStops[nm]
                      if (!b) return null
                      const info = b.info || {}
                      const rt = info.realtime || []
                      if (rt.length) {
                        const reco = [...rt].sort((a: any, b: any) => ((b.recommended ? 1 : 0) - (a.recommended ? 1 : 0)))
                        return (
                          <div className="mt-1 small" style={{ fontSize: 10, color: '#495057', maxWidth: 280 }}>
                            {reco.slice(0, 4).map((r: any, i: number) => (
                              <span key={i} className="me-2" style={r.recommended ? { fontWeight: 700, color: '#c0392b' } : undefined}>
                                🚌{r.route} {r.min}분 후{r.dest ? `(${r.dest})` : ''}{r.end ? '·막차' : ''}{r.recommended ? '·추천' : ''}
                              </span>
                            ))}
                          </div>
                        )
                      }
                      const lanes = info.lanes || []
                      if (!lanes.length) return null
                      const shown = lanes.slice(0, 4)
                      return (
                        <div className="mt-1 small" style={{ fontSize: 10, color: '#495057', maxWidth: 280 }}>
                          {shown.map((l: any, i: number) => (
                            <div key={i}>🚌 {l.busNo} {l.first}~{l.last}{l.interval && ` · ${l.interval}간격`}</div>
                          ))}
                        </div>
                      )
                    }
                    const rows = nodes.map((nd: any, idx: number) => {
                      if (nd.kind === 'badge') {
                          const isRail = (nd.st.mode || '').match(/지하철|전철|기차|열차/)
                        return (
                          <div key={idx} className="d-flex flex-column align-items-center py-1">
                            {modeBadge(nd.st)}
                            {nd.st.departure && (
                              <small style={{ fontSize: 10, color: '#495057', marginTop: 2, fontWeight: 600 }}>
                                {nd.st.departure}{nd.st.arrival ? `~${nd.st.arrival}` : ''}
                                {nd.st.bus_no ? ` · ${nd.st.bus_no}` : ''}
                              </small>
                            )}
                            {nd.st.departure && nd.st.from && (nd.st.mode || '').match(/버스|지하철|전철/) && (
                              <small style={{ fontSize: 10, color: '#1f4e8c', maxWidth: 200, textAlign: 'center' }}>
                                {nd.st.from}에서 탑승
                              </small>
                            )}
                            {isRail && nd.st.car_advice && (
                              <small style={{ fontSize: 10, color: '#7d5b0f', marginTop: 2, maxWidth: 260, textAlign: 'center' }}>
                                🚃 {nd.st.car_advice}
                              </small>
                            )}
                          </div>
                        )
                      }
                      const isDest = lastNode && lastNode.kind === 'place' && idx === nodes.length - 1
                      const tms = stationTimes[nd.name] || []
                      return (
                        <div key={idx} className="d-flex flex-column align-items-center py-1">
                          <span style={{
                            background: isDest ? '#d9f2e3' : '#fff',
                            border: isDest ? '2px solid #28a745' : '1px solid #d7dde3',
                            borderRadius: isDest ? 8 : 999,
                            padding: isDest ? '4px 14px' : '2px 12px',
                            fontSize: isDest ? 13 : 12, fontWeight: isDest ? 700 : 500,
                            color: isDest ? '#155724' : '#3c4146',
                          }}>{nd.name}{isDest && ' 📍'}{tms.map((t: any, ti: number) => (
                            <span key={ti} className="ms-1" style={{ fontWeight: 700, fontSize: 11, color: t.express ? '#c0392b' : '#1f4e8c' }}>
                              {t.time}{t.express ? '급' : ''}
                            </span>
                          ))}</span>
                          {stopInfoEl(nd.name)}
                        </div>
                      )
                    })
                    const totalH = Math.floor(r.total_min / 60)
                    const totalM = r.total_min % 60
                    const summaryRow = (
                      <div style={{ display: 'flex', alignItems: 'center', gap: 3, overflowX: 'auto', whiteSpace: 'nowrap', paddingBottom: 2, fontSize: 0 }}>
                        {nodes.map((nd: any, idx: number) => {
                          if (nd.kind === 'badge') {
                            return <span key={idx} style={{ display: 'inline-flex', alignItems: 'center', gap: 2, flexShrink: 0 }}>
                              {modeBadge(nd.st)}
                              {nd.st.time_min > 0 && <small style={{ fontSize: 10, color: '#868e96' }}>{nd.st.time_min}분</small>}
                              {nd.st.departure && <small style={{ fontSize: 10, color: '#0a58ca', fontWeight: 700 }}>{nd.st.departure}</small>}
                            </span>
                          }
                          const isDest = lastNode && lastNode.kind === 'place' && idx === nodes.length - 1
                          const tms = stationTimes[nd.name] || []
                          const bstop = busStops[nd.name]
                          const brt = bstop && bstop.info && (bstop.info.realtime || []).length
                            ? [...(bstop.info.realtime || [])].sort((x: any, y: any) => ((y.recommended ? 1 : 0) - (x.recommended ? 1 : 0))).slice(0, 2)
                            : []
                          return (
                            <span key={idx} style={{
                              flexShrink: 0,
                              background: isDest ? '#d9f2e3' : '#f1f3f5',
                              border: isDest ? '1px solid #28a745' : '1px solid #dee2e6',
                              borderRadius: 999,
                              padding: '1px 7px',
                              fontSize: 11, fontWeight: isDest ? 700 : 500,
                              color: isDest ? '#155724' : '#495057',
                            }}>{nd.name}{isDest && ' 📍'}{tms.map((t: any, ti: number) => (
                              <span key={ti} className="ms-1" style={{ fontWeight: 700, color: t.express ? '#c0392b' : '#1f4e8c' }}>
                                {t.time}{t.express ? '급' : ''}
                              </span>
                            ))}
                            {brt.length > 0 && <span className="ms-1" style={{ fontWeight: 700, color: '#0a7d32' }}>🚌{brt[0].min}분 후</span>}
                            </span>
                          )
                        })}
                      </div>
                    )
                    routeDetail = (
                      <div className="mt-2 pt-2 border-top" style={{ background: '#f8f9fa', borderRadius: 10, padding: '0.5rem 0.75rem' }}>
                        <div className="d-flex justify-content-between align-items-center mb-2">
                          <small className="fw-bold">🕐 {r.departure || ''} 출발 → {r.arrival || ''} 도착</small>
                          <small className="text-muted" style={{ fontSize: 11 }}>총 {totalH > 0 ? `${totalH}시간${totalM}분` : `${totalM}분`} · {r.distance_km}km</small>
                        </div>
                        {(r.estimate || r.source === 'estimate') ? (
                          <div className="badge bg-warning text-dark mb-1" style={{ fontSize: 10 }}>⚠ 정확 경로 미제공 (추정)</div>
                        ) : (['yp_graph', 'rail_seoul', 'bus_seoul', 'bus_link', 'seoul', 'yp_bus', 'train', 'suburb_bus', 'express_bus', 'odsay'].includes(r.source) ? (
                          <div className="badge bg-info text-dark mb-1" style={{ fontSize: 10 }}>공공데이터·시간표 기반</div>
                        ) : null)}
                        {rows.length > 0 ? rows : (
                          <div className="text-muted" style={{ fontSize: 11 }}>{r.narrative || '경로 정보가 없습니다.'}</div>
                        )}
                        {rideSteps.length > 0 && (
                          <div className="mt-2 pt-2 border-top">
                            <div className="fw-bold mb-1" style={{ fontSize: 11 }}>🚌 탑승 안내</div>
                            {rideSteps.map(({ st, i }: any) => {
                              const t = stepTicks[i] || { dep: '', arr: '' }
                              const no = String(st.bus_no || '').replace(/번$/, '')
                              const line = st.bus_no ? `${no}번` : (st.subway_name || '')
                              const etaTxt = typeof st.eta_min === 'number' ? ` (${st.eta_min}분 후)` : ''
                              const alts = Array.isArray(st.board_alts) ? st.board_alts : []
                              const tight = typeof st.slack_min === 'number' && st.slack_min < 10
                              return (
                                <div key={i} className="mb-1"
                                  style={{ borderLeft: `3px solid ${tight ? '#dc3545' : '#0d6efd'}`, paddingLeft: 6 }}>
                                  <div className="d-flex justify-content-between align-items-start" style={{ fontSize: 11 }}>
                                    <span>
                                      <b>{st.mode}{line ? ` ${line}` : ''}{etaTxt}</b>{' '}
                                      <b>{st.from || '-'}</b>
                                      {t.dep ? ` ${t.dep} 탑승` : ' 탑승'}
                                      {' → '}
                                      <b>{st.to || '-'}</b>
                                      {t.arr ? ` ${t.arr} 하차` : ' 하차'}
                                      {st.ready_at && (
                                        <span className={tight ? 'text-danger ms-1' : 'text-primary ms-1'}>
                                          (정류장 도착 {st.ready_at} · 여유 {st.slack_min ?? 0}분{tight ? ' ⚠10분 권장' : ''})
                                        </span>
                                      )}
                                    </span>
                                    <span className="text-muted ms-2" style={{ whiteSpace: 'nowrap' }}>{st.time_min}분</span>
                                  </div>
                                  {alts.length > 0 && (
                                    <div className="text-muted" style={{ fontSize: 10, paddingLeft: 2 }}>
                                      이 정류장 전체: {alts.slice(0, 8).map((a: any) => `${a.route}(${a.min != null ? `${a.min}분` : '정보없음'}${a.dest ? `·${a.dest}` : ''})`).join(' · ')}
                                    </div>
                                  )}
                                </div>
                              )
                            })}
                          </div>
                        )}
                        <div className="d-flex gap-1 mt-2">
                          {(s.kind === 'route' || s.kind === 'custom_route' || /이동|귀가/.test(s.title || '')) && (
                            <>
                              <button className="btn btn-sm btn-outline-secondary flex-fill" onClick={() => setRouteEditor(s as ScheduleItem)}>✏️ 경로 수정</button>
                              <button className="btn btn-sm btn-outline-success flex-fill" onClick={() => void refreshRoute(s)}>🔄 최신 경로</button>
                            </>
                          )}
                          {(!tracking || tracking.sid !== s.id) ? (
                            <button className="btn btn-sm btn-outline-danger flex-fill" onClick={() => startTrack(s)}>📍 기록 시작</button>
                          ) : (
                            <button className="btn btn-sm btn-danger flex-fill" onClick={stopTrack}>⏹ 기록 종료</button>
                          )}
                          <button className="btn btn-sm btn-outline-primary flex-fill" onClick={() => showActuals(s)}>📊 내 기록</button>
                        </div>
                      </div>
                    )
                    summaryEl = (
                      <div className="small mt-1">
                        <div className="d-flex align-items-center gap-1 mb-1" style={{ justifyContent: 'space-between' }}>
                          <span className="fw-bold" style={{ fontSize: 11 }}>🚏 이동 경로</span>
                          <span className="text-muted" style={{ fontSize: 10 }}>총 {totalH > 0 ? `${totalH}시간${totalM}분` : `${totalM}분`}</span>
                        </div>
                        {summaryRow}
                      </div>
                    )
                  } catch {}
                }
                return (
                  <div key={s.id}>
                    <div className="card border-0 shadow-sm mb-1" style={{
                      borderRadius: 12,
                      borderLeft: `3px solid ${COLOR_MAP[s.color || 'gray'] || '#adb5bd'}`,
                    }}>
                      <div className="card-body p-3">
                        <div className="d-flex justify-content-between align-items-start">
                          <div>
                            <strong>{s.title}</strong>
                            {s.is_recurring && <span className="badge bg-light text-dark ms-1" style={{ fontSize: '0.65rem' }}>🔄</span>}
                            {s.kind === 'custom_route' && <span className="badge bg-info text-dark ms-1" style={{ fontSize: '0.65rem' }}>수정된 경로</span>}
                            {s.estimated && <span className="badge bg-warning text-dark ms-1" style={{ fontSize: '0.65rem' }}>추정 경로</span>}
                          </div>
                          <div className="d-flex gap-1">
                            {isTransit && (
                              <button className="btn btn-sm btn-outline-secondary py-0 px-1" onClick={() => toggleLiveDetail(s.id)}>
                                {expandedRoute === s.id ? '▴ 접기' : '▾ 상세'}
                              </button>
                            )}
                            <button className="btn btn-sm btn-outline-secondary py-0 px-1" onClick={() => openEdit(s)}>✏️</button>
                            <button className="btn btn-sm btn-outline-success py-0 px-1" onClick={() => openShare(s)} title="편지로 공유">✉️</button>
                            <button className="btn btn-sm btn-outline-danger py-0 px-1" onClick={() => deleteClick(s.id)}>🗑️</button>
                          </div>
                        </div>
                        <div className="small text-muted mt-1">
                          {s.event_date && (
                            <span>{formatKST(s.event_date, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })}</span>
                          )}
                          {s.location && <span> · 📍 {s.location}</span>}
                        </div>
                        {summaryEl}
                        {expandedRoute === s.id && routeDetail}
                        {(s.description || s.memo) && (
                          <div className="small text-muted mt-1" style={{ whiteSpace: 'pre-wrap' }} dangerouslySetInnerHTML={{ __html: (s.description || s.memo || '').replace(/\[숙소:[^\]]+\]/g, '').replace(/^\s*<br>\s*/i, '').replace(/\n/g, '<br>') }} />
                        )}
                        {s.memo && s.memo.includes('[숙소:') && (
                          <div className="small mt-1">🏠 숙소: {(s.memo.match(/\[숙소:([^\]]+)\]/) || [])[1]}</div>
                        )}
                        {transitBtns}
                      </div>
                    </div>

                  </div>
                )
              })
            })()}
          </div>
        </>
      ) : (
        <div ref={formRef} className="card p-3" style={{ borderRadius: 16 }}>
          <h6 className="mb-3">{editingId ? '일정 수정' : '새 일정'}</h6>
          <input className="form-control form-control-sm mb-2" placeholder="제목" value={formTitle} onChange={e => setFormTitle(e.target.value)} />
          <div className="row g-2 mb-2">
            <div className="col-5">
              <label className="small d-block">날짜</label>
              <input type="date" className="form-control form-control-sm" value={formDate} onChange={e => { setFormDate(e.target.value); if (!formEndDate) setFormEndDate(e.target.value); setShowAccommodation(!!e.target.value && !!formEndDate && e.target.value !== formEndDate) }} />
            </div>
            <div className="col-4">
              <label className="small d-block">시간</label>
              <input type="time" className="form-control form-control-sm" value={formStartTime} onChange={e => setFormStartTime(e.target.value)} disabled={formAllDay} />
            </div>
            <div className="col-3 d-flex align-items-end">
              <label className="small"><input type="checkbox" checked={formAllDay} onChange={e => setFormAllDay(e.target.checked)} /> 종일</label>
              <label className="small ms-2"><input type="checkbox" checked={formFree} onChange={e => setFormFree(e.target.checked)} /> 예약가능</label>
            </div>
          </div>
          <div className="row g-2 mb-2">
            <div className="col-5">
              <label className="small d-block">종료일</label>
              <input type="date" className="form-control form-control-sm" value={formEndDate} onChange={e => { setFormEndDate(e.target.value); setShowAccommodation(!!formDate && !!e.target.value && formDate !== e.target.value) }} />
            </div>
            <div className="col-4">
              <label className="small d-block">종료시간</label>
              <input type="time" className="form-control form-control-sm" value={formEndTime} onChange={e => setFormEndTime(e.target.value)} disabled={formAllDay} />
            </div>
          </div>
          <input className="form-control form-control-sm mb-2" placeholder="장소" list="scheduleLocations" value={formLocation} onChange={e => setFormLocation(e.target.value)} />
          <datalist id="scheduleLocations">
            {[...new Set(schedules.map(s => s.location).filter(Boolean))].map(loc => (
              <option key={loc} value={loc as string} />
            ))}
          </datalist>
          {showAccommodation && (
            <input className="form-control form-control-sm mb-2" placeholder="숙소" value={formAccommodation} onChange={e => setFormAccommodation(e.target.value)} />
          )}
          <div className="mb-2">
            <label className="small d-block">메모</label>
            <textarea className="form-control form-control-sm" rows={3} value={formMemo} onChange={e => setFormMemo(e.target.value)} />
          </div>
          <div className="row g-2 mb-2">
            <div className="col-6">
              <label className="small d-block">알림</label>
              <select className="form-control form-control-sm" value={formReminder} onChange={e => setFormReminder(Number(e.target.value))}>
                <option value={0}>알림 안 함</option>
                <option value={-1}>정각</option>
                <option value={10}>10분 전</option>
                <option value={30}>30분 전</option>
                <option value={60}>1시간 전</option>
                <option value={1440}>1일 전</option>
              </select>
            </div>
            <div className="col-6 d-flex align-items-end gap-2">
              <label className="small"><input type="checkbox" checked={formRecurring} onChange={e => setFormRecurring(e.target.checked)} /> 반복</label>
              {formRecurring && (
                <select className="form-control form-control-sm" style={{ width: 'auto' }} value={formRepeatType} onChange={e => setFormRepeatType(e.target.value)}>
                  <option value="">선택</option>
                  <option value="daily">매일</option>
                  <option value="weekly">매주</option>
                  <option value="monthly">매월</option>
                  <option value="yearly">매년</option>
                </select>
              )}
            </div>
          </div>
          <div className="d-flex gap-2">
            <button className="btn btn-sm btn-success" onClick={handleSave} disabled={saving}>{saving ? '저장 중...' : '저장'}</button>
            <button className="btn btn-sm btn-outline-secondary" onClick={() => { setShowForm(false); setEditingId(null) }}>취소</button>
          </div>
        </div>
      )}

      {showDelModal && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.4)', zIndex: 50, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <div style={{ background: '#fff', borderRadius: 12, padding: 16, width: 280, maxWidth: '90%', boxShadow: '0 8px 24px rgba(0,0,0,0.2)' }}>
            <div className="fw-bold mb-1">반복 일정 삭제</div>
            <div className="small text-muted mb-3">어떤 범위를 삭제할까요?</div>
            <button className="btn btn-sm btn-danger w-100 mb-2" onClick={() => handleDelete('all')}>전체 삭제</button>
            <button className="btn btn-sm btn-outline-danger w-100 mb-2" onClick={() => handleDelete('this_after')}>이 일정 포함 이후</button>
            <button className="btn btn-sm btn-outline-secondary w-100 mb-2" onClick={() => handleDelete('this_only')}>이 일정만</button>
            <button className="btn btn-sm btn-light w-100" onClick={() => setShowDelModal(null)}>취소</button>
          </div>
        </div>
      )}

      <RouteEditorModal
        schedule={routeEditor}
        targetArrival={routeEditor ? routeTargetTime(routeEditor) : undefined}
        onClose={() => setRouteEditor(null)}
        onSaved={() => { setExpandedRoute(null); load() }}
      />

      {/* 일정 공유 링크/토큰 모달 */}
      {feedInfo && (
        <div className="modal fade show d-block" tabIndex={-1} style={{ background: 'rgba(0,0,0,0.5)' }}>
          <div className="modal-dialog modal-dialog-centered">
            <div className="modal-content" style={{ borderRadius: 16 }}>
              <div className="modal-header border-0 pb-0">
                <h6 className="fw-bold">🔗 일정 공유</h6>
                <button className="btn-close" onClick={() => setFeedInfo(null)} />
              </div>
              <div className="modal-body">
                <label className="small fw-bold">링크 (읽기용)</label>
                <div className="input-group input-group-sm mb-3">
                  <input className="form-control" readOnly value={feedInfo.url} onFocus={e => e.currentTarget.select()} />
                  <button className="btn btn-outline-secondary" onClick={() => { navigator.clipboard?.writeText(feedInfo.url); alert('링크를 복사했습니다.') }}>복사</button>
                </div>
                <label className="small fw-bold">토큰 (쓰기 포함)</label>
                <div className="input-group input-group-sm mb-2">
                  <input className="form-control" readOnly value={feedInfo.token} onFocus={e => e.currentTarget.select()} />
                  <button className="btn btn-outline-secondary" onClick={() => { navigator.clipboard?.writeText(feedInfo.token); alert('토큰을 복사했습니다.') }}>복사</button>
                </div>
                <div className="text-muted" style={{ fontSize: 11 }}>
                  · 링크는 일정 조회/구독용입니다.<br />
                  · 토큰은 라온 등록용이며, 이 회원의 일정에만 쓰기 가능합니다.
                </div>
                <div className="text-end mt-3">
                  <button className="btn btn-sm btn-outline-secondary" onClick={() => setFeedInfo(null)}>닫기</button>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 일정 공유 모달 */}
      {shareSchedule && (
        <div className="modal fade show d-block" tabIndex={-1} style={{ background: 'rgba(0,0,0,0.5)' }}>
          <div className="modal-dialog modal-dialog-centered">
            <div className="modal-content" style={{ borderRadius: 16 }}>
              <div className="modal-header border-0 pb-0">
                <h6 className="fw-bold">✉️ 일정 편지로 공유</h6>
                <button className="btn-close" onClick={() => setShareSchedule(null)} />
              </div>
              <div className="modal-body">
                <div className="bg-light rounded p-2 mb-3 small">
                  <strong>📅 {shareSchedule.title}</strong><br />
                  🕐 {shareSchedule.event_date ? formatKST(shareSchedule.event_date, { month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : ''}
                  {shareSchedule.location && <><br />📍 {shareSchedule.location}</>}
                </div>
                <div className="mb-2">
                  <label className="form-label small fw-bold">보낼 사람 선택</label>
                  <div className="border rounded p-2" style={{ maxHeight: 200, overflowY: 'auto' }}>
                    {shareUsers.length === 0 && <div className="text-muted small">친구가 없습니다.</div>}
                    {shareUsers.map(u => (
                      <div key={u.id} className="form-check">
                        <input className="form-check-input" type="checkbox" id={`share-${u.id}`}
                          checked={shareSelectedIds.includes(u.id)}
                          onChange={() => setShareSelectedIds(prev => prev.includes(u.id) ? prev.filter(x => x !== u.id) : [...prev, u.id])} />
                        <label className="form-check-label small" htmlFor={`share-${u.id}`}>
                          {u.username}
                        </label>
                      </div>
                    ))}
                  </div>
                </div>
                <div className="small text-muted">편지 발송 시 벗 1명당 10蹄가 차감됩니다.</div>
              </div>
              <div className="modal-footer border-0 pt-0">
                <button className="btn btn-sm btn-outline-secondary" onClick={() => setShareSchedule(null)}>취소</button>
                <button className="btn btn-sm btn-success" onClick={handleShare} disabled={shareSending || shareSelectedIds.length === 0}>
                  {shareSending ? '전송 중...' : `보내기 (${shareSelectedIds.length > 0 ? shareSelectedIds.length * 10 : 10}蹄)`}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
