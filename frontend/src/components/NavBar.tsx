import { useEffect, useRef, useState } from 'react'
import { useAuth } from '../contexts/AuthContext'
import { Link } from 'react-router-dom';
import { openTongbotChat } from '../lib/popup'
import { canEditYard } from '../lib/yardPermission'

let _notifBeepCtx: AudioContext | null = null
function notifBeep(freq: number, pattern: number[]) {
  if (localStorage.getItem('yp_sound_enabled') === 'false') return
  try {
    const Ctx = (window as any).AudioContext || (window as any).webkitAudioContext
    if (!Ctx) return
    if (!_notifBeepCtx) _notifBeepCtx = new Ctx()
    _notifBeepCtx!.resume()
    const ac = _notifBeepCtx
    pattern.forEach((dur, i) => {
      const o = ac!.createOscillator()
      const g = ac!.createGain()
      o.connect(g); g.connect(ac!.destination)
      o.type = 'sine'; o.frequency.value = freq
      const t = ac!.currentTime + pattern.slice(0, i).reduce((a, b) => a + b, 0)
      g.gain.setValueAtTime(0.0001, t)
      g.gain.exponentialRampToValueAtTime(0.3, t + 0.01)
      g.gain.exponentialRampToValueAtTime(0.0001, t + dur - 0.01)
      o.start(t); o.stop(t + dur)
    })
  } catch (e) { /* ignore */ }
}

export default function NavBar() {
  const { user, loading, introEnabled } = useAuth()
  const host = window.location.hostname
  const siteName = host === 'localhost' || host === '127.0.0.1' ? '함께사는로컬'
    : host === 'test.unocum.kr' ? '함께사는테스트' : '함께사는양평'

  const [notif, setNotif] = useState({ memos: 0, notices: 0, friend_requests: 0, ai_broadcasts: 0, unread_friend_letters: 0, unread_notices: 0 })
  const [mailUnread, setMailUnread] = useState(0)
  const [mailPriority, setMailPriority] = useState(0)
  const prevRef = useRef({ memos: 0, notices: 0, friend_requests: 0, ai_broadcasts: 0, unread_friend_letters: 0, unread_notices: 0 })
  const [toasts, setToasts] = useState<{ id: number; type: string; msg: string }[]>([])
  const toastIdRef = useRef(0)
  const [searchOpen, setSearchOpen] = useState(false)
  const searchRef = useRef<HTMLInputElement>(null)

  // 운영진: 관리자 메일함 새 메일 수
  useEffect(() => {
    if (!user || !['admin', 'leader'].includes((user as any).role || '')) {
      setMailUnread(0); setMailPriority(0); return
    }
    let alive = true
    const load = () => {
      fetch('/api/admin/inbox/status', { cache: 'no-store' })
        .then(r => (r.ok ? r.json() : null))
        .then(d => { if (alive && d) { setMailUnread(d.unseen || 0); setMailPriority(d.priority || 0) } })
        .catch(() => {})
    }
    load()
    const t = setInterval(load, 60000)
    return () => { alive = false; clearInterval(t) }
  }, [user])

  // 통벗 웨이크워드: "통벗"이라고 부르면 채팅창이 앞으로 뜸
  const [wakeOn, setWakeOn] = useState(() => {
    try { return localStorage.getItem('tongbot_wake') === 'true' } catch { return false }
  })
  const wakeRef = useRef(wakeOn)
  const wakeRecRef = useRef<any>(null)
  const wakeCooldownRef = useRef(0)
  const wakeNamesRef = useRef<string[]>(['통벗'])
  const wakeSuspendedRef = useRef(false)

  // 봇 이름 가져오기: 이름이 지정되어 있으면 그 이름(감돌 등)으로도 부르기 가능
  useEffect(() => {
    fetch('/api/me', { credentials: 'include' }).then(r => r.json()).then(d => {
      const name = d?.bot?.bot_name
      if (name && name !== '통벗' && !/^[A-Za-z]-/.test(name)) {
        wakeNamesRef.current = ['통벗', name]
      }
    }).catch(() => {})
  }, [])

  useEffect(() => {
    try { localStorage.setItem('tongbot_wake', String(wakeOn)) } catch {}
  }, [wakeOn])

  const isBotPopupOpen = () => {
    try { return localStorage.getItem('tongbot_popup_open') === '1' } catch { return false }
  }

  const startWakeListening = () => {
    // 통벗 채팅창이 열려 있으면 마이크 충돌 방지를 위해 대기 (채팅창 닫히면 자동 재개)
    if (isBotPopupOpen()) {
      wakeSuspendedRef.current = true
      return
    }
    const SR = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
    if (!SR) {
      alert('이 브라우저는 음성 인식을 지원하지 않습니다.\nChrome/Edge 브라우저를 사용해 주세요.')
      wakeRef.current = false; setWakeOn(false)
      return
    }
    try { wakeRecRef.current?.stop() } catch {}
    const rec = new SR()
    rec.lang = 'ko-KR'
    rec.continuous = true
    rec.interimResults = true
    rec.onresult = (e: any) => {
      let t = ''
      for (let i = e.resultIndex; i < e.results.length; i++) t += e.results[i][0].transcript
      const hit = wakeNamesRef.current.some(n => t.includes(n))
      if (hit && Date.now() - wakeCooldownRef.current > 5000) {
        wakeCooldownRef.current = Date.now()
        notifBeep(880, [0.12])
        openTongbotChat()
      }
    }
    rec.onerror = (e: any) => {
      if (e?.error === 'not-allowed' || e?.error === 'service-not-allowed') {
        wakeRef.current = false; setWakeOn(false)
      }
    }
    rec.onend = () => {
      if (wakeRef.current && !wakeSuspendedRef.current) {
        setTimeout(() => {
          if (wakeRef.current && !wakeSuspendedRef.current) { try { wakeRecRef.current?.start() } catch {} }
        }, 500)
      }
    }
    wakeRecRef.current = rec
    rec.start()
  }

  const toggleWake = () => {
    const next = !wakeRef.current
    wakeRef.current = next
    setWakeOn(next)
    if (next) startWakeListening()
    else {
      wakeSuspendedRef.current = false
      try { wakeRecRef.current?.stop() } catch {}
    }
  }

  // 통벗 채팅창 열림/닫힘에 따라 웨이크워드 마이크 자동 중지/재개
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key !== 'tongbot_popup_open') return
      if (e.newValue === '1') {
        // 채팅창 열림 → 네비바 마이크 중지
        wakeSuspendedRef.current = true
        try { wakeRecRef.current?.stop() } catch {}
      } else {
        // 채팅창 닫힘 → 네비바 마이크 재개
        wakeSuspendedRef.current = false
        if (wakeRef.current) {
          setTimeout(() => { if (wakeRef.current && !wakeSuspendedRef.current) startWakeListening() }, 600)
        }
      }
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])

  // 안전장치: 채팅창이 비정상 종료되어 키가 남아있는 경우 5초마다 확인 후 재개
  useEffect(() => {
    const iv = setInterval(() => {
      if (wakeRef.current && wakeSuspendedRef.current && !isBotPopupOpen()) {
        wakeSuspendedRef.current = false
        startWakeListening()
      }
    }, 5000)
    return () => clearInterval(iv)
  }, [])

  useEffect(() => {
    if (wakeRef.current) startWakeListening()
    return () => { try { wakeRecRef.current?.stop() } catch {} }
  }, [])

  useEffect(() => {
    if (!user?.id) return
    const poll = () => {
      fetch('/api/user/notification-summary', { credentials: 'include' })
        .then(r => r.json())
        .then(d => {
          const prev = prevRef.current
          if (d.notices > prev.notices) {
            const n = d.notices - prev.notices
            notifBeep(660, [0.3])
            showToast('📢', `${n}개의 새 공지사항`)
          }
          if (d.memos > prev.memos) {
            const n = d.memos - prev.memos
            notifBeep(880, [0.15, 0.1, 0.15])
            showToast('📝', `${n}개의 새 메모`)
          }
          if (d.friend_requests > prev.friend_requests) {
            const n = d.friend_requests - prev.friend_requests
            notifBeep(1047, [0.1, 0.08, 0.1, 0.08, 0.1])
            showToast('👥', `${n}개의 새 벗 신청`)
          }
          if (d.ai_broadcasts > prev.ai_broadcasts) {
            const n = d.ai_broadcasts - prev.ai_broadcasts
            notifBeep(523, [0.2, 0.15, 0.2, 0.15, 0.2])
            showToast('🤖', `${n}개의 새 AI 이야기`)
          }
          if (d.unread_friend_letters > prev.unread_friend_letters) {
            const n = d.unread_friend_letters - prev.unread_friend_letters
            notifBeep(784, [0.12, 0.06, 0.12, 0.06, 0.12])
            showToast('✉️', `${n}통의 새 벗 편지`)
          }
          if (d.unread_notices > prev.unread_notices) {
            const n = d.unread_notices - prev.unread_notices
            notifBeep(660, [0.3])
            showToast('📢', `${n}개의 새 공지`)
          }
          prevRef.current = d
          setNotif(d)
        })
        .catch(() => {})
    }
    poll()
    const iv = setInterval(poll, 15000)
    return () => clearInterval(iv)
  }, [user?.id])

  function showToast(icon: string, msg: string) {
    const id = ++toastIdRef.current
    setToasts(prev => [...prev, { id, type: icon, msg }])
    setTimeout(() => setToasts(prev => prev.filter(t => t.id !== id)), 4000)
  }

  function doSearch(e: React.FormEvent) {
    e.preventDefault()
    const inp = searchRef.current
    if (inp?.value) window.location.href = '/search?q=' + encodeURIComponent(inp.value)
  }

  const [myVillage, setMyVillage] = useState<{exists:boolean;title?:string;myeon?:string;ri?:string}>({exists:false})
  const [managedPageExists, setManagedPageExists] = useState(false)
  const hasVillage = user?.managed_pages?.some(p => p.startsWith('vi_') || p === 'village') || user?.role === 'leader'
  const villageParts = (() => {
    for (const p of (user?.managed_pages || [])) {
      if (p.startsWith('vi_')) {
        const parts = p.slice(3).split('_')
        return { myeon: parts[0] || '', ri: parts[1] || '', tooltip: parts[1] + ' 마을' }
      }
    }
    return { myeon: '', ri: '', tooltip: '마을' }
  })()
  useEffect(() => {
    if (!user?.id) return
    fetch('/api/village/my-page', { credentials: 'include' }).then(r => r.json()).then(d => setMyVillage(d)).catch(() => {})
    if (villageParts.myeon && villageParts.ri) {
      fetch(`/api/village/page?myeon=${villageParts.myeon}&ri=${villageParts.ri}`, { credentials: 'include' })
        .then(r => r.json()).then(d => setManagedPageExists(!!d.id)).catch(() => {})
    }
  }, [user?.id])

  const totalMemos = notif.memos
  const totalFriendReqs = notif.friend_requests

  return (
    <nav className="navbar navbar-expand-lg sticky-top mb-1">
      <div className="container">
        {/* Left: logo + quick menu */}
        <div className="d-flex align-items-center flex-shrink-0">
          <Link className="navbar-brand d-flex align-items-center me-1" to={!loading && user?.id && introEnabled ? `/user/${user.id}` : '/intro'}>          
            <img src="/static/images/logo.png" alt="Yangpyeong community logo - navigate to home" height="36" title={siteName} />
            <span className="fw-bold text-success d-none d-lg-inline ms-2" style={{ fontSize: '1.2rem' }}>{siteName}</span>
          </Link>
          <div className="d-inline-flex align-items-center position-relative" id="navQuick">
            <button className="btn btn-sm btn-outline-warning px-2 py-0" style={{ fontSize: '0.9rem' }}
              onClick={() => document.getElementById('quickMenu')?.classList.toggle('d-none')}>⭐</button>
            <a href="/share-report" className="btn btn-sm btn-outline-success px-2 py-0 ms-1" style={{ fontSize: '0.9rem' }}>📸</a>
            <button className={`btn btn-sm px-2 py-0 ms-1 ${wakeOn ? 'btn-success' : 'btn-outline-secondary'}`} style={{ fontSize: '0.9rem' }}
              title={wakeOn ? '"통벗"이라고 부르면 채팅창이 열립니다 (끄려면 클릭)' : '켜면 "통벗"이라고 말할 때 채팅창이 열립니다'}
              onClick={toggleWake}>🎙️</button>
            {user?.id && hasVillage && (
              <div className="d-inline-flex align-items-center ms-1 position-relative">
                <a href="/village" className="text-decoration-none" title="마을" style={{ fontSize: '1.2rem' }}
                  onClick={e => { e.preventDefault(); document.getElementById('villageMenu')?.classList.toggle('d-none') }}>🏘️</a>
                <div className="position-absolute bg-white border rounded shadow-sm p-2 d-none" id="villageMenu"
                  style={{ zIndex: 1050, minWidth: 140, top: '100%', left: 0 }}>
                  <a className="d-block small py-1 px-2 text-dark text-decoration-none rounded" href="/village">📝 봉사</a>
                  {managedPageExists && villageParts.ri && (
                    <a className="d-block small py-1 px-2 text-dark text-decoration-none rounded"
                      href={`/village/view/${villageParts.myeon}/${villageParts.ri}`}>📖 마을 홍보</a>
                  )}
                </div>
              </div>
            )}
            <div className="position-absolute bg-white border rounded shadow-sm p-2 d-none" id="quickMenu"
              style={{ zIndex: 1050, minWidth: 140, top: '100%', left: 0 }} onClick={e => e.stopPropagation()}>
              <a className="d-block small py-1 px-2 text-dark text-decoration-none rounded" href="/main">💭 꿈꾸기</a>
              <a className="d-block small py-1 px-2 text-dark text-decoration-none rounded" href="/construction">📍 위치기반안내</a>
              <a className="d-block small py-1 px-2 text-dark text-decoration-none rounded" href="#"
                onClick={e => { e.preventDefault(); openTongbotChat() }}>🤖 통벗채팅</a>
            </div>
          </div>
        </div>

        {/* Center: search */}
        <div className="d-flex align-items-center mx-1">
          <form className="d-flex align-items-center" onSubmit={doSearch} role="search">
            {searchOpen ? (
              <>
                <input ref={searchRef} className="form-control form-control-sm" type="search" name="q" placeholder="검색"
                  autoFocus style={{ width: 130, borderRadius: 20 }}
                  onBlur={e => { if (!e.currentTarget.value) setSearchOpen(false) }} />
                <button type="submit" className="btn btn-sm btn-outline-secondary ms-1 py-0 px-1">🔍</button>
              </>
            ) : (
              <button type="button" className="btn btn-sm btn-outline-secondary py-0 px-1" style={{ fontSize: '1rem' }}
                onClick={() => { setSearchOpen(true); setTimeout(() => searchRef.current?.focus(), 50) }}>🔍</button>
            )}
          </form>
        </div>

        {/* Navigation menus */}
        <div className="collapse navbar-collapse" id="navbarNav" style={{ background: 'white', zIndex: 1020 }}>
          <ul className="navbar-nav mx-auto align-items-center">
            <li className="nav-item dropdown mx-1">
              <a className="nav-link dropdown-toggle px-2" href="#" data-bs-toggle="dropdown">소개</a>
              <ul className="dropdown-menu border-0 shadow">
                <li style={{ fontSize: '0.7rem', fontWeight: 700, color: '#27ae60', textTransform: 'uppercase', letterSpacing: 1, padding: '6px 16px 2px' }}>소개</li>
                <li><a className="dropdown-item" href="/proposal">사업소개</a></li>
                <li><a className="dropdown-item" href="/presentation">운영계획</a></li>
                <li><hr className="dropdown-divider" /></li>
                <li><a className="dropdown-item" href="/terms">회원약관</a></li>
                <li><a className="dropdown-item" href="/charter">정관</a></li>
              </ul>
            </li>
            <li className="nav-item dropdown">
              <a className="nav-link dropdown-toggle px-2" href="#" data-bs-toggle="dropdown">소식</a>
              <ul className="dropdown-menu">
                <li style={{ fontSize: '0.7rem', fontWeight: 700, color: '#27ae60', textTransform: 'uppercase', letterSpacing: 1, padding: '6px 16px 2px' }}>소식</li>
                <li><a className="dropdown-item" href="/kr-yp-news">대한민국과양평</a></li>
                <li><a className="dropdown-item" href="/world-news">세계와양평</a></li>
                <li><a className="dropdown-item" href="/yard">🌾 마당</a></li>
                <li><a className="dropdown-item" href="/share">공유마당</a></li>
                <li><a className="dropdown-item" href="/construction">📍 위치기반안내</a></li>
              </ul>
            </li>
            <li className="nav-item dropdown mx-1">
              <a className="nav-link dropdown-toggle px-2" href="#" data-bs-toggle="dropdown">하는일</a>
              <ul className="dropdown-menu border-0 shadow">
                <li style={{ fontSize: '0.7rem', fontWeight: 700, color: '#27ae60', textTransform: 'uppercase', letterSpacing: 1, padding: '6px 16px 2px' }}>하는일</li>
                <li><a className="dropdown-item" href="/service/ramp">휠체어경사로보급사업</a></li>
                <li><a className="dropdown-item" href="/service/legal">노무사 이훈의 법률상담</a></li>
                <li><a className="dropdown-item" href="/service/psycho">숨상담심리연구소</a></li>
              </ul>
            </li>
            <li className="nav-item dropdown mx-1">
              <a className="nav-link dropdown-toggle px-2" href="#" data-bs-toggle="dropdown">제안</a>
              <ul className="dropdown-menu border-0 shadow">
                <li style={{ fontSize: '0.7rem', fontWeight: 700, color: '#27ae60', textTransform: 'uppercase', letterSpacing: 1, padding: '6px 16px 2px' }}>제안</li>
                <li><a className="dropdown-item" href="/main">꿈꾸기</a></li>
                <li><a className="dropdown-item" href="/all-proposals">누구의꿈</a></li>
              </ul>
            </li>
            {(user?.role === 'leader' || user?.role === 'admin') && (() => {
              const mp = user?.managed_pages || []
              // 관리 메뉴 키 ↔ managed_pages 키 매핑
              const pageToMenu: Record<string, string[]> = {
                admin_proposals: ['admin_proposals', 'all_proposals', 'proposals'],
                admin_news: ['admin_news', 'kr_news', 'world_news'],
                admin_share: ['admin_share', 'share'],
                admin_users: ['admin_users'],
                admin_stores: ['admin_stores', 'stores'],
                admin_alerts: ['admin_alerts'],
                admin_construction: ['admin_construction', 'construction'],
                yard: ['yard'],
                admin_ai_train: ['admin_ai_train'],
              }
              const hasPage = (menuKey: string) => {
                if (user?.role === 'leader') return true
                const aliases = pageToMenu[menuKey] || [menuKey]
                return aliases.some(k => mp.includes(k))
              }
              return (
              <li className="nav-item dropdown mx-1">
                <a className="nav-link dropdown-toggle px-2" href="#" data-bs-toggle="dropdown">관리
                  {mailUnread > 0 && <span className="badge bg-danger ms-1" title={'새 관리자 메일' + (mailPriority > 0 ? ` · 중요 ${mailPriority}` : '')}>{mailUnread}</span>}
                </a>
                <ul className="dropdown-menu border-0 shadow">
                  <li style={{ fontSize: '0.7rem', fontWeight: 700, color: '#27ae60', textTransform: 'uppercase', letterSpacing: 1, padding: '6px 16px 2px' }}>관리</li>
                  {hasPage('admin_proposals') && <li><a className="dropdown-item" href="/admin">누구의꿈(관리)</a></li>}
                  {hasPage('admin_users') && <li><a className="dropdown-item" href="/admin/users">회원관리</a></li>}
                  {hasPage('admin_news') && <li><a className="dropdown-item" href="/admin/news">소식(관리)</a></li>}
                  {hasPage('admin_share') && <li><a className="dropdown-item" href="/admin/share-reports">공유(관리)</a></li>}
                  {hasPage('admin_stores') && <li><a className="dropdown-item" href="/admin/stores">🏪 동네가게(관리)</a></li>}
                  {hasPage('admin_alerts') && <li><a className="dropdown-item" href="/admin/alerts">🚨 알림(관리)</a></li>}
                  {hasPage('admin_construction') && <li><a className="dropdown-item" href="/admin/construction-notices">🚧 공사알림(관리)</a></li>}
                  {canEditYard(user) && <li><a className="dropdown-item" href="/admin/yard">🌾 마당(관리)</a></li>}
                  <li><div className="dropdown-divider"></div></li>
                  {(user?.role === 'admin' || user?.role === 'leader') && (
                    <li><a className="dropdown-item" href="/admin/usage">📊 사용분석</a></li>
                  )}
                  {(user?.role === 'admin' || user?.role === 'leader') && (
                    <li><a className="dropdown-item" href="/admin/mailbox" target="_blank" rel="noopener noreferrer">📬 관리자 메일함
                      {mailUnread > 0 && <span className="badge bg-danger ms-2">{mailUnread}</span>}
                    </a></li>
                  )}
                  <li><a className="dropdown-item" href="/admin/ai-chat">🤖 관리자 AI</a></li>
                  <li><a className="dropdown-item" href="/admin/ai-feedback">📋 AI 피드백</a></li>
                   {hasPage('admin_ai_train') && <li><a className="dropdown-item" href="/admin/ai-train">📚 양평AI 가르치기</a></li>}
                   {/* 페이지관리자: 책임자 전용 (호스트 제한 유지) */}
                   {user?.role === 'leader' && host !== 'unocum.kr' && (
                     <li><a className="dropdown-item" href="/admin/page-managers">🔑 페이지관리자</a></li>
                   )}
                   {/* 쪽지 발송은 관리 메뉴에서 제외 — 마을지기는 마을관리 페이지의 쪽지 탭 사용 */}
                 </ul>
               </li>
               )
            })()}
          </ul>
        </div>

        {/* Right: Notification hub + Profile */}
        <div className="d-flex align-items-center flex-shrink-0">
          {!loading && user?.id ? (
            <div className="d-flex align-items-center ms-1 gap-1">
              {/* Friend requests */}
              <a href="/friends" className="text-decoration-none position-relative" title="벗 신청">
                <span style={{ fontSize: '1.1rem' }}>👥</span>
                {totalFriendReqs > 0 && (
                  <span className="position-absolute top-0 start-100 translate-middle badge rounded-pill"
                    style={{ fontSize: '0.5rem', background: '#dc3545', minWidth: 14, padding: '1px 4px', lineHeight: '1.2' }}>
                    {totalFriendReqs}
                  </span>
                )}
              </a>
              {/* 메모 */}
              <a href="/memo" className="text-decoration-none position-relative ms-1" title="메모">
                <span style={{ fontSize: '1.1rem' }}>📝</span>
                {totalMemos > 0 && (
                  <span className="position-absolute top-0 start-100 translate-middle badge rounded-pill"
                    style={{ fontSize: '0.5rem', background: '#ffc107', color: '#000', minWidth: 14, padding: '1px 4px', lineHeight: '1.2' }}>
                    {totalMemos}
                  </span>
                )}
              </a>
              {/* 편지 */}
              <a href="/message/inbox" className="text-decoration-none position-relative ms-1" title="편지">
                <span style={{ fontSize: '1.1rem' }}>✉️</span>
                {notif.unread_friend_letters > 0 && (
                  <span className="position-absolute badge rounded-pill"
                    style={{ top: -4, right: -8, fontSize: '0.5rem', background: '#27ae60', minWidth: 14, padding: '1px 4px', lineHeight: '1.2' }}>
                    {notif.unread_friend_letters}
                  </span>
                )}
                {notif.unread_notices > 0 && (
                  <span className="position-absolute badge rounded-pill"
                    style={{ top: -4, left: 10, fontSize: '0.5rem', background: '#0d6efd', minWidth: 14, padding: '1px 4px', lineHeight: '1.2' }}>
                    {notif.unread_notices}
                  </span>
                )}
              </a>
              {/* 일반회원: 공개된 마을 홍보페이지 링크 */}
              {!hasVillage && myVillage.exists && (
                <a href={`/village/view/${myVillage.myeon}/${myVillage.ri}`} className="text-decoration-none ms-1" title={myVillage.title}>
                  <span style={{ fontSize: '1.1rem' }}>📖</span>
                </a>
              )}
              <a href={`/user/${user.id}`} className="text-decoration-none ms-1" title="회원정보">👤</a>
            </div>
          ) : (
            <a href="/login" className="text-decoration-none text-muted ms-2" title="회원정보">👤</a>
          )}
          <button className="navbar-toggler ms-2" type="button" data-bs-toggle="collapse" data-bs-target="#navbarNav"
            style={{ border: 'none', padding: 0 }}>
            <span className="navbar-toggler-icon"></span>
          </button>
        </div>

        {/* Toast notifications */}
        {toasts.length > 0 && (
          <div style={{ position: 'fixed', bottom: 16, right: 16, zIndex: 9999 }}>
            {toasts.map(t => (
              <div key={t.id} className="shadow rounded px-3 py-2 mb-2"
                style={{ background: '#333', color: '#fff', fontSize: '0.85rem', minWidth: 200, transition: 'opacity 0.3s' }}>
                {t.type} {t.msg}
              </div>
            ))}
          </div>
        )}
      </div>
    </nav>
  )
}
