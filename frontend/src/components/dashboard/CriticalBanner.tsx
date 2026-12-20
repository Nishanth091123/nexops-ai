import { Link } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { AlertOctagon, ChevronRight } from 'lucide-react'
import { api } from '../../lib/api'
import { relativeTime } from '../../lib/format'
import type { CriticalIssues } from '../../lib/work'
import { Badge } from '../ui/Badge'
import { OPEN_STATUSES } from '../../lib/tickets'
import { useNow } from '../../lib/useNow'

const REASON: Record<string, string> = { p1: 'P1', breached: 'SLA breached', stale: 'Open > 7 days' }

/** Critical issues for managers: P1 tickets, SLA breaches and tickets open for more than a week. */
export function CriticalBanner() {
  const critical = useQuery({ queryKey: ['dashboard', 'critical'], queryFn: () => api.get<CriticalIssues>('/dashboard/critical', { limit: 5 }), refetchInterval: 60_000 })
  const now = useNow(3_600_000)
  const c = critical.data
  if (!c || c.total === 0) return null
  const open = OPEN_STATUSES.map((s) => `status=${s}`).join('&')
  const staleBefore = new Date(now - c.stale_days * 86_400_000).toISOString()
  return (
    <section aria-label="Critical issues" className="rounded-panel border border-danger/50 bg-gradient-to-r from-danger/20 via-danger/10 to-transparent p-4" data-testid="critical-banner">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <h2 className="flex items-center gap-2 text-lg font-semibold text-danger-soft">
          <AlertOctagon className="size-6" /> {c.total} critical {c.total === 1 ? 'issue needs' : 'issues need'} attention
        </h2>
        <div className="flex flex-wrap gap-2 text-sm">
          <Link to={`/tickets?priority=P1&${open}`} className="rounded-full border border-danger/40 px-3 py-1 hover:bg-danger/20">
            {c.p1_open} P1 open
          </Link>
          <Link to={`/tickets?sla=breached&${open}`} className="rounded-full border border-danger/40 px-3 py-1 hover:bg-danger/20">
            {c.breached} SLA breached
          </Link>
          <Link to={`/tickets?created_to=${encodeURIComponent(staleBefore)}&${open}`} className="rounded-full border border-danger/40 px-3 py-1 hover:bg-danger/20">
            {c.stale} open &gt; {c.stale_days} days
          </Link>
        </div>
      </div>
      <ul className="mt-3 divide-y divide-danger/20">
        {c.items.map((t) => (
          <li key={t.id}>
            <Link to={`/tickets/${t.id}`} className="flex flex-wrap items-center gap-2 py-2 text-sm hover:underline">
              <span className="font-mono text-xs text-text-muted">{t.number}</span>
              <span className="min-w-0 flex-1 truncate">{t.title}</span>
              {t.reasons.map((r) => (
                <Badge key={r} tone="danger">
                  {REASON[r]}
                </Badge>
              ))}
              <span className="text-xs text-text-muted">
                {t.assignee ?? 'Unassigned'} · {t.assignment_group ?? 'No group'} · {relativeTime(t.created_at)}
              </span>
              <ChevronRight className="size-4 text-text-subtle" />
            </Link>
          </li>
        ))}
      </ul>
    </section>
  )
}
