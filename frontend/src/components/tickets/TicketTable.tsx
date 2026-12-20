import { useNavigate } from 'react-router'
import { relativeTime } from '../../lib/format'
import { OPEN_STATUSES } from '../../lib/tickets'
import { useNow } from '../../lib/useNow'
import type { Priority, TicketSummary } from '../../lib/types'

const PRIORITY_EDGE: Record<Priority, string> = { P1: 'border-l-danger', P2: 'border-l-warning', P3: 'border-l-primary', P4: 'border-l-border' }

/** Time left to the resolution target for open tickets, e.g. "in 3 hours" or "2 days ago" (overdue). */
function Due({ ticket, now }: { ticket: TicketSummary; now: number }) {
  if (!ticket.resolution_due_at || !OPEN_STATUSES.includes(ticket.status)) return <span className="text-text-subtle">—</span>
  const overdue = new Date(ticket.resolution_due_at).getTime() < now
  return <span className={overdue ? 'text-danger-soft' : 'text-text-muted'}>{overdue ? `overdue ${relativeTime(ticket.resolution_due_at, now).replace(' ago', '')}` : relativeTime(ticket.resolution_due_at, now)}</span>
}
import { Badge } from '../ui/Badge'
import { PriorityBadge, RiskBadge, SlaBadge, StatusBadge } from './TicketBadges'

export function TicketTable({ tickets, compact = false }: { tickets: TicketSummary[]; compact?: boolean }) {
  const navigate = useNavigate()
  const now = useNow()
  // Risk scores are only sent to IT staff, and only once a model is trained.
  const showRisk = !compact && tickets.some((t) => t.sla_risk_score !== null)
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-left text-sm">
        <thead className="text-xs text-text-muted">
          <tr className="border-b border-border">
            <th scope="col" className="py-2 pr-3 pl-2.5 font-medium">#</th>
            <th scope="col" className="py-2 pr-3 font-medium">Issue</th>
            <th scope="col" className="py-2 pr-3 font-medium">Category</th>
            <th scope="col" className="py-2 pr-3 font-medium">Priority</th>
            <th scope="col" className="py-2 pr-3 font-medium">Status</th>
            {!compact && <th scope="col" className="py-2 pr-3 font-medium">Assignee</th>}
            <th scope="col" className="py-2 pr-3 font-medium">SLA</th>
            {!compact && <th scope="col" className="py-2 pr-3 font-medium">Due</th>}
            {showRisk && <th scope="col" className="py-2 pr-3 font-medium">Breach risk</th>}
            {compact && <th scope="col" className="py-2 font-medium">Created</th>}
          </tr>
        </thead>
        <tbody>
          {tickets.map((t) => (
            <tr
              key={t.id}
              tabIndex={0}
              onClick={() => void navigate(`/tickets/${t.id}`)}
              onKeyDown={(e) => e.key === 'Enter' && void navigate(`/tickets/${t.id}`)}
              className="cursor-pointer border-b border-border/60 transition-colors last:border-0 hover:bg-surface-2/70 focus:bg-surface-2/70 focus:outline-none"
            >
              <td className={`border-l-2 py-2.5 pr-3 pl-2 font-mono text-xs whitespace-nowrap text-text-muted ${PRIORITY_EDGE[t.priority]}`}>{t.number}</td>
              <td className="max-w-96 min-w-64 py-2.5 pr-3">
                <span className="line-clamp-1 font-medium">{t.title}</span>
                {!compact && (
                  <span className="mt-0.5 flex items-center gap-1.5 text-xs text-text-muted">
                    <span className="truncate">{t.requester.full_name}</span>
                    <span aria-hidden>·</span>
                    <span className="whitespace-nowrap">{relativeTime(t.created_at, now)}</span>
                    {t.is_synthetic && (
                      <Badge tone="warning" className="px-1.5 py-0 text-[10px]">
                        Synthetic
                      </Badge>
                    )}
                  </span>
                )}
              </td>
              <td className="max-w-32 truncate py-2.5 pr-3 whitespace-nowrap text-text-muted">{t.category?.name ?? 'Uncategorised'}</td>
              <td className="py-2.5 pr-3">
                <PriorityBadge priority={t.priority} short={compact} />
              </td>
              <td className="py-2.5 pr-3">
                <StatusBadge status={t.status} />
              </td>
              {!compact && (
                <td className="max-w-36 truncate py-2.5 pr-3 whitespace-nowrap text-text-muted">
                  {t.assignee?.full_name ?? <span className="text-text-subtle italic">Unassigned</span>}
                  {t.assignment_group && <span className="block truncate text-[11px] text-text-subtle">{t.assignment_group.name}</span>}
                </td>
              )}
              <td className="py-2.5 pr-3">
                <SlaBadge state={t.sla_state} />
              </td>
              {!compact && (
                <td className="py-2.5 pr-3 text-xs whitespace-nowrap">
                  <Due ticket={t} now={now} />
                </td>
              )}
              {showRisk && <td className="py-2.5 pr-3">{t.sla_risk_score !== null ? <RiskBadge score={t.sla_risk_score} /> : <span className="text-xs text-text-subtle">-</span>}</td>}
              {compact && <td className="py-2.5 whitespace-nowrap text-text-muted">{relativeTime(t.created_at, now)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
