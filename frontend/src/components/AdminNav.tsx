import { useNavigate, useLocation } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { visibleAdminMenus } from './AdminSidebar'

export default function AdminNav() {
  const navigate = useNavigate()
  const location = useLocation()
  const { user } = useAuth()

  return (
    <div className="d-flex flex-wrap gap-1 mb-3 pb-2 border-bottom" style={{ overflowX: 'auto', whiteSpace: 'nowrap' }}>
      {visibleAdminMenus(user).map(m => (
        <button
          key={m.path}
          onClick={() => { if (m.external) { window.open(m.path, '_blank', 'noopener'); return } navigate(m.path) }}
          className={`btn btn-sm ${location.pathname === m.path ? 'btn-success' : 'btn-outline-secondary'}`}
        >
          {m.icon} {m.label}
        </button>
      ))}
    </div>
  )
}
