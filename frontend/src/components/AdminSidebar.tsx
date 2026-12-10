import { useNavigate, useLocation } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { hasAdminPage, isLeaderUser } from '../lib/adminAccess'

type MenuItem = {
  path: string; label: string; icon: string
  pageKeys?: string[]      // 담당 페이지 키 (하나라도 있으면 노출)
  anyAdmin?: boolean       // 모든 관리자(role admin/leader)에게 공통 노출
  leaderOnly?: boolean
  external?: boolean
}

const MENUS: MenuItem[] = [
  { path: '/admin', label: '대시보드', icon: '🏠', pageKeys: ['admin_proposals', 'all_proposals'] },
  { path: '/admin/usage', label: '사용분석', icon: '📊', anyAdmin: true },
  { path: '/admin/users', label: '회원관리', icon: '👥', pageKeys: ['admin_users'] },
  { path: '/admin/news', label: '소식관리', icon: '📰', pageKeys: ['admin_news'] },
  { path: '/admin/share-reports', label: '공유관리', icon: '📍', pageKeys: ['admin_share'] },
  { path: '/admin/stores', label: '가게관리', icon: '🏪', pageKeys: ['admin_stores'] },
  { path: '/admin/alerts', label: '알림관리', icon: '🚨', pageKeys: ['admin_alerts'] },
  { path: '/admin/construction-notices', label: '공사알림관리', icon: '🚧', pageKeys: ['admin_construction'] },
  { path: '/admin/yard', label: '마당관리', icon: '🌾', pageKeys: ['yard'] },
  { path: '/admin/ai-chat', label: 'AI 채팅', icon: '🤖', pageKeys: ['admin_ai_train'] },
  { path: '/admin/ai-feedback', label: 'AI 피드백', icon: '📋', pageKeys: ['admin_ai_train'] },
  { path: '/admin/ai-train', label: 'AI 가르치기', icon: '📚', pageKeys: ['admin_ai_train'] },
  { path: '/admin/ai-broadcasts', label: 'AI 전체공지', icon: '📢', pageKeys: ['admin_ai_train'] },
  { path: '/admin/pending-letters', label: '보류편지', icon: '📨', pageKeys: ['admin_proposals', 'all_proposals'] },
  { path: '/admin/ramp-applications', label: '경사로', icon: '♿', pageKeys: ['ramp'] },
  { path: '/admin/mailbox', label: '관리자 메일함', icon: '📬', anyAdmin: true, external: true },
  { path: '/admin/postgresql', label: 'DB관리', icon: '🗄️', leaderOnly: true },
  { path: '/admin/page-managers', label: '페이지관리자', icon: '🔑', leaderOnly: true },
  { path: '/admin/message', label: '쪽지발송', icon: '✉️', leaderOnly: true },
]

export function visibleAdminMenus(user: { role?: string | null; managed_pages?: string[] | string | null } | null | undefined) {
  if (!user || (user.role !== 'admin' && user.role !== 'leader')) return []
  const leader = isLeaderUser(user)
  return MENUS.filter(m => {
    if (m.leaderOnly) return leader
    if (m.anyAdmin) return true
    if (leader) return true
    return (m.pageKeys || []).some(k => hasAdminPage(user, k))
  })
}

export default function AdminSidebar() {
  const navigate = useNavigate()
  const location = useLocation()
  const { user } = useAuth()

  return (
    <div className="card border-0 shadow-sm" style={{ borderRadius: 16 }}>
      <div className="card-body p-3">
        <h6 className="fw-bold text-success mb-3 px-2">🛡️ 관리 메뉴</h6>
        {visibleAdminMenus(user).map(m => (
          <div key={m.path}
            onClick={() => { if (m.external) { window.open(m.path, '_blank', 'noopener'); return } navigate(m.path) }}
            style={{
              padding: '8px 12px', borderRadius: 10, cursor: 'pointer', fontSize: '0.9rem',
              background: location.pathname === m.path ? '#d4f4ec' : undefined,
              color: location.pathname === m.path ? '#0d6e5e' : undefined,
              fontWeight: location.pathname === m.path ? 600 : undefined,
            }}>
            {m.icon} {m.label}
          </div>
        ))}
      </div>
    </div>
  )
}
