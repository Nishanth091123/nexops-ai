import { useNavigate } from 'react-router'
import { relativeTime } from '../../lib/format'
import type { TicketSummary } from '../../lib/types'
import { Badge } from '../ui/Badge'
import { PriorityBadge, RiskBadge, SlaBadge, StatusBadge } from './TicketBadges'

export function TicketTable({ tickets, compact = false }: { tickets: TicketSummary[]; compact?: boolean }) {
  const navigate = useNavigate()
  // Risk scores are only sent to IT staff, and only once a model is trained.
  const showRisk = !compact && tickets.some((t) => t.sla_risk_score !== null)
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-left text-sm">
        <thead className="text-xs text-text-muted">
          <tr className="border-b border-border">
            <th scope="col" className="py-2 pr-3 font-medium">#</th>
            <th scope="col" className="py-2 pr-3 font-medium">Issue</th>
            {!compact && <th scope="col" className="py-2 pr-3 font-medium">Requester</th>}
            <th scope="col" className="py-2 pr-3 font-medium">Category</th>
            <th scope="col" className="py-2 pr-3 font-medium">Priority</th>
            <th scope="col" className="py-2 pr-3 font-medium">Status</th>
            {!compact && <th scope="col" className="py-2 pr-3 font-medium">Assignee</th>}
            <th scope="col" className="py-2 pr-3 font-medium">SLA</th>
            {showRisk && <th scope="col" className="py-2 pr-3 font-medium">Breach risk</th>}
            <th scope="col" className="py-2 font-medium">Created</th>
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
              <td className="py-2.5 pr-3 font-mono text-xs whitespace-nowrap text-text-muted">{t.number}</td>
              <td className="max-w-72 py-2.5 pr-3">
                <span className="line-clamp-1 font-medium">{t.title}</span>
                {t.is_synthetic && !compact && (
                  <Badge tone="warning" className="mt-1 px-1.5 py-0 text-[10px]">
                    Synthetic
                  </Badge>
                )}
              </td>
              {!compact && <td className="py-2.5 pr-3 text-text-muted">{t.requester.full_name}</td>}
              <td className="py-2.5 pr-3 text-text-muted">{t.category?.name ?? 'Uncategorised'}</td>
              <td className="py-2.5 pr-3">
                <PriorityBadge priority={t.priority} short={compact} />
              </td>
              <td className="py-2.5 pr-3">
                <StatusBadge status={t.status} />
              </td>
              {!compact && <td className="py-2.5 pr-3 text-text-muted">{t.assignee?.full_name ?? 'Unassigned'}</td>}
              <td className="py-2.5 pr-3">
                <SlaBadge state={t.sla_state} />
              </td>
              {showRisk && <td className="py-2.5 pr-3">{t.sla_risk_score !== null ? <RiskBadge score={t.sla_risk_score} /> : <span className="text-xs text-text-subtle">-</span>}</td>}
              <td className="py-2.5 whitespace-nowrap text-text-muted">{relativeTime(t.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
