import { useState } from 'react'
import { Link } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { PackageCheck, Workflow } from 'lucide-react'
import { api } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { relativeTime } from '../../lib/format'
import { useToast } from '../../lib/toast'
import type { Page, Priority } from '../../lib/types'
import { PART_STATUS, type PartRequest, type PartStatus } from '../../lib/work'
import { paramsSummary, RISK, type ApprovalRequest } from '../../lib/automation'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { Input, Select } from '../../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock } from '../../components/ui/States'
import { PriorityBadge } from '../../components/tickets/TicketBadges'

/** Approvals inbox: spare-part requests and automation runs waiting for the IT Manager or Owner. */
export function ApprovalsPage() {
  const { can } = useAuth()
  return (
    <div className="mx-auto max-w-[1200px] space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Approvals</h1>
        <p className="text-sm text-text-muted">Spare and part requests from engineers, and automation runs waiting for a decision. Nobody can approve their own request.</p>
      </div>
      {can('parts.approve') && <PartApprovals />}
      {can('automation.approve') && <AutomationApprovals />}
    </div>
  )
}

function PartApprovals() {
  const toast = useToast()
  const queryClient = useQueryClient()
  const [status, setStatus] = useState<PartStatus | ''>('requested')
  const [notes, setNotes] = useState<Record<string, string>>({})
  const list = useQuery({ queryKey: ['part-requests', status], queryFn: () => api.get<PartRequest[]>('/part-requests', { status: status || undefined }) })
  const decide = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: 'approve' | 'reject' }) => api.post<PartRequest>(`/part-requests/${id}/decision`, { decision, note: notes[id]?.trim() || null }),
    onSuccess: (pr) => {
      toast.success(`${pr.item}: ${pr.status}. The engineer has been notified.`)
      void queryClient.invalidateQueries({ queryKey: ['part-requests'] })
      void queryClient.invalidateQueries({ queryKey: ['parts', pr.ticket.id] })
    },
    onError: toast.error,
  })
  return (
    <Card className="rounded-panel">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold">
          <PackageCheck className="size-5 text-primary-soft" /> Spare & part requests
        </h2>
        <Select aria-label="Part request status" className="w-48" value={status} onChange={(e) => setStatus(e.target.value as PartStatus | '')}>
          <option value="requested">Waiting for approval</option>
          <option value="">All open</option>
          <option value="approved">Approved</option>
          <option value="ordered">Ordered</option>
          <option value="received">Received</option>
          <option value="rejected">Rejected</option>
          <option value="cancelled">Cancelled</option>
        </Select>
      </div>
      {list.isLoading ? (
        <LoadingBlock rows={3} />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : !list.data?.length ? (
        <EmptyState title="Nothing here">No part requests with this status.</EmptyState>
      ) : (
        <ul className="divide-y divide-border/60">
          {list.data.map((pr) => (
            <li key={pr.id} className="space-y-2 py-3" data-testid="approval-part">
              <div className="flex flex-wrap items-center gap-2">
                <p className="font-medium">
                  {pr.quantity} × {pr.item}
                </p>
                {pr.estimated_cost !== null && <span className="text-sm text-text-muted">≈ ₹{pr.estimated_cost.toLocaleString('en-IN')}</span>}
                <Badge tone={PART_STATUS[pr.status].tone}>{PART_STATUS[pr.status].label}</Badge>
                <Link to={`/tickets/${pr.ticket.id}`} className="ml-auto inline-flex items-center gap-2 text-sm hover:underline">
                  <span className="font-mono text-xs text-text-muted">{pr.ticket.number}</span> {pr.ticket.title}
                  <PriorityBadge priority={pr.ticket.priority as Priority} short />
                </Link>
              </div>
              <p className="text-sm text-text-muted">{pr.reason}</p>
              <p className="text-xs text-text-subtle">
                Requested by {pr.requested_by?.full_name ?? '—'} {relativeTime(pr.created_at)}
                {pr.decided_by && ` · decided by ${pr.decided_by.full_name}`}
                {pr.decision_note && ` · "${pr.decision_note}"`}
              </p>
              {pr.status === 'requested' && (
                <div className="flex flex-wrap gap-2">
                  <Input aria-label={`Note for ${pr.item}`} placeholder="Note (optional)" className="h-8 max-w-xs" value={notes[pr.id] ?? ''} onChange={(e) => setNotes({ ...notes, [pr.id]: e.target.value })} />
                  <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate({ id: pr.id, decision: 'approve' })}>
                    Approve
                  </Button>
                  <Button size="sm" variant="secondary" disabled={decide.isPending} onClick={() => decide.mutate({ id: pr.id, decision: 'reject' })}>
                    Reject
                  </Button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function AutomationApprovals() {
  const pending = useQuery({ queryKey: ['automation', 'requests', 'approvals'], queryFn: () => api.get<Page<ApprovalRequest>>('/automation/requests', { status: 'pending', limit: 20 }) })
  return (
    <Card className="rounded-panel">
      <div className="mb-4 flex items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold">
          <Workflow className="size-5 text-primary-soft" /> Automation runs
        </h2>
        <Link to="/automation" className="text-sm text-primary-soft hover:underline">
          Open automation →
        </Link>
      </div>
      {pending.isLoading ? (
        <LoadingBlock rows={2} />
      ) : pending.isError ? (
        <ErrorState error={pending.error} onRetry={() => void pending.refetch()} />
      ) : pending.data?.items.length ? (
        <ul className="divide-y divide-border/60">
          {pending.data.items.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
              <Link to={`/automation/requests/${r.id}`} className="font-medium hover:underline">
                {r.workflow.name}
              </Link>
              <Badge tone={RISK[r.workflow.risk_level].tone}>{RISK[r.workflow.risk_level].label}</Badge>
              <span className="truncate text-xs text-text-muted">
                {paramsSummary(r.params)} · {r.requested_by.full_name} · {relativeTime(r.created_at)}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <EmptyState title="No automation runs waiting" />
      )}
    </Card>
  )
}
