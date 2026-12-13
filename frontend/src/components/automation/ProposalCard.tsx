import { useState } from 'react'
import { Link } from 'react-router'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Wand2 } from 'lucide-react'
import { api } from '../../lib/api'
import { paramsSummary, RISK, type ActionProposal, type ApprovalRequest } from '../../lib/automation'
import { useToast } from '../../lib/toast'
import { Badge, HonestyLabel } from '../ui/Badge'
import { Button } from '../ui/Button'

/**
 * A Copilot action proposal. It does nothing by itself: the user must submit it, and then
 * (unless it is a read-only check) another person must approve it before anything runs.
 */
export function ProposalCard({ proposal, onDismiss }: { proposal: ActionProposal; onDismiss: () => void }) {
  const toast = useToast()
  const queryClient = useQueryClient()
  const [created, setCreated] = useState<ApprovalRequest | null>(null)
  const submit = useMutation({
    mutationFn: () =>
      api.post<ApprovalRequest>(
        '/automation/requests',
        {
          workflow_key: proposal.workflow_key,
          params: proposal.params,
          justification: proposal.justification,
          copilot_message_id: proposal.message_id,
        },
        { 'Idempotency-Key': `copilot-${proposal.message_id}` },
      ),
    onSuccess: (req) => {
      setCreated(req)
      void queryClient.invalidateQueries({ queryKey: ['automation'] })
      toast.success(req.status === 'pending' ? 'Request sent for approval.' : 'Check ran in the simulated environment.')
    },
    onError: toast.error,
  })
  const risk = RISK[proposal.risk_level]
  return (
    <div className="space-y-3 rounded-card border border-ai/40 bg-ai/5 p-4" data-testid="action-proposal">
      <div className="flex flex-wrap items-center gap-2">
        <Wand2 aria-hidden className="size-4 text-ai-soft" />
        <span className="font-medium">Suggested action: {proposal.workflow_name}</span>
        <Badge tone={risk.tone}>{risk.label}</Badge>
        <HonestyLabel kind="ai-suggestion" />
        <HonestyLabel kind="simulated" />
      </div>
      <p className="text-sm">{paramsSummary(proposal.params)}</p>
      <p className="text-sm text-text-muted">{proposal.justification}</p>
      <p className="text-xs text-text-muted">
        {proposal.requires_approval
          ? 'Nothing runs until you submit this and another person approves it.'
          : 'This read-only check changes nothing; it runs as soon as you submit it.'}{' '}
        Targets the simulated IT environment only.
      </p>
      {created ? (
        <p className="text-sm">
          Request created ({created.status === 'pending' ? 'waiting for approval' : created.status}).{' '}
          <Link to={`/automation/requests/${created.id}`} className="text-primary-soft hover:underline">
            Open request
          </Link>
        </p>
      ) : (
        <div className="flex gap-2">
          <Button size="sm" variant="ai" disabled={submit.isPending} onClick={() => submit.mutate()}>
            {submit.isPending ? 'Submitting…' : proposal.requires_approval ? 'Submit for approval' : 'Run check'}
          </Button>
          <Button size="sm" variant="ghost" onClick={onDismiss}>
            Dismiss
          </Button>
        </div>
      )}
    </div>
  )
}
