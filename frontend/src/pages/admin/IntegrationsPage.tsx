import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { PlugZap } from 'lucide-react'
import { api } from '../../lib/api'
import { verificationText } from '../../lib/admin'
import { useToast } from '../../lib/toast'
import type { IntegrationStatus } from '../../lib/types'
import { Badge, HonestyLabel, type BadgeTone } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { ErrorState, LoadingBlock } from '../../components/ui/States'

const STATUS: Record<IntegrationStatus['status'], { label: string; tone: BadgeTone }> = {
  configured: { label: 'Configured', tone: 'success' },
  not_configured: { label: 'Not configured', tone: 'warning' },
  error: { label: 'Error', tone: 'danger' },
  disabled: { label: 'Not built yet', tone: 'neutral' },
}

export function IntegrationsPage() {
  const toast = useToast()
  const queryClient = useQueryClient()
  const list = useQuery({ queryKey: ['admin', 'integrations'], queryFn: () => api.get<IntegrationStatus[]>('/admin/integrations') })
  const test = useMutation({
    mutationFn: (key: string) => api.post<IntegrationStatus>(`/admin/integrations/${key}/test`),
    onSuccess: (row) => {
      queryClient.setQueryData<IntegrationStatus[]>(['admin', 'integrations'], (rows) => rows?.map((r) => (r.key === row.key ? row : r)))
      if (row.status === 'configured') toast.success(`${row.name}: check passed.`)
      else toast.failure(`${row.name}: ${row.detail ?? row.status}`)
    },
    onError: toast.error,
  })

  if (list.isPending) return <LoadingBlock rows={5} />
  if (list.isError) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />

  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-sm text-text-muted">
        Keys and passwords live only in the server environment and are never shown here. Missing settings are reported as <em>Not configured</em> with setup steps;
        nothing is ever shown as working without a real check. <strong>Test</strong> makes a live, read-only call and is recorded in the audit log.
      </p>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {list.data.map((row) => {
          const s = STATUS[row.status]
          const testable = row.status === 'configured' || row.status === 'error'
          return (
            <Card key={row.key} className="flex flex-col gap-3 rounded-panel">
              <div className="flex items-start justify-between gap-2">
                <h2 className="flex items-center gap-2 font-semibold">
                  <PlugZap aria-hidden className="size-5 text-primary-soft" /> {row.name}
                </h2>
                <span className="shrink-0 whitespace-nowrap">{row.status === 'not_configured' ? <HonestyLabel kind="not-configured" /> : <Badge tone={s.tone}>{s.label}</Badge>}</span>
              </div>
              <p className="flex-1 text-sm text-text-muted">{row.detail}</p>
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs text-text-subtle">{verificationText(row)}</span>
                {testable && (
                  <Button variant="secondary" size="sm" disabled={test.isPending && test.variables === row.key} onClick={() => test.mutate(row.key)}>
                    {test.isPending && test.variables === row.key ? 'Testing…' : 'Test'}
                  </Button>
                )}
              </div>
            </Card>
          )
        })}
      </div>
    </div>
  )
}
