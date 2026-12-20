import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { AppWindow, ArrowRight, BookOpen, Bot, CircleHelp, KeyRound, Laptop, type LucideIcon, Network, Plus, Search, ShieldAlert, Wifi } from 'lucide-react'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import type { Article } from '../lib/ai'
import { relativeTime } from '../lib/format'
import { OPEN_STATUSES } from '../lib/tickets'
import type { Category, Page, TicketSummary } from '../lib/types'
import { Button } from '../components/ui/Button'
import { Badge } from '../components/ui/Badge'
import { Card } from '../components/ui/Card'
import { Input } from '../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock } from '../components/ui/States'
import { StatusBadge } from '../components/tickets/TicketBadges'

const ICONS: [RegExp, LucideIcon][] = [
  [/hardware|laptop|device|printer/i, Laptop],
  [/software|app/i, AppWindow],
  [/network|vpn|wifi|internet/i, Wifi],
  [/access|account|password|identity/i, KeyRound],
  [/security|phish|virus/i, ShieldAlert],
  [/infra|server|cloud/i, Network],
]
const iconFor = (name: string): LucideIcon => ICONS.find(([re]) => re.test(name))?.[1] ?? CircleHelp

/** Self-service home for employees: search help, raise a request by service, follow open requests. */
export function PortalPage() {
  const { user, can } = useAuth()
  const navigate = useNavigate()
  const [q, setQ] = useState('')
  const categories = useQuery({ queryKey: ['categories'], queryFn: () => api.get<Category[]>('/ticket-categories') })
  const open = useQuery({
    queryKey: ['tickets', 'portal-open'],
    queryFn: () => api.get<Page<TicketSummary>>('/tickets', { status: OPEN_STATUSES, limit: 5 }),
  })
  const articles = useQuery({
    queryKey: ['kb-articles', 'portal'],
    queryFn: () => api.get<Page<Article>>('/kb/articles', { limit: 5 }),
    enabled: can('kb.read'),
  })
  const search = (e: FormEvent) => {
    e.preventDefault()
    const text = q.trim()
    if (text.length >= 2) void navigate(`/kb?q=${encodeURIComponent(text)}`)
  }
  const services = (categories.data ?? []).filter((c) => c.is_active)

  return (
    <div className="mx-auto max-w-[1200px] space-y-6">
      <section className="rounded-panel border border-border bg-gradient-to-br from-primary/25 via-surface to-teal/15 px-6 py-8 md:px-10">
        <p className="text-sm text-text-muted">Praganya Tech Solutions · IT service portal</p>
        <h1 className="mt-1 text-2xl font-semibold md:text-3xl">Hi {user?.full_name.split(' ')[0]}, how can we help today?</h1>
        <form role="search" onSubmit={search} className="mt-5 flex max-w-2xl flex-col gap-2 sm:flex-row">
          <div className="relative flex-1">
            <Search aria-hidden className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-text-subtle" />
            <Input aria-label="Search help articles" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search help articles, e.g. VPN keeps disconnecting" className="h-11 pl-9" />
          </div>
          <Button type="submit" className="h-11" disabled={q.trim().length < 2}>
            Search
          </Button>
        </form>
        <div className="mt-4 flex flex-wrap gap-2">
          {can('copilot.use') && (
            <Button variant="secondary" size="sm" onClick={() => void navigate('/copilot')}>
              <Bot className="size-4" /> Ask AI Copilot
            </Button>
          )}
          {can('ticket.create') && (
            <Button variant="secondary" size="sm" onClick={() => void navigate('/tickets/new')}>
              <Plus className="size-4" /> Report an issue
            </Button>
          )}
        </div>
      </section>

      {can('ticket.create') && (
        <section aria-labelledby="services-title">
          <h2 id="services-title" className="mb-3 font-semibold">Request help by service</h2>
          {categories.isPending ? (
            <LoadingBlock rows={2} />
          ) : categories.isError ? (
            <ErrorState error={categories.error} onRetry={() => void categories.refetch()} />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {services.map((c) => {
                const Icon = iconFor(c.name)
                return (
                  <Link
                    key={c.id}
                    to={`/tickets/new?category_id=${c.id}`}
                    className="group flex items-start gap-3 rounded-panel border border-border bg-surface p-4 transition-colors hover:border-primary/60 hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-primary"
                  >
                    <span aria-hidden className="grid size-10 shrink-0 place-items-center rounded-control bg-primary/15 text-primary-soft">
                      <Icon className="size-5" />
                    </span>
                    <span className="min-w-0">
                      <span className="block font-medium">{c.name}</span>
                      <span className="line-clamp-2 text-sm text-text-muted">
                        {c.description || c.subcategories.filter((s) => s.is_active).map((s) => s.name).slice(0, 4).join(', ') || 'Raise a request'}
                      </span>
                    </span>
                    <ArrowRight aria-hidden className="ml-auto size-4 shrink-0 text-text-subtle transition-transform group-hover:translate-x-0.5" />
                  </Link>
                )
              })}
            </div>
          )}
        </section>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="rounded-panel">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="font-semibold">My open requests</h2>
            <Link to="/tickets" className="text-sm text-primary-soft hover:underline">
              View all
            </Link>
          </div>
          {open.isPending ? (
            <LoadingBlock rows={3} />
          ) : open.isError ? (
            <ErrorState error={open.error} onRetry={() => void open.refetch()} />
          ) : open.data.items.length === 0 ? (
            <EmptyState title="No open requests">You have nothing waiting on IT right now.</EmptyState>
          ) : (
            <ul className="divide-y divide-border">
              {open.data.items.map((t) => (
                <li key={t.id}>
                  <Link to={`/tickets/${t.id}`} className="flex items-center gap-3 py-2.5 hover:text-primary-soft">
                    <span className="font-mono text-xs text-text-muted">{t.number}</span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium">{t.title}</span>
                      <span className="block truncate text-xs text-text-muted">{t.assignee ? `With ${t.assignee.full_name}` : t.assignment_group ? `Queued for ${t.assignment_group.name}` : 'Waiting for IT'}</span>
                    </span>
                    {t.status === 'waiting_on_user' ? <Badge tone="warning">Waiting on you</Badge> : <StatusBadge status={t.status} />}
                    <span className="hidden w-24 text-right text-xs text-text-muted sm:block">{relativeTime(t.created_at)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>

        {can('kb.read') && (
          <Card className="rounded-panel">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="font-semibold">Help articles</h2>
              <Link to="/kb" className="text-sm text-primary-soft hover:underline">
                Browse all
              </Link>
            </div>
            {articles.isPending ? (
              <LoadingBlock rows={3} />
            ) : articles.isError ? (
              <ErrorState error={articles.error} onRetry={() => void articles.refetch()} />
            ) : articles.data.items.length === 0 ? (
              <EmptyState title="No articles yet" />
            ) : (
              <ul className="divide-y divide-border">
                {articles.data.items.map((a) => (
                  <li key={a.id}>
                    <Link to={`/kb/${a.id}`} className="flex items-center gap-3 py-2.5 hover:text-primary-soft">
                      <BookOpen aria-hidden className="size-4 shrink-0 text-text-subtle" />
                      <span className="min-w-0 flex-1 truncate">{a.title}</span>
                      {a.category && <span className="hidden text-xs text-text-muted sm:block">{a.category.name}</span>}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        )}
      </div>
    </div>
  )
}
