import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../lib/api'
import { formatMinutes, PRIORITIES, toPolicies, type SlaDraft } from '../../lib/admin'
import { errorMessage, useToast } from '../../lib/toast'
import type { Priority, SlaPolicy } from '../../lib/types'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { Input } from '../../components/ui/Field'
import { ErrorState, LoadingBlock } from '../../components/ui/States'
import { PriorityBadge } from '../../components/tickets/TicketBadges'
import { FormError } from '../AuthLayout'

type Draft = SlaDraft

function toDraft(policies: SlaPolicy[]): Draft {
  const draft = {} as Draft
  for (const p of PRIORITIES) {
    const row = policies.find((x) => x.priority === p)
    draft[p] = { response: row ? String(+(row.response_minutes / 60).toFixed(2)) : '', resolution: row ? String(+(row.resolution_minutes / 60).toFixed(2)) : '' }
  }
  return draft
}

export function SlaPage() {
  const policies = useQuery({ queryKey: ['admin', 'sla'], queryFn: () => api.get<SlaPolicy[]>('/admin/sla-policies') })
  if (policies.isPending) return <LoadingBlock rows={4} />
  if (policies.isError) return <ErrorState error={policies.error} onRetry={() => void policies.refetch()} />
  return <SlaEditor key={JSON.stringify(policies.data)} policies={policies.data} />
}

function SlaEditor({ policies }: { policies: SlaPolicy[] }) {
  const toast = useToast()
  const queryClient = useQueryClient()
  const [draft, setDraft] = useState<Draft>(() => toDraft(policies))
  const [error, setError] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (body: SlaPolicy[]) => api.put<SlaPolicy[]>('/admin/sla-policies', body),
    onSuccess: (data) => {
      queryClient.setQueryData(['admin', 'sla'], data)
      toast.success('SLA policies saved. They apply to tickets created from now on.')
    },
    onError: (err) => setError(errorMessage(err)),
  })
  const submit = () => {
    const result = toPolicies(draft)
    if (typeof result === 'string') return setError(result)
    setError(null)
    save.mutate(result)
  }
  const set = (p: Priority, field: 'response' | 'resolution', value: string) => setDraft((d) => ({ ...d, [p]: { ...d[p], [field]: value } }))

  return (
    <Card className="max-w-3xl rounded-panel">
      <h2 className="font-semibold">Service level targets</h2>
      <p className="mt-1 text-sm text-text-muted">
        Hours on a 24x7 clock. The clock pauses while a ticket waits on the requester. A ticket is <em>at risk</em> when less than 25% of its resolution window remains.
      </p>
      <div className="mt-4 space-y-3">
        <FormError message={error} />
        <table className="w-full text-left text-sm">
          <thead className="text-xs text-text-muted">
            <tr className="border-b border-border">
              <th scope="col" className="py-2 pr-3 font-medium">Priority</th>
              <th scope="col" className="py-2 pr-3 font-medium">First response (hours)</th>
              <th scope="col" className="py-2 pr-3 font-medium">Resolution (hours)</th>
              <th scope="col" className="py-2 font-medium">Current</th>
            </tr>
          </thead>
          <tbody>
            {PRIORITIES.map((p) => {
              const current = policies.find((x) => x.priority === p)
              return (
                <tr key={p} className="border-b border-border/60 last:border-0">
                  <td className="py-2.5 pr-3"><PriorityBadge priority={p} /></td>
                  <td className="py-2.5 pr-3">
                    <Input aria-label={`${p} first response hours`} type="number" min="0.1" step="0.5" value={draft[p].response} onChange={(e) => set(p, 'response', e.target.value)} className="w-28" />
                  </td>
                  <td className="py-2.5 pr-3">
                    <Input aria-label={`${p} resolution hours`} type="number" min="0.1" step="1" value={draft[p].resolution} onChange={(e) => set(p, 'resolution', e.target.value)} className="w-28" />
                  </td>
                  <td className="py-2.5 text-xs text-text-muted">
                    {current ? `${formatMinutes(current.response_minutes)} / ${formatMinutes(current.resolution_minutes)}` : 'Not set'}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        <div className="flex gap-2">
          <Button onClick={submit} disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save policies'}</Button>
          <Button variant="secondary" onClick={() => { setDraft(toDraft(policies)); setError(null) }}>Reset</Button>
        </div>
      </div>
    </Card>
  )
}
