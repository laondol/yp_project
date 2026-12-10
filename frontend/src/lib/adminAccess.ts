// 관리자 페이지 접근/메뉴 노출 기준
// - leader(책임자)는 전체
// - 그 외(admin은 담당자 통칭)는 managed_pages에 담당 페이지가 있는 것만
// 주의: 페이지관리자 권한을 하나라도 받으면 role이 admin으로 바뀌므로,
//       role만으로 판단하면 담당하지 않은 페이지까지 노출된다.
type AdminUser = {
  role?: string | null
  managed_pages?: string[] | string | null
} | null | undefined

// 메뉴 키 ↔ 실제 managed_pages 키 별칭
const ALIASES: Record<string, string[]> = {
  admin_proposals: ['admin_proposals', 'all_proposals', 'proposals'],
  admin_users: ['admin_users'],
  admin_news: ['admin_news', 'kr_news', 'world_news'],
  admin_share: ['admin_share', 'share'],
  admin_stores: ['admin_stores', 'stores'],
  admin_alerts: ['admin_alerts'],
  admin_construction: ['admin_construction', 'construction'],
  admin_ai_train: ['admin_ai_train'],
  yard: ['yard'],
  ramp: ['ramp'],
}

export function adminPages(user: AdminUser): string[] {
  if (!user) return []
  const raw = user.managed_pages
  const list = Array.isArray(raw) ? raw : String(raw || '').split(',')
  return list.map(p => String(p).trim()).filter(Boolean)
}

export function hasAdminPage(user: AdminUser, menuKey: string): boolean {
  if (!user) return false
  if (user.role === 'leader') return true
  const pages = adminPages(user)
  const aliases = ALIASES[menuKey] || [menuKey]
  return aliases.some(k => pages.includes(k))
}

export function isLeaderUser(user: AdminUser): boolean {
  return user?.role === 'leader'
}

// 특정 페이지(들)의 관리자 권한
export function canManagePage(user: AdminUser, menuKeys: string[]): boolean {
  if (!user) return false
  if (user.role === 'leader') return true
  const pages = adminPages(user)
  return menuKeys.some(k => (ALIASES[k] || [k]).some(a => pages.includes(a)))
}
