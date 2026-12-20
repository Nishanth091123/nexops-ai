import { CalendarClock, Check, PackageSearch } from 'lucide-react'
import { dateTime } from '../../lib/format'
import { cn } from '../../lib/cn'
import type { TicketDetail } from '../../lib/types'
import { Card } from '../ui/Card'

/**
 * The requester's view of where their ticket is: Submitted → Assigned → In progress → Resolved,
 * with who is working on it and the expected fix date the engineer set.
 */
export function StatusTimeline({ ticket: t }: { ticket: TicketDetail }) {
  const done = t.status === 'resolved' || t.status === 'closed'
  const working = done || ['in_progress', 'waiting_on_user', 'escalated'].includes(t.status)
  const steps = [
    { label: 'Submitted', detail: dateTime(t.created_at), reached: true },
    {
      label: 'Assigned',
      detail: t.assignee ? t.assignee.full_name : t.assignment_group ? `${t.assignment_group.name} team` : 'Waiting for IT',
      reached: !!t.assignee,
    },
    {
      label: t.status === 'waiting_on_user' ? 'Waiting on you' : 'In progress',
      detail: t.status === 'waiting_on_user' ? 'IT needs a reply from you' : t.waiting_for_parts ? 'Waiting for parts' : working ? 'Being worked on' : '—',
      reached: working,
    },
    { label: t.status === 'closed' ? 'Closed' : 'Resolved', detail: t.resolved_at ? dateTime(t.resolved_at) : '—', reached: done },
  ]
  const current = steps.reduce((last, s, i) => (s.reached ? i : last), 0)
  return (
    <Card className="rounded-panel" data-testid="status-timeline">
      <h2 className="mb-4 font-semibold">Progress</h2>
      <ol className="grid gap-4 sm:grid-cols-4">
        {steps.map((s, i) => (
          <li key={s.label} className="relative flex gap-3 sm:flex-col sm:gap-2" aria-current={i === current ? 'step' : undefined}>
            <span
              className={cn(
                'grid size-8 shrink-0 place-items-center rounded-full border-2 text-sm font-semibold',
                s.reached ? 'border-success bg-success/20 text-success' : 'border-border text-text-subtle',
                i === current && !done && 'border-primary bg-primary/20 text-primary-soft',
                s.label === 'Waiting on you' && i === current && 'border-warning bg-warning/20 text-warning',
              )}
            >
              {s.reached && i < current ? <Check className="size-4" /> : i + 1}
            </span>
            <div className="min-w-0">
              <p className={cn('text-sm font-medium', !s.reached && 'text-text-muted')}>{s.label}</p>
              <p className="truncate text-xs text-text-muted">{s.detail}</p>
            </div>
          </li>
        ))}
      </ol>
      <div className="mt-4 flex flex-wrap gap-3 text-sm">
        {!done && (
          <span className="inline-flex items-center gap-2 rounded-card border border-border bg-surface-2/60 px-3 py-2">
            <CalendarClock className="size-4 text-primary-soft" />
            {t.eta_at ? (
              <span>
                Expected fix by <strong>{new Date(t.eta_at).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' })}</strong>
              </span>
            ) : (
              <span className="text-text-muted">The engineer has not set an expected fix date yet.</span>
            )}
          </span>
        )}
        {t.waiting_for_parts && !done && (
          <span className="inline-flex items-center gap-2 rounded-card border border-warning/40 bg-warning/5 px-3 py-2 text-warning">
            <PackageSearch className="size-4" /> Waiting for a spare part
          </span>
        )}
      </div>
    </Card>
  )
}
