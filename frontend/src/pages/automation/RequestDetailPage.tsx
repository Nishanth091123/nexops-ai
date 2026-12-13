import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, CheckCircle2, CircleDashed, Loader2, MinusCircle, RotateCcw, XCircle } from 'lucide-react'
import { api } from '../../lib/api'
import { dateTime, relativeTime } from '../../lib/format'
import { useToast } from '../../lib/toast'
import {
  EXECUTION_STATUS,
  isActive,
  PARAM_LABEL,
  REQUEST_STATUS,
  RISK,
  type ApprovalRequest,
  type Execution,
  type StepStatus,
} from '../../lib/automation'
import { Badge, HonestyLabel } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { Dialog } from '../../components/ui/Dialog'
import { Field, Textarea } from '../../components/ui/Field'
import { ErrorState, LoadingBlock } from '../../components/ui/States'

const STEP_ICON: Record<StepStatus, typeof CheckCircle2> = {
  pending: CircleDashed,
  running: Loader2,
  succeeded: CheckCircle2,
  failed: XCircle,
  skipped: MinusCircle,
}
const STEP_COLOR: Record<StepStatus, string> = {
  pending: 'text-text-subtle',
  running: 'animate-spin text-primary-soft',
  succeeded: 'text-success',
  failed: 'text-danger',
  skipped: 'text-text-subtle',
}

export function RequestDetailPage() {
  const { id } = useParams()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [rejecting, setRejecting] = useState(false)
  const [comment, setComment] = useState('')
  const key = ['automation', 'request', id]
  const req = useQuery({
    queryKey: key,
    queryFn: () => api.get<ApprovalRequest>(`/automation/requests/${id}`),
    // Follow a queued or running execution until it finishes (the worker runs it).
    refetchInterval: (q) => (isActive(q.state.data?.execution) ? 1500 : false),
  })
  const done = (message: string) => (out: ApprovalRequest) => {
    queryClient.setQueryData(key, out)
    void queryClient.invalidateQueries({ queryKey: ['automation'] })
    setRejecting(false)
    setComment('')
    toast.success(message)
  }
  const approve = useMutation({
    mutationFn: () => api.post<ApprovalRequest>(`/automation/requests/${id}/approve`, { comment: comment.trim() || null }),
    onSuccess: done('Approved. The workflow is running in the simulated environment.'),
    onError: toast.error,
  })
  const reject = useMutation({
    mutationFn: () => api.post<ApprovalRequest>(`/automation/requests/${id}/reject`, { comment: comment.trim() }),
    onSuccess: done('Request rejected.'),
    onError: toast.error,
  })
  const cancel = useMutation({
    mutationFn: () => api.post<ApprovalRequest>(`/automation/requests/${id}/cancel`),
    onSuccess: done('Request cancelled.'),
    onError: toast.error,
  })

  if (req.isPending) return <LoadingBlock rows={6} />
  if (req.isError) return <ErrorState error={req.error} onRetry={() => void req.refetch()} />
  const r = req.data
  const status = REQUEST_STATUS[r.status]

  return (
    <div className="space-y-5">
      <Link to="/automation" className="inline-flex items-center gap-1 text-sm text-text-muted hover:text-text">
        <ArrowLeft className="size-4" /> All requests
      </Link>
      <div className="grid gap-5 lg:grid-cols-[1fr_24rem]">
        <div className="space-y-5">
          <Card className="space-y-4 rounded-panel">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-xl font-semibold">{r.workflow.name}</h2>
              <Badge tone={RISK[r.workflow.risk_level].tone}>{RISK[r.workflow.risk_level].label}</Badge>
              <Badge tone={status.tone}>{r.auto_approved ? 'Auto-approved (read-only)' : status.label}</Badge>
              {r.requested_via === 'copilot' && <Badge tone="ai">Suggested by Copilot</Badge>}
              <HonestyLabel kind="simulated" />
            </div>
            <dl className="grid gap-3 text-sm sm:grid-cols-2">
              {Object.entries(r.params).map(([k, v]) => (
                <div key={k}>
                  <dt className="text-xs text-text-muted">{PARAM_LABEL[k] ?? k}</dt>
                  <dd className="font-medium break-all">{v}</dd>
                </div>
              ))}
            </dl>
            <div>
              <h3 className="text-xs text-text-muted">Justification</h3>
              <p className="text-sm whitespace-pre-wrap">{r.justification}</p>
            </div>
            {r.decision_comment && (
              <div>
                <h3 className="text-xs text-text-muted">Decision note</h3>
                <p className="text-sm whitespace-pre-wrap">{r.decision_comment}</p>
              </div>
            )}
          </Card>
          {r.execution ? (
            <ExecutionCard ex={r.execution} requestKey={key} />
          ) : (
            <Card className="rounded-panel text-sm text-text-muted">
              {r.status === 'pending' ? 'Nothing has run. The workflow starts only after another person approves it.' : 'This request did not run.'}
            </Card>
          )}
        </div>
        <Card className="h-fit space-y-4 rounded-panel">
          <dl className="space-y-2 text-sm">
            <Row label="Requested by" value={r.requested_by.full_name} />
            <Row label="Requested" value={`${dateTime(r.created_at)} (${relativeTime(r.created_at)})`} />
            {r.ticket && (
              <div className="flex justify-between gap-3">
                <dt className="text-text-muted">Ticket</dt>
                <dd>
                  <Link to={`/tickets/${r.ticket.id}`} className="text-primary-soft hover:underline">
                    {r.ticket.number}
                  </Link>
                </dd>
              </div>
            )}
            {r.status === 'pending' && <Row label="Expires" value={dateTime(r.expires_at)} />}
            {r.approver && <Row label={r.status === 'rejected' ? 'Rejected by' : 'Approved by'} value={r.approver.full_name} />}
            {r.decided_at && <Row label="Decided" value={dateTime(r.decided_at)} />}
          </dl>
          {r.can_decide && (
            <div className="space-y-3 border-t border-border pt-4">
              <Field label="Note (optional for approval)">
                {(a11y) => <Textarea {...a11y} rows={2} maxLength={2000} value={comment} onChange={(e) => setComment(e.target.value)} />}
              </Field>
              <div className="flex gap-2">
                <Button className="flex-1" disabled={approve.isPending} onClick={() => approve.mutate()}>
                  {approve.isPending ? 'Approving…' : 'Approve and run'}
                </Button>
                <Button variant="danger" className="flex-1" onClick={() => setRejecting(true)}>
                  Reject
                </Button>
              </div>
              <p className="text-xs text-text-muted">Approving runs the workflow against the simulated environment and is recorded in the audit log.</p>
            </div>
          )}
          {r.status === 'pending' && !r.can_decide && (
            <p className="border-t border-border pt-4 text-xs text-text-muted">
              {r.can_cancel
                ? 'Waiting for another person to approve. You cannot approve your own request.'
                : r.workflow.risk_level === 'high'
                  ? 'High-risk: only an automation administrator can approve this.'
                  : 'Waiting for approval.'}
            </p>
          )}
          {r.can_cancel && (
            <Button variant="secondary" className="w-full" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
              {cancel.isPending ? 'Cancelling…' : 'Cancel request'}
            </Button>
          )}
        </Card>
      </div>
      <Dialog
        open={rejecting}
        onClose={() => setRejecting(false)}
        title="Reject this request?"
        footer={
          <>
            <Button variant="secondary" onClick={() => setRejecting(false)}>
              Back
            </Button>
            <Button variant="danger" disabled={comment.trim().length < 3 || reject.isPending} onClick={() => reject.mutate()}>
              {reject.isPending ? 'Rejecting…' : 'Reject'}
            </Button>
          </>
        }
      >
        <Field label="Reason (the requester sees this)">
          {(a11y) => <Textarea {...a11y} rows={3} maxLength={2000} value={comment} onChange={(e) => setComment(e.target.value)} />}
        </Field>
      </Dialog>
    </div>
  )
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-3">
      <dt className="text-text-muted">{label}</dt>
      <dd className="text-right">{value}</dd>
    </div>
  )
}

function ExecutionCard({ ex, requestKey }: { ex: Execution; requestKey: unknown[] }) {
  const toast = useToast()
  const queryClient = useQueryClient()
  const retry = useMutation({
    mutationFn: () => api.post<Execution>(`/automation/executions/${ex.id}/retry`),
    onSuccess: () => {
      toast.success('Retry queued.')
      void queryClient.invalidateQueries({ queryKey: requestKey })
    },
    onError: toast.error,
  })
  const s = EXECUTION_STATUS[ex.status]
  const result = Object.entries(ex.result ?? {}).filter(([k]) => k !== 'simulated')
  return (
    <Card className="space-y-4 rounded-panel" data-testid="execution">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold">
          Execution <span className="text-sm font-normal text-text-muted">attempt {ex.attempt}</span>
        </h2>
        <div className="flex items-center gap-2">
          {ex.is_simulated && <HonestyLabel kind="simulated" />}
          <Badge tone={s.tone}>{s.label}</Badge>
        </div>
      </div>
      <ol className="space-y-3">
        {ex.steps.map((step) => {
          const Icon = STEP_ICON[step.status]
          return (
            <li key={step.position} className="flex gap-3">
              <Icon aria-hidden className={`mt-0.5 size-4 shrink-0 ${STEP_COLOR[step.status]}`} />
              <div className="min-w-0">
                <p className="text-sm font-medium">
                  {step.position}. {step.name} <span className="text-xs font-normal text-text-muted">({step.status})</span>
                </p>
                {step.output && <p className="text-xs break-words text-text-muted">{step.output}</p>}
              </div>
            </li>
          )
        })}
      </ol>
      {ex.error_message && (
        <p role="alert" className="rounded-card border border-danger/40 bg-danger/10 p-3 text-sm text-danger-soft">
          {ex.error_message}
        </p>
      )}
      {result.length > 0 && (
        <div>
          <h3 className="mb-1 text-xs text-text-muted">Result (simulated)</h3>
          <dl className="max-w-xl space-y-1 text-sm">
            {result.map(([k, v]) => (
              <div key={k} className="flex justify-between gap-2">
                <dt className="text-text-muted">{k.replace(/_/g, ' ')}</dt>
                <dd className="text-right break-all">{Array.isArray(v) ? v.join(', ') : String(v)}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}
      <div className="flex items-center justify-between gap-2 text-xs text-text-muted">
        <span>{ex.finished_at ? `Finished ${dateTime(ex.finished_at)}` : ex.started_at ? `Started ${relativeTime(ex.started_at)}` : 'Waiting for the worker…'}</span>
        {ex.can_retry && (
          <Button size="sm" variant="secondary" disabled={retry.isPending} onClick={() => retry.mutate()}>
            <RotateCcw className="size-3.5" /> {retry.isPending ? 'Retrying…' : 'Retry'}
          </Button>
        )}
      </div>
    </Card>
  )
}
