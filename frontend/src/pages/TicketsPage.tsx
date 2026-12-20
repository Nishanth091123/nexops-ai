import { useState, type FormEvent } from 'react'
import { useSearchParams, useNavigate } from 'react-router'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { Filter, Plus, Search, X } from 'lucide-react'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { portalFor } from '../lib/portal'
import { STATUS_LABEL } from '../lib/format'
import { OPEN_STATUSES } from '../lib/tickets'
import type { Category, Page, TicketSummary } from '../lib/types'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { Input, Select } from '../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock, Spinner } from '../components/ui/States'
import { TicketTable } from '../components/tickets/TicketTable'

const FILTER_KEYS = ['q', 'status', 'priority', 'category_id', 'assignee_id', 'sla', 'sort', 'my_groups', 'department_id', 'group_id', 'created_from', 'created_to'] as const
// Filters set by the management dashboard drill-down (no dropdown of their own).
const DRILL_KEYS = ['department_id', 'group_id', 'created_from', 'created_to'] as const

interface TicketQueues { mine: number; my_groups: number; unassigned: number; at_risk: number; breached: number; open: number }
type QueueKey = keyof TicketQueues | 'all'
const OPEN = OPEN_STATUSES.map((s) => ['status', s] as [string, string])

/** Agent workspace queues, like the saved views of an enterprise service desk. */
const STAFF_VIEWS: { key: QueueKey; label: string; params: [string, string][] }[] = [
  { key: 'mine', label: 'My work', params: [['assignee_id', 'me'], ...OPEN] },
  { key: 'my_groups', label: 'My groups', params: [['my_groups', 'true'], ...OPEN] },
  { key: 'unassigned', label: 'Unassigned', params: [['assignee_id', 'none'], ...OPEN] },
  { key: 'at_risk', label: 'SLA at risk', params: [['sla', 'at_risk'], ...OPEN] },
  { key: 'breached', label: 'SLA breached', params: [['sla', 'breached'], ...OPEN] },
  { key: 'open', label: 'All open', params: OPEN },
  { key: 'all', label: 'All tickets', params: [] },
]
const EMPLOYEE_VIEWS: { key: string; label: string; params: [string, string][] }[] = [
  { key: 'open', label: 'Open requests', params: OPEN },
  { key: 'done', label: 'Resolved & closed', params: [['status', 'resolved'], ['status', 'closed']] },
  { key: 'all', label: 'All', params: [] },
]

export function TicketsPage() {
  const { user, can } = useAuth()
  const staff = can('ticket.read.all')
  const portal = portalFor(user?.permissions ?? [])
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const urlQ = params.get('q') ?? ''
  const [q, setQ] = useState(urlQ)
  const [syncedQ, setSyncedQ] = useState(urlQ)
  // Keep the search box in step with the URL (e.g. a search from the top bar) without an effect.
  if (urlQ !== syncedQ) {
    setSyncedQ(urlQ)
    setQ(urlQ)
  }

  const statuses = params.getAll('status')
  const statusValue = statuses.length === 0 ? '' : statuses.length > 1 ? 'open' : statuses[0]
  const filters = {
    q: params.get('q') ?? undefined,
    status: statuses,
    priority: params.get('priority') ?? undefined,
    category_id: params.get('category_id') ?? undefined,
    assignee_id: params.get('assignee_id') ?? undefined,
    sla: params.get('sla') ?? undefined,
    // The agent queue is worked in priority order by default.
    sort: params.get('sort') ?? (portal === 'agent' ? 'priority' : undefined),
    my_groups: params.get('my_groups') ?? undefined,
    department_id: params.get('department_id') ?? undefined,
    group_id: params.get('group_id') ?? undefined,
    created_from: params.get('created_from') ?? undefined,
    created_to: params.get('created_to') ?? undefined,
  }
  const drilled = DRILL_KEYS.filter((k) => params.get(k))
  const queues = useQuery({ queryKey: ['tickets', 'queues'], queryFn: () => api.get<TicketQueues>('/tickets/queues'), enabled: staff })
  const views = staff ? STAFF_VIEWS : EMPLOYEE_VIEWS
  const activeView = params.get('view') ?? 'all'
  const openView = (v: (typeof views)[number]) => {
    const next = new URLSearchParams(v.params)
    if (v.key !== 'all') next.set('view', v.key)
    setParams(next, { replace: true })
  }
  const categories = useQuery({ queryKey: ['categories'], queryFn: () => api.get<Category[]>('/ticket-categories') })
  const list = useInfiniteQuery({
    queryKey: ['tickets', 'list', filters],
    queryFn: ({ pageParam }) => api.get<Page<TicketSummary>>('/tickets', { ...filters, limit: 25, cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  })

  const update = (key: string, value: string | string[]) => {
    const next = new URLSearchParams(params)
    next.delete(key)
    next.delete('view') // a changed filter no longer matches the saved view
    ;(Array.isArray(value) ? value : [value]).filter(Boolean).forEach((v) => next.append(key, v))
    setParams(next, { replace: true })
  }
  const submitSearch = (e: FormEvent) => {
    e.preventDefault()
    update('q', q.trim())
  }
  const active = FILTER_KEYS.some((k) => params.getAll(k).length > 0)
  const tickets = list.data?.pages.flatMap((p) => p.items) ?? []

  return (
    <div className="mx-auto max-w-[1400px] space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">{portal === 'agent' ? 'My queue' : staff ? 'All tickets' : 'My tickets'}</h1>
          <p className="text-sm text-text-muted">
            {portal === 'agent'
              ? 'Tickets for your support groups and tickets assigned to you, most urgent first.'
              : staff
                ? 'Every department and support team.'
                : 'Requests you have raised with IT.'}
          </p>
        </div>
        {can('ticket.create') && (
          <Button onClick={() => void navigate('/tickets/new')}>
            <Plus className="size-4" /> New ticket
          </Button>
        )}
      </div>

      <nav aria-label="Ticket views" className="-mb-1 flex gap-1 overflow-x-auto border-b border-border">
        {views.map((v) => {
          const count = staff && v.key !== 'all' ? queues.data?.[v.key as keyof TicketQueues] : undefined
          const current = activeView === v.key
          return (
            <button
              key={v.key}
              type="button"
              aria-current={current ? 'page' : undefined}
              onClick={() => openView(v)}
              className={`-mb-px flex shrink-0 items-center gap-2 border-b-2 px-3 py-2 text-sm transition-colors ${
                current ? 'border-primary font-medium text-text' : 'border-transparent text-text-muted hover:text-text'
              }`}
            >
              {v.label}
              {count !== undefined && (
                <span className={`rounded-full px-1.5 py-0.5 text-[11px] leading-none ${v.key === 'breached' && count > 0 ? 'bg-danger/20 text-danger' : 'bg-surface-2 text-text-muted'}`}>
                  {count}
                </span>
              )}
            </button>
          )
        })}
      </nav>

      <Card className="space-y-3 p-4">
        <form onSubmit={submitSearch} role="search" className="flex gap-2">
          <div className="relative flex-1">
            <Search aria-hidden className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-text-subtle" />
            <Input aria-label="Filter this list by text" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search title, description or PD-number" className="pl-9" />
          </div>
          <Button type="submit" variant="secondary">
            Search
          </Button>
        </form>
        <div className="flex flex-wrap items-center gap-2">
          <Filter aria-hidden className="size-4 text-text-muted" />
          <Select aria-label="Status" className="w-auto" value={statusValue} onChange={(e) => update('status', e.target.value === 'open' ? OPEN_STATUSES : e.target.value)}>
            <option value="">Any status</option>
            <option value="open">All open</option>
            {Object.entries(STATUS_LABEL).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </Select>
          <Select aria-label="Priority" className="w-auto" value={filters.priority ?? ''} onChange={(e) => update('priority', e.target.value)}>
            <option value="">Any priority</option>
            {['P1', 'P2', 'P3', 'P4'].map((p) => (
              <option key={p}>{p}</option>
            ))}
          </Select>
          <Select aria-label="Category" className="w-auto" value={filters.category_id ?? ''} onChange={(e) => update('category_id', e.target.value)}>
            <option value="">Any category</option>
            {categories.data?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
          {staff && (
            <>
              <Select aria-label="Assignee" className="w-auto" value={filters.assignee_id ?? ''} onChange={(e) => update('assignee_id', e.target.value)}>
                <option value="">Anyone</option>
                <option value="me">Assigned to me</option>
                <option value="none">Unassigned</option>
              </Select>
              <Select aria-label="SLA" className="w-auto" value={filters.sla ?? ''} onChange={(e) => update('sla', e.target.value)}>
                <option value="">Any SLA state</option>
                <option value="ok">Within SLA</option>
                <option value="at_risk">At risk</option>
                <option value="breached">Breached</option>
              </Select>
            </>
          )}
          <Select aria-label="Sort" className="w-auto" value={filters.sort ?? '-created_at'} onChange={(e) => update('sort', e.target.value === '-created_at' ? '' : e.target.value)}>
            <option value="-created_at">Newest first</option>
            <option value="created_at">Oldest first</option>
            <option value="priority">Priority</option>
            <option value="resolution_due_at">Due soonest</option>
          </Select>
          {drilled.length > 0 && (
            <span className="inline-flex items-center gap-1 rounded-full border border-primary/40 bg-primary/10 px-2.5 py-1 text-xs text-primary-soft" data-testid="drill-filter">
              Filtered from dashboard: {drilled.map((k) => ({ department_id: 'department', group_id: 'team', created_from: 'created after', created_to: 'older than' })[k]).join(', ')}
              <button aria-label="Remove dashboard filter" onClick={() => { const next = new URLSearchParams(params); DRILL_KEYS.forEach((k) => next.delete(k)); setParams(next, { replace: true }) }}>
                <X className="size-3" />
              </button>
            </span>
          )}
          {active && (
            <Button variant="ghost" size="sm" onClick={() => setParams(new URLSearchParams(), { replace: true })}>
              <X className="size-4" /> Clear filters
            </Button>
          )}
        </div>
      </Card>

      <Card className="p-4">
        {list.isLoading ? (
          <LoadingBlock rows={8} />
        ) : list.isError ? (
          <ErrorState error={list.error} onRetry={() => void list.refetch()} />
        ) : tickets.length === 0 ? (
          <EmptyState
            title={active ? 'No tickets match these filters' : 'No tickets yet'}
            action={
              active ? (
                <Button variant="secondary" size="sm" onClick={() => setParams(new URLSearchParams())}>
                  Clear filters
                </Button>
              ) : can('ticket.create') ? (
                <Button size="sm" onClick={() => void navigate('/tickets/new')}>
                  Create your first ticket
                </Button>
              ) : undefined
            }
          />
        ) : (
          <>
            <TicketTable tickets={tickets} />
            <div className="mt-4 flex items-center justify-center gap-3 text-sm text-text-muted">
              <span>{tickets.length} shown</span>
              {list.hasNextPage && (
                <Button variant="secondary" size="sm" onClick={() => void list.fetchNextPage()} disabled={list.isFetchingNextPage}>
                  {list.isFetchingNextPage ? <Spinner className="size-4" /> : 'Load more'}
                </Button>
              )}
            </div>
          </>
        )}
      </Card>
    </div>
  )
}
