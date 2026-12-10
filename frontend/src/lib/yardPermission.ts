// 마당 내용 수정 권한
// - 책임자(leader)
// - 마당 담당(yard 페이지관리자)
// - 순수 관리자(role=admin 이면서 다른 페이지 담당이 없는 계정)
// 주의: 페이지관리자 권한을 하나라도 받으면 role이 admin으로 바뀌므로,
//       role만으로 판단하면 마을지기·법률 등 다른 담당자까지 마당을 수정하게 된다.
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
  const pages = yardPermissions(user)
  if (user.role === 'leader') return true
  if (pages.includes('yard')) return true
  return user.role === 'admin' && pages.length === 0
}
