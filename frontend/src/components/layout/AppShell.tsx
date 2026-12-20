import { Suspense, useEffect, useRef, useState, type FormEvent } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { BarChart3, BookOpen, Bot, Building2, CheckSquare, ChevronDown, FileText, House, Inbox, LayoutDashboard, LogOut, Menu, Search, ShieldCheck, Ticket, UserCircle2, Workflow, X } from 'lucide-react'
import { useAuth } from '../../lib/auth'
import { useLiveUpdates } from '../../lib/live'
import { initials } from '../../lib/format'
import { cn } from '../../lib/cn'
import { ADMIN_PERMISSIONS, ROLE_LABEL } from '../../lib/admin'
import { PORTAL_LABEL, portalFor, type Portal } from '../../lib/portal'
import { Logo } from './Logo'
import { NotificationBell } from './NotificationBell'
import { LoadingBlock } from '../ui/States'

interface NavItem { to: string; label: string; icon: typeof Ticket; permission?: string[] }

// Each portal shows only what that role needs. The API enforces the same rules.
const NAV: Record<Portal, NavItem[]> = {
  employee: [
    { to: '/portal', label: 'Home', icon: House },
    { to: '/tickets', label: 'My tickets', icon: Ticket },
    { to: '/kb', label: 'Help center', icon: BookOpen, permission: ['kb.read'] },
    { to: '/copilot', label: 'AI Copilot', icon: Bot, permission: ['copilot.use'] },
    { to: '/profile', label: 'Profile & security', icon: UserCircle2 },
  ],
  agent: [
    { to: '/agent', label: 'My queue', icon: Inbox },
    { to: '/kb', label: 'Knowledge base', icon: BookOpen, permission: ['kb.read'] },
    { to: '/automation', label: 'Automation', icon: Workflow, permission: ['automation.request'] },
    { to: '/copilot', label: 'AI Copilot', icon: Bot, permission: ['copilot.use'] },
    { to: '/profile', label: 'Profile & security', icon: UserCircle2 },
  ],
  management: [
    { to: '/manage', label: 'Dashboard', icon: LayoutDashboard },
    { to: '/tickets', label: 'All tickets', icon: Ticket },
    { to: '/manage/approvals', label: 'Approvals', icon: CheckSquare, permission: ['parts.approve', 'automation.approve'] },
    { to: '/manage/reports', label: 'Reports', icon: FileText, permission: ['analytics.view'] },
    { to: '/manage/departments', label: 'Departments & teams', icon: Building2 },
    { to: '/automation', label: 'Automation', icon: Workflow, permission: ['automation.request'] },
    { to: '/kb', label: 'Knowledge base', icon: BookOpen, permission: ['kb.read'] },
    { to: '/copilot', label: 'AI Copilot', icon: Bot, permission: ['copilot.use'] },
    { to: '/admin', label: 'Administration', icon: ShieldCheck, permission: ADMIN_PERMISSIONS },
    { to: '/profile', label: 'Profile & security', icon: UserCircle2 },
  ],
}
const PORTAL_ICON: Record<Portal, typeof Ticket> = { employee: House, agent: Inbox, management: BarChart3 }

function SystemStatus() {
  const { data, isError } = useQuery({
    queryKey: ['health'],
    queryFn: async () => {
      const resp = await fetch('/api/v1/health/ready')
      return (await resp.json()) as { status: 'ready' | 'not_ready' }
    },
    refetchInterval: 60_000,
  })
  const ok = data?.status === 'ready' && !isError
  return (
    <span className="hidden items-center gap-2 text-sm text-text-muted md:inline-flex" title="Live check of the API, database and Redis">
      <span className={cn('size-2 rounded-full', data ? (ok ? 'bg-success' : 'bg-danger') : 'bg-text-subtle')} />
      {data ? (ok ? 'System online' : 'Degraded') : 'Checking…'}
    </span>
  )
}

function UserMenu() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false)
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [])
  if (!user) return null
  const role = user.roles.map((r) => ROLE_LABEL[r] ?? r).join(', ')
  return (
    <div className="relative" ref={ref}>
      <button aria-expanded={open} onClick={() => setOpen((v) => !v)} className="flex items-center gap-3 rounded-control px-2 py-1 hover:bg-surface-2">
        <span aria-hidden className="grid size-9 place-items-center rounded-full bg-gradient-to-br from-primary to-teal text-sm font-semibold text-white">
          {initials(user.full_name)}
        </span>
        <span className="hidden text-left leading-tight sm:block">
          <span className="block text-sm font-medium">{user.full_name}</span>
          <span className="block text-xs text-text-muted">{user.job_title ?? role}</span>
        </span>
        <ChevronDown className="size-4 text-text-muted" />
      </button>
      {open && (
        <div className="absolute right-0 z-30 mt-2 w-56 rounded-card border border-border bg-surface p-1 shadow-2xl">
          <p className="truncate px-3 py-2 text-xs text-text-muted">{user.email}</p>
          <button className="flex w-full items-center gap-2 rounded-control px-3 py-2 text-sm hover:bg-surface-2" onClick={() => { setOpen(false); void navigate('/profile') }}>
            <UserCircle2 className="size-4" /> Profile & security
          </button>
          <button
            className="flex w-full items-center gap-2 rounded-control px-3 py-2 text-sm text-danger-soft hover:bg-surface-2"
            onClick={() => void logout().then(() => navigate('/login'))}
          >
            <LogOut className="size-4" /> Sign out
          </button>
        </div>
      )}
    </div>
  )
}

export function AppShell() {
  const { user, can } = useAuth()
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [mobileNav, setMobileNav] = useState(false)
  useLiveUpdates(!!user)

  const search = (e: FormEvent) => {
    e.preventDefault()
    void navigate(`/tickets?q=${encodeURIComponent(query.trim())}`)
  }
  const portal = portalFor(user?.permissions ?? [])
  const items = NAV[portal].filter((item) => !item.permission || can(...item.permission))
  const PortalIcon = PORTAL_ICON[portal]

  return (
    <div className="flex min-h-screen bg-bg bg-[radial-gradient(ellipse_at_top_right,rgba(59,130,246,0.12),transparent_55%)]">
      <aside
        className={cn(
          'fixed inset-y-0 left-0 z-30 w-64 shrink-0 border-r border-border bg-surface/95 p-4 backdrop-blur transition-transform lg:static lg:translate-x-0',
          mobileNav ? 'translate-x-0' : '-translate-x-full',
        )}
      >
        <div className="flex items-center justify-between">
          <Logo />
          <button aria-label="Close menu" className="lg:hidden" onClick={() => setMobileNav(false)}>
            <X className="size-5" />
          </button>
        </div>
        <p className="mt-6 flex items-center gap-2 rounded-card border border-border bg-surface-2/60 px-3 py-2 text-xs font-medium text-text-muted" data-testid="portal-name">
          <PortalIcon aria-hidden className="size-4 text-primary-soft" /> {PORTAL_LABEL[portal]}
        </p>
        <nav aria-label="Main" className="mt-4 space-y-1">
          {items.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === '/manage'}
              onClick={() => setMobileNav(false)}
              className={({ isActive }) =>
                cn(
                  'flex items-center gap-3 rounded-card px-3 py-2.5 text-sm font-medium transition-colors',
                  isActive ? 'bg-gradient-to-r from-primary/30 to-primary/5 text-text shadow-inner ring-1 ring-primary/30' : 'text-text-muted hover:bg-surface-2 hover:text-text',
                )
              }
            >
              <Icon className="size-5" /> {label}
            </NavLink>
          ))}
        </nav>
      </aside>
      {mobileNav && <div className="fixed inset-0 z-20 bg-black/50 lg:hidden" onClick={() => setMobileNav(false)} />}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-10 flex items-center gap-4 border-b border-border bg-bg/80 px-4 py-3 backdrop-blur sm:px-6">
          <button aria-label="Open menu" className="lg:hidden" onClick={() => setMobileNav(true)}>
            <Menu className="size-5" />
          </button>
          <form role="search" onSubmit={search} className="relative max-w-md flex-1">
            <Search aria-hidden className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-text-subtle" />
            <input
              aria-label="Search tickets"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search tickets by title, text or number (PD-…)"
              className="h-10 w-full rounded-full border border-border bg-surface/80 pr-4 pl-9 text-sm placeholder:text-text-subtle focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/30"
            />
          </form>
          <div className="ml-auto flex items-center gap-3">
            <SystemStatus />
            <NotificationBell />
            <UserMenu />
          </div>
        </header>
        <main className="flex-1 px-4 py-6 sm:px-6">
          <Suspense fallback={<LoadingBlock rows={6} />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
    </div>
  )
}
