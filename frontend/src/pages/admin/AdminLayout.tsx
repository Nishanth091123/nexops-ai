import { Navigate, NavLink, Outlet, useLocation } from 'react-router'
import { useAuth } from '../../lib/auth'
import { cn } from '../../lib/cn'
import { ADMIN_SECTIONS } from '../../lib/admin'

/** Administration area: a tab per section, each shown only with its permission (the API checks again). */
export function AdminLayout() {
  const { can } = useAuth()
  const location = useLocation()
  const sections = ADMIN_SECTIONS.filter((s) => can(s.permission))
  if (sections.length === 0) return <Navigate to="/" replace />
  if (location.pathname.replace(/\/$/, '') === '/admin') return <Navigate to={sections[0].to} replace />

  return (
    <div className="mx-auto max-w-[1400px] space-y-5">
      <header>
        <h1 className="text-2xl font-semibold">Administration</h1>
        <p className="text-sm text-text-muted">People, access, service levels, categories, integrations and the audit trail.</p>
      </header>
      <nav aria-label="Administration" className="flex gap-1 overflow-x-auto border-b border-border">
        {sections.map((s) => (
          <NavLink
            key={s.to}
            to={s.to}
            className={({ isActive }) =>
              cn(
                '-mb-px flex items-center gap-2 border-b-2 px-3 py-2.5 text-sm font-medium whitespace-nowrap',
                isActive ? 'border-primary text-text' : 'border-transparent text-text-muted hover:text-text',
              )
            }
          >
            <s.icon aria-hidden className="size-4" /> {s.label}
          </NavLink>
        ))}
      </nav>
      <Outlet />
    </div>
  )
}
