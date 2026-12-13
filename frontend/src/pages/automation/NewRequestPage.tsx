import { useMemo, useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ShieldAlert } from 'lucide-react'
import { api } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { cn } from '../../lib/cn'
import { useToast } from '../../lib/toast'
import {
  approverText,
  PARAM_LABEL,
  paramFields,
  RISK,
  validateParams,
  type ApprovalRequest,
  type RequestInput,
  type SimEnvironment,
  type Workflow,
} from '../../lib/automation'
import type { TicketDetail } from '../../lib/types'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { Field, Input, Select, Textarea } from '../../components/ui/Field'
import { ErrorState, LoadingBlock } from '../../components/ui/States'

export function NewRequestPage() {
  const { can } = useAuth()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [params] = useSearchParams()
  const ticketId = params.get('ticket')
  const [selected, setSelected] = useState<string | null>(params.get('workflow'))
  const workflows = useQuery({ queryKey: ['automation', 'workflows'], queryFn: () => api.get<Workflow[]>('/automation/workflows') })
  const toggle = useMutation({
    mutationFn: (w: Workflow) => api.patch<Workflow>(`/automation/workflows/${w.id}`, { enabled: !w.enabled }),
    onSuccess: (w) => {
      toast.success(`${w.name} ${w.enabled ? 'enabled' : 'disabled'}.`)
      void queryClient.invalidateQueries({ queryKey: ['automation', 'workflows'] })
    },
    onError: toast.error,
  })

  if (workflows.isPending) return <LoadingBlock rows={6} />
  if (workflows.isError) return <ErrorState error={workflows.error} onRetry={() => void workflows.refetch()} />
  const current = workflows.data.find((w) => w.key === selected && w.enabled)

  return (
    <div className="grid gap-5 lg:grid-cols-[1fr_28rem]">
      <section aria-label="Workflow catalogue" className="grid content-start gap-3 md:grid-cols-2">
        {workflows.data.map((w) => (
          <Card
            key={w.key}
            className={cn('flex flex-col gap-2 rounded-panel p-4', selected === w.key && 'ring-2 ring-primary', !w.enabled && 'opacity-60')}
          >
            <div className="flex items-start justify-between gap-2">
              <h2 className="font-semibold">{w.name}</h2>
              <Badge tone={RISK[w.risk_level].tone}>{RISK[w.risk_level].label}</Badge>
            </div>
            <p className="flex-1 text-sm text-text-muted">{w.description}</p>
            <p className="text-xs text-text-subtle">{approverText(w)}</p>
            <div className="flex items-center justify-between gap-2">
              <Button size="sm" variant={selected === w.key ? 'primary' : 'secondary'} disabled={!w.enabled} onClick={() => setSelected(w.key)}>
                {w.enabled ? (selected === w.key ? 'Selected' : 'Choose') : 'Disabled'}
              </Button>
              {can('automation.configure') && (
                <button
                  className="text-xs text-text-muted hover:text-text hover:underline"
                  disabled={toggle.isPending}
                  onClick={() => toggle.mutate(w)}
                >
                  {w.enabled ? 'Disable workflow' : 'Enable workflow'}
                </button>
              )}
            </div>
          </Card>
        ))}
      </section>
      <div className="lg:sticky lg:top-4 lg:self-start">
        {current ? (
          <RequestForm key={current.key} workflow={current} ticketId={ticketId} />
        ) : (
          <Card className="rounded-panel text-sm text-text-muted">
            Choose a workflow. Only these predefined actions exist; there is no way to run an arbitrary command, for people or for the AI.
          </Card>
        )}
      </div>
    </div>
  )
}

function RequestForm({ workflow, ticketId }: { workflow: Workflow; ticketId: string | null }) {
  const toast = useToast()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const env = useQuery({ queryKey: ['automation', 'environment'], queryFn: () => api.get<SimEnvironment>('/automation/environment') })
  const ticket = useQuery({
    queryKey: ['ticket', ticketId],
    queryFn: () => api.get<TicketDetail>(`/tickets/${ticketId}`),
    enabled: !!ticketId,
  })
  const fields = paramFields(workflow.params_schema)
  const [values, setValues] = useState<Record<string, string>>({})
  const [justification, setJustification] = useState('')
  const [errors, setErrors] = useState<Record<string, string>>({})
  // One key per form instance, so a double click or a retry cannot create two requests.
  const idempotencyKey = useMemo(() => crypto.randomUUID(), [])
  const submit = useMutation({
    mutationFn: (body: RequestInput) => api.post<ApprovalRequest>('/automation/requests', body, { 'Idempotency-Key': idempotencyKey }),
    onSuccess: (req) => {
      void queryClient.invalidateQueries({ queryKey: ['automation'] })
      toast.success(req.status === 'pending' ? 'Request sent for approval.' : 'Check ran in the simulated environment.')
      void navigate(`/automation/requests/${req.id}`)
    },
    onError: toast.error,
  })

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const found = validateParams(workflow.params_schema, values)
    if (justification.trim().length < 5) found.justification = 'Explain why, in at least 5 characters.'
    setErrors(found)
    if (Object.keys(found).length) return
    const clean = Object.fromEntries(fields.filter((f) => values[f]?.trim()).map((f) => [f, values[f].trim()]))
    submit.mutate({ workflow_key: workflow.key, params: clean, justification: justification.trim(), ticket_id: ticketId })
  }
  const set = (name: string, value: string) => setValues((v) => ({ ...v, [name]: value, ...(name === 'host' ? { service: '' } : {}) }))
  const host = env.data?.hosts.find((h) => h.name === values.host)

  const control = (name: string, a11y: { id: string; 'aria-invalid': boolean; 'aria-describedby'?: string }) => {
    const prop = workflow.params_schema.properties[name]
    if (name === 'account_email')
      return (
        <Select {...a11y} value={values[name] ?? ''} onChange={(e) => set(name, e.target.value)}>
          <option value="">Choose an account…</option>
          {env.data?.accounts.map((a) => (
            <option key={a.email} value={a.email}>
              {a.display_name} ({a.email}){a.disabled ? ' - disabled' : a.locked ? ' - locked' : ''}
            </option>
          ))}
        </Select>
      )
    if (name === 'host')
      return (
        <Select {...a11y} value={values[name] ?? ''} onChange={(e) => set(name, e.target.value)}>
          <option value="">Choose a host…</option>
          {env.data?.hosts.map((h) => (
            <option key={h.name} value={h.name}>
              {h.name}
              {h.online ? '' : ' (offline)'}
            </option>
          ))}
        </Select>
      )
    if (name === 'service')
      return (
        <Select {...a11y} value={values[name] ?? ''} disabled={!host} onChange={(e) => set(name, e.target.value)}>
          <option value="">{host ? 'Choose a service…' : 'Choose a host first'}</option>
          {Object.entries(host?.services ?? {}).map(([s, st]) => (
            <option key={s} value={s}>
              {s} ({st})
            </option>
          ))}
        </Select>
      )
    if (name === 'printer')
      return (
        <Select {...a11y} value={values[name] ?? ''} onChange={(e) => set(name, e.target.value)}>
          <option value="">Choose a printer…</option>
          {env.data?.printers.map((p) => (
            <option key={p.name} value={p.name}>
              {p.name}, {p.location} ({p.queued_jobs} queued)
            </option>
          ))}
        </Select>
      )
    if (prop?.enum)
      return (
        <Select {...a11y} value={values[name] ?? ''} onChange={(e) => set(name, e.target.value)}>
          <option value="">Choose…</option>
          {prop.enum.map((v) => (
            <option key={v} value={v}>
              {v}
            </option>
          ))}
        </Select>
      )
    if (name === 'reason') return <Textarea {...a11y} rows={2} maxLength={prop?.maxLength} value={values[name] ?? ''} onChange={(e) => set(name, e.target.value)} />
    return <Input {...a11y} maxLength={prop?.maxLength} value={values[name] ?? ''} onChange={(e) => set(name, e.target.value)} />
  }

  return (
    <Card className="rounded-panel">
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <div className="flex items-center justify-between gap-2">
          <h2 className="font-semibold">{workflow.name}</h2>
          <Badge tone={RISK[workflow.risk_level].tone}>{RISK[workflow.risk_level].label}</Badge>
        </div>
        {workflow.risk_level === 'high' && (
          <p className="flex gap-2 rounded-card border border-danger/40 bg-danger/10 p-3 text-xs text-danger-soft">
            <ShieldAlert aria-hidden className="size-4 shrink-0" /> High-risk action. An automation administrator other than you must approve it.
          </p>
        )}
        {ticketId && (
          <p className="text-sm text-text-muted">
            Linked ticket:{' '}
            {ticket.data ? (
              <Link to={`/tickets/${ticketId}`} className="text-primary-soft hover:underline">
                {ticket.data.number} {ticket.data.title}
              </Link>
            ) : (
              'loading…'
            )}
          </p>
        )}
        {env.isError && <ErrorState error={env.error} onRetry={() => void env.refetch()} />}
        {fields.map((name) => (
          <Field key={name} label={PARAM_LABEL[name] ?? name} error={errors[name]} hint={workflow.params_schema.properties[name]?.description}>
            {(a11y) => control(name, a11y)}
          </Field>
        ))}
        <Field label="Why is this needed?" error={errors.justification} hint="The approver sees this. It is stored in the audit log.">
          {(a11y) => <Textarea {...a11y} rows={3} maxLength={2000} value={justification} onChange={(e) => setJustification(e.target.value)} />}
        </Field>
        <p className="text-xs text-text-muted">{approverText(workflow)} Runs against the simulated environment only.</p>
        <Button type="submit" className="w-full" disabled={submit.isPending}>
          {submit.isPending ? 'Submitting…' : workflow.requires_approval ? 'Submit for approval' : 'Run check'}
        </Button>
      </form>
    </Card>
  )
}
