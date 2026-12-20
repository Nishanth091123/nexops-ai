import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { PackagePlus } from 'lucide-react'
import { api } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { relativeTime } from '../../lib/format'
import { useToast } from '../../lib/toast'
import type { TicketDetail } from '../../lib/types'
import { PART_STATUS, PART_STEPS, type PartRequest } from '../../lib/work'
import { OPEN_STATUSES } from '../../lib/tickets'
import { cn } from '../../lib/cn'
import { Badge } from '../ui/Badge'
import { Button } from '../ui/Button'
import { Field, Input, Textarea } from '../ui/Field'
import { EmptyState, ErrorState, LoadingBlock } from '../ui/States'

/** Requirements tab: spare / part requests raised to IT stores, approved by the IT Manager or Owner. */
export function PartsPanel({ ticket, onChange }: { ticket: TicketDetail; onChange: () => void }) {
  const { can } = useAuth()
  const toast = useToast()
  const queryClient = useQueryClient()
  const key = ['parts', ticket.id]
  const parts = useQuery({ queryKey: key, queryFn: () => api.get<PartRequest[]>(`/tickets/${ticket.id}/part-requests`) })
  const [form, setForm] = useState({ item: '', quantity: '1', reason: '', cost: '' })
  const [showForm, setShowForm] = useState(false)
  const done = () => {
    void queryClient.invalidateQueries({ queryKey: key })
    void queryClient.invalidateQueries({ queryKey: ['part-requests'] })
    onChange()
  }
  const create = useMutation({
    mutationFn: () =>
      api.post<PartRequest>(`/tickets/${ticket.id}/part-requests`, {
        item: form.item.trim(),
        quantity: Number(form.quantity) || 1,
        reason: form.reason.trim(),
        estimated_cost: form.cost ? Number(form.cost) : null,
      }),
    onSuccess: () => {
      toast.success('Request sent to the IT Manager / Owner for approval.')
      setForm({ item: '', quantity: '1', reason: '', cost: '' })
      setShowForm(false)
      done()
    },
    onError: toast.error,
  })
  const step = useMutation({
    mutationFn: ({ id, status }: { id: string; status: string }) => api.post<PartRequest>(`/part-requests/${id}/status`, { status }),
    onSuccess: (pr) => {
      toast.success(`Marked ${PART_STATUS[pr.status].label.toLowerCase()}.`)
      done()
    },
    onError: toast.error,
  })
  const decide = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: 'approve' | 'reject' }) => api.post<PartRequest>(`/part-requests/${id}/decision`, { decision }),
    onSuccess: (pr) => {
      toast.success(`Request ${pr.status}.`)
      done()
    },
    onError: toast.error,
  })
  const open = OPEN_STATUSES.includes(ticket.status)
  const valid = form.item.trim().length >= 2 && form.reason.trim().length >= 5 && Number(form.quantity) >= 1

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-text-muted">Spares and parts needed to fix this ticket. The IT Manager or Owner approves each request; the requester sees "Waiting for a spare part".</p>
        {open && !showForm && (
          <Button size="sm" onClick={() => setShowForm(true)}>
            <PackagePlus className="size-4" /> Request a part
          </Button>
        )}
      </div>
      {showForm && (
        <form
          className="space-y-3 rounded-card border border-border bg-surface-2/40 p-3"
          onSubmit={(e) => {
            e.preventDefault()
            if (valid) create.mutate()
          }}
        >
          <div className="grid gap-3 sm:grid-cols-[1fr_6rem_9rem]">
            <Field label="Item">{(p) => <Input {...p} value={form.item} maxLength={200} placeholder="e.g. 65W USB-C charger" onChange={(e) => setForm({ ...form, item: e.target.value })} />}</Field>
            <Field label="Quantity">{(p) => <Input {...p} type="number" min={1} max={1000} value={form.quantity} onChange={(e) => setForm({ ...form, quantity: e.target.value })} />}</Field>
            <Field label="Est. cost (₹, optional)">{(p) => <Input {...p} type="number" min={0} value={form.cost} onChange={(e) => setForm({ ...form, cost: e.target.value })} />}</Field>
          </div>
          <Field label="Why is it needed?">{(p) => <Textarea {...p} rows={2} maxLength={2000} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} />}</Field>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" size="sm" onClick={() => setShowForm(false)}>
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={!valid || create.isPending}>
              Send for approval
            </Button>
          </div>
        </form>
      )}
      {parts.isLoading ? (
        <LoadingBlock rows={2} />
      ) : parts.isError ? (
        <ErrorState error={parts.error} onRetry={() => void parts.refetch()} />
      ) : !parts.data?.length ? (
        <EmptyState title="No parts requested">Request a part if the fix needs hardware or a licence from IT stores.</EmptyState>
      ) : (
        <ul className="space-y-3">
          {parts.data.map((pr) => {
            const s = PART_STATUS[pr.status]
            const reached = PART_STEPS.indexOf(pr.status)
            return (
              <li key={pr.id} className="rounded-card border border-border p-3" data-testid="part-request">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="font-medium">
                    {pr.quantity} × {pr.item}
                    {pr.estimated_cost !== null && <span className="ml-2 text-xs text-text-muted">≈ ₹{pr.estimated_cost.toLocaleString('en-IN')}</span>}
                  </p>
                  <Badge tone={s.tone}>{s.label}</Badge>
                </div>
                <p className="mt-1 text-sm text-text-muted">{pr.reason}</p>
                {reached >= 0 && (
                  <ol className="mt-3 flex items-center gap-1 text-[11px]" aria-label="Part request progress">
                    {PART_STEPS.map((st, i) => (
                      <li key={st} className="flex flex-1 items-center gap-1">
                        <span className={cn('h-1.5 flex-1 rounded-full', i <= reached ? 'bg-success' : 'bg-surface-2')} />
                        <span className={cn(i <= reached ? 'text-text' : 'text-text-subtle')}>{st[0].toUpperCase() + st.slice(1)}</span>
                      </li>
                    ))}
                  </ol>
                )}
                <p className="mt-2 text-xs text-text-subtle">
                  Requested by {pr.requested_by?.full_name ?? '—'} {relativeTime(pr.created_at)}
                  {pr.decided_by && ` · ${pr.status === 'rejected' ? 'Rejected' : 'Approved'} by ${pr.decided_by.full_name}`}
                  {pr.decision_note && ` · "${pr.decision_note}"`}
                </p>
                <div className="mt-2 flex flex-wrap gap-2">
                  {pr.status === 'requested' && can('parts.approve') && (
                    <>
                      <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate({ id: pr.id, decision: 'approve' })}>
                        Approve
                      </Button>
                      <Button size="sm" variant="secondary" disabled={decide.isPending} onClick={() => decide.mutate({ id: pr.id, decision: 'reject' })}>
                        Reject
                      </Button>
                    </>
                  )}
                  {pr.status === 'approved' && (
                    <Button size="sm" variant="secondary" disabled={step.isPending} onClick={() => step.mutate({ id: pr.id, status: 'ordered' })}>
                      Mark ordered
                    </Button>
                  )}
                  {(pr.status === 'approved' || pr.status === 'ordered') && (
                    <Button size="sm" variant="secondary" disabled={step.isPending} onClick={() => step.mutate({ id: pr.id, status: 'received' })}>
                      Mark received
                    </Button>
                  )}
                  {['requested', 'approved', 'ordered'].includes(pr.status) && (
                    <Button size="sm" variant="ghost" disabled={step.isPending} onClick={() => step.mutate({ id: pr.id, status: 'cancelled' })}>
                      Cancel request
                    </Button>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
