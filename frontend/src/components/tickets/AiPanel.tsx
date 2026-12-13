import { useState } from 'react'
import { Link } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Lightbulb, RefreshCw, Sparkles, X } from 'lucide-react'
import { api } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { relativeTime } from '../../lib/format'
import { useToast } from '../../lib/toast'
import { SOURCE_LABEL, triageAvailable, useAiStatus, VERIFICATION_TEXT, type SolutionSource, type Suggestion } from '../../lib/ai'
import type { AssignmentGroup, Category, Priority, Severity, TicketDetail } from '../../lib/types'
import { Button } from '../ui/Button'
import { Card } from '../ui/Card'
import { Badge, HonestyLabel } from '../ui/Badge'
import { Dialog } from '../ui/Dialog'
import { Field, Select, Textarea } from '../ui/Field'
import { ErrorState, LoadingBlock } from '../ui/States'

const STATUS_TONE = { pending: 'ai', accepted: 'success', applied: 'success', overridden: 'primary', rejected: 'neutral' } as const

/** AI suggestions for IT staff. Nothing here changes the ticket until a person decides. */
export function AiPanel({ ticket, onApplied }: { ticket: TicketDetail; onApplied: () => void }) {
  const { can } = useAuth()
  const toast = useToast()
  const queryClient = useQueryClient()
  const status = useAiStatus()
  const key = ['suggestions', ticket.id]
  const suggestions = useQuery({ queryKey: key, queryFn: () => api.get<Suggestion[]>(`/tickets/${ticket.id}/suggestions`) })
  const generate = useMutation({
    mutationFn: (kind: 'classification' | 'solution') => api.post<Suggestion>(`/tickets/${ticket.id}/suggestions/${kind}`),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: key }),
    onError: toast.error,
  })
  // Solutions need an LLM; triage also works with the trained classifier alone.
  const configured = status.data?.llm_configured ?? false
  const triage = triageAvailable(status.data)
  const canGenerate = can('ticket.update') && ticket.status !== 'closed'
  const latest = (kind: Suggestion['kind']) => suggestions.data?.find((s) => s.kind === kind)
  const classification = latest('classification')
  const solution = latest('solution')

  return (
    <Card className="space-y-4 rounded-panel">
      <div className="flex items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold">
          <Sparkles className="size-4 text-ai-soft" /> AI assistance
        </h2>
        {!configured && !triage && status.data && <HonestyLabel kind="not-configured" />}
      </div>
      {!configured && status.data && (
        <p className="text-xs text-text-muted">
          {triage
            ? 'No LLM is configured: triage comes from the trained text classifier only, and suggested solutions are off. '
            : 'AI triage and solutions need an AI provider or a trained classifier. '}
          An administrator can set up an LLM under Administration &gt; Integrations.
        </p>
      )}
      {suggestions.isLoading ? (
        <LoadingBlock rows={2} />
      ) : suggestions.isError ? (
        <ErrorState error={suggestions.error} onRetry={() => void suggestions.refetch()} />
      ) : (
        <>
          <section className="space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-medium">Triage</h3>
              {canGenerate && triage && classification?.status !== 'pending' && (
                <Button size="sm" variant="ghost" disabled={generate.isPending} onClick={() => generate.mutate('classification')}>
                  <RefreshCw className="size-3.5" /> {classification ? 'Re-run' : 'Suggest'}
                </Button>
              )}
            </div>
            {classification ? (
              <ClassificationView s={classification} ticket={ticket} canDecide={can('ai.override') && ticket.status !== 'closed'} onDecided={onApplied} />
            ) : (
              <p className="text-xs text-text-muted">{triage ? 'No triage suggestion yet.' : 'Not available.'}</p>
            )}
          </section>
          <section className="space-y-2 border-t border-border pt-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-medium">Suggested solution</h3>
              {canGenerate && configured && (
                <Button size="sm" variant="ai" disabled={generate.isPending} onClick={() => generate.mutate('solution')}>
                  <Lightbulb className="size-3.5" /> {generate.isPending && generate.variables === 'solution' ? 'Thinking…' : solution ? 'Regenerate' : 'Suggest steps'}
                </Button>
              )}
            </div>
            {solution ? (
              <SolutionView s={solution} canDecide={can('ai.override') && ticket.status !== 'closed'} />
            ) : (
              <p className="text-xs text-text-muted">Steps are drafted from knowledge articles and similar resolved tickets, with citations.</p>
            )}
          </section>
        </>
      )}
    </Card>
  )
}

function useDecide(s: Suggestion, onDone?: () => void) {
  const toast = useToast()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: object) => api.post<Suggestion>(`/suggestions/${s.id}/decision`, body),
    onSuccess: (out) => {
      void queryClient.invalidateQueries({ queryKey: ['suggestions'] })
      toast.success({ accepted: 'Suggestion applied.', overridden: 'Your corrections were applied.', rejected: 'Suggestion rejected.' }[out.status as string] ?? 'Saved.')
      onDone?.()
    },
    onError: toast.error,
  })
}

function Meta({ s }: { s: Suggestion }) {
  return (
    <p className="text-[11px] text-text-subtle">
      {SOURCE_LABEL[s.source]} · {s.model_version ?? 'AI'}
      {s.prompt_version ? ` · ${s.prompt_version}` : ''} · {relativeTime(s.created_at)}
    </p>
  )
}

function ClassificationView({ s, ticket, canDecide, onDecided }: { s: Suggestion; ticket: TicketDetail; canDecide: boolean; onDecided: () => void }) {
  const [overriding, setOverriding] = useState(false)
  const categories = useQuery({ queryKey: ['categories'], queryFn: () => api.get<Category[]>('/ticket-categories') })
  const groups = useQuery({ queryKey: ['groups'], queryFn: () => api.get<AssignmentGroup[]>('/assignment-groups') })
  const decide = useDecide(s, () => {
    setOverriding(false)
    onDecided()
  })
  const f = s.payload.fields ?? { category_id: null, subcategory_id: null, priority: null, severity: null, assignment_group_id: null }
  const cat = categories.data?.find((c) => c.id === f.category_id)
  const sub = cat?.subcategories.find((c) => c.id === f.subcategory_id)
  const group = groups.data?.find((g) => g.id === f.assignment_group_id)
  const rows: [string, string | null, string | null][] = [
    ['Category', cat ? `${cat.name}${sub ? ` / ${sub.name}` : ''}` : null, ticket.category ? `${ticket.category.name}${ticket.subcategory ? ` / ${ticket.subcategory.name}` : ''}` : null],
    ['Priority', f.priority, ticket.priority],
    ['Severity', f.severity, ticket.severity],
    ['Group', group?.name ?? null, ticket.assignment_group?.name ?? null],
  ]
  return (
    <div className="space-y-2 rounded-card border border-ai/30 bg-ai/5 p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <HonestyLabel kind="ai-suggestion" />
        <Badge tone={STATUS_TONE[s.status]}>{s.status}</Badge>
        {s.confidence !== null && <Badge>Confidence {Math.round(s.confidence * 100)}%</Badge>}
      </div>
      <dl className="space-y-1">
        {rows.map(([label, suggested, current]) => (
          <div key={label} className="flex justify-between gap-3">
            <dt className="text-text-muted">{label}</dt>
            <dd className="text-right">
              {suggested ?? <span className="text-text-subtle">no suggestion</span>}
              {suggested && current && suggested !== current && <span className="block text-[11px] text-text-subtle">now: {current}</span>}
            </dd>
          </div>
        ))}
      </dl>
      {s.reasons.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-4 text-xs text-text-muted">
          {s.reasons.map((r, i) => (
            <li key={i}>{r}</li>
          ))}
        </ul>
      )}
      <Meta s={s} />
      {canDecide && s.status === 'pending' && (
        <div className="flex flex-wrap gap-2 pt-1">
          <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate({ decision: 'accept' })}>
            <Check className="size-3.5" /> Accept
          </Button>
          <Button size="sm" variant="secondary" disabled={decide.isPending} onClick={() => setOverriding(true)}>
            Edit & apply
          </Button>
          <Button size="sm" variant="ghost" disabled={decide.isPending} onClick={() => decide.mutate({ decision: 'reject' })}>
            <X className="size-3.5" /> Reject
          </Button>
        </div>
      )}
      <OverrideDialog open={overriding} s={s} categories={categories.data ?? []} busy={decide.isPending} onClose={() => setOverriding(false)} onSave={(body) => decide.mutate(body)} />
    </div>
  )
}

function OverrideDialog({ open, s, categories, busy, onClose, onSave }: { open: boolean; s: Suggestion; categories: Category[]; busy: boolean; onClose: () => void; onSave: (b: object) => void }) {
  const f = s.payload.fields
  const [category, setCategory] = useState(f?.category_id ?? '')
  const [sub, setSub] = useState(f?.subcategory_id ?? '')
  const [priority, setPriority] = useState<string>(f?.priority ?? '')
  const [severity, setSeverity] = useState<string>(f?.severity ?? '')
  const [reason, setReason] = useState('')
  const subs = categories.find((c) => c.id === category)?.subcategories ?? []
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Correct the AI suggestion"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            disabled={busy}
            onClick={() =>
              onSave({
                decision: 'override',
                override: { category_id: category || null, subcategory_id: sub || null, priority: (priority || null) as Priority | null, severity: (severity || null) as Severity | null },
                reason: reason.trim() || null,
              })
            }
          >
            Apply my values
          </Button>
        </>
      }
    >
      <p className="text-sm text-text-muted">Your correction is applied to the ticket and stored as feedback for improving the model.</p>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Category">
          {(p) => (
            <Select {...p} value={category} onChange={(e) => { setCategory(e.target.value); setSub('') }}>
              <option value="">Keep current</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Subcategory">
          {(p) => (
            <Select {...p} value={sub} disabled={!subs.length} onChange={(e) => setSub(e.target.value)}>
              <option value="">—</option>
              {subs.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Priority">
          {(p) => (
            <Select {...p} value={priority} onChange={(e) => setPriority(e.target.value)}>
              <option value="">Keep current</option>
              {['P1', 'P2', 'P3', 'P4'].map((v) => (
                <option key={v}>{v}</option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Severity">
          {(p) => (
            <Select {...p} value={severity} onChange={(e) => setSeverity(e.target.value)}>
              <option value="">Keep current</option>
              {['critical', 'high', 'medium', 'low'].map((v) => (
                <option key={v}>{v}</option>
              ))}
            </Select>
          )}
        </Field>
      </div>
      <Field label="Why was the AI wrong? (optional)">
        {(p) => <Textarea {...p} rows={2} maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} />}
      </Field>
    </Dialog>
  )
}

function SolutionView({ s, canDecide }: { s: Suggestion; canDecide: boolean }) {
  const decide = useDecide(s)
  const sources = Array.isArray(s.payload.sources) ? (s.payload.sources as SolutionSource[]) : []
  const cited = (s.payload.cited ?? []).filter((n) => n >= 1 && n <= sources.length)
  const uncited = sources.map((_, i) => i + 1).filter((n) => !cited.includes(n))
  return (
    <div className="space-y-2 rounded-card border border-ai/30 bg-ai/5 p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <HonestyLabel kind="ai-suggestion" />
        {s.verification === 'verified' ? <Badge tone="success">Cites sources</Badge> : <HonestyLabel kind="not-verified" />}
        {s.status !== 'pending' && <Badge tone={STATUS_TONE[s.status]}>{s.status === 'accepted' ? 'marked useful' : s.status}</Badge>}
      </div>
      <p className="whitespace-pre-wrap">{s.payload.text}</p>
      <p className="text-xs text-text-muted">{VERIFICATION_TEXT[s.verification]}</p>
      {sources.length > 0 && (
        <>
          <SourceList sources={sources} numbers={cited} />
          {uncited.length > 0 && (
            <details className="text-xs text-text-muted">
              <summary className="cursor-pointer">{uncited.length} more retrieved source(s), not cited</summary>
              <SourceList sources={sources} numbers={uncited} />
            </details>
          )}
        </>
      )}
      <Meta s={s} />
      {canDecide && s.status === 'pending' && (
        <div className="flex gap-2 pt-1">
          <Button size="sm" variant="secondary" disabled={decide.isPending} onClick={() => decide.mutate({ decision: 'accept' })}>
            <Check className="size-3.5" /> Useful
          </Button>
          <Button size="sm" variant="ghost" disabled={decide.isPending} onClick={() => decide.mutate({ decision: 'reject' })}>
            <X className="size-3.5" /> Not useful
          </Button>
        </div>
      )}
    </div>
  )
}

function SourceList({ sources, numbers }: { sources: SolutionSource[]; numbers: number[] }) {
  return (
    <ol className="mt-1 space-y-1 text-xs">
      {numbers.map((n) => {
        const src = sources[n - 1]
        return (
          <li key={n}>
            [{n}]{' '}
            {src.type === 'kb' ? (
              <Link className="hover:underline" to={`/kb/${src.article_id}`}>
                Article: {src.title}
                {src.page ? `, page ${src.page}` : ''}
              </Link>
            ) : (
              <Link className="hover:underline" to={`/tickets/${src.ticket_id}`}>
                Resolved ticket: {src.title}
              </Link>
            )}
          </li>
        )
      })}
    </ol>
  )
}
