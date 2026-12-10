// 마당 내용 수정 권한
// - 책임자(leader)
// - 마당 담당(yard 페이지관리자)
// admin은 담당자들의 통칭이므로, 담당하지 않은 페이지의 권한은 주지 않는다.
type YardUser = {
  role?: string | null
  managed_pages?: string[] | string | null
} | null | undefined

export function yardPermissions(user: YardUser): string[] {
  if (!user) return []
  const raw = user.managed_pages
  const list = Array.isArray(raw) ? raw : String(raw || '').split(',')
  return list.map(p => String(p).trim()).filter(Boolean)
}

export function canEditYard(user: YardUser): boolean {
  if (!user) return false
  if (user.role === 'leader') return true
  return yardPermissions(user).includes('yard')
}
