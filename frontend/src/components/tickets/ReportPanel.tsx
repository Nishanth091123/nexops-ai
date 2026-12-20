import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Sparkles } from 'lucide-react'
import { api, ApiError } from '../../lib/api'
import { dateTime } from '../../lib/format'
import { useToast } from '../../lib/toast'
import type { TicketDetail } from '../../lib/types'
import type { ReportDraft, ResolutionReport } from '../../lib/work'
import { Button } from '../ui/Button'
import { HonestyLabel } from '../ui/Badge'
import { Field, Input, Textarea } from '../ui/Field'
import { ErrorState, LoadingBlock } from '../ui/States'

interface Form { summary: string; root_cause: string; fix: string; parts_used: string; minutes: string }
const EMPTY: Form = { summary: '', root_cause: '', fix: '', parts_used: '', minutes: '' }

/** Management report: issue, root cause, fix, parts and time, written by the engineer for managers. */
export function ReportPanel({ ticket }: { ticket: TicketDetail }) {
  const toast = useToast()
  const queryClient = useQueryClient()
  const key = ['report', ticket.id]
  const report = useQuery({ queryKey: key, queryFn: () => api.get<ResolutionReport | null>(`/tickets/${ticket.id}/report`) })
  if (report.isLoading) return <LoadingBlock rows={4} />
  if (report.isError) return <ErrorState error={report.error} onRetry={() => void report.refetch()} />
  const r = report.data
  const initial: Form = r
    ? { summary: r.summary, root_cause: r.root_cause ?? '', fix: r.fix, parts_used: r.parts_used ?? '', minutes: r.time_spent_minutes?.toString() ?? '' }
    : { ...EMPTY, fix: ticket.resolution_notes ?? '' }
  return <ReportForm key={r?.updated_at ?? 'new'} ticket={ticket} initial={initial} saved={r} onSaved={(x) => { queryClient.setQueryData(key, x); void queryClient.invalidateQueries({ queryKey: ['reports'] }); toast.success('Report saved for management.') }} />
}

function ReportForm({ ticket, initial, saved, onSaved }: { ticket: TicketDetail; initial: Form; saved: ResolutionReport | null | undefined; onSaved: (r: ResolutionReport) => void }) {
  const toast = useToast()
  const [form, setForm] = useState<Form>(initial)
  const [drafted, setDrafted] = useState(false)
  const [notConfigured, setNotConfigured] = useState(false)
  const save = useMutation({
    mutationFn: () =>
      api.put<ResolutionReport>(`/tickets/${ticket.id}/report`, {
        summary: form.summary.trim(),
        root_cause: form.root_cause.trim() || null,
        fix: form.fix.trim(),
        parts_used: form.parts_used.trim() || null,
        time_spent_minutes: form.minutes ? Number(form.minutes) : null,
      }),
    onSuccess: (r) => {
      setDrafted(false)
      onSaved(r)
    },
    onError: toast.error,
  })
  const draft = useMutation({
    mutationFn: () => api.post<ReportDraft>(`/tickets/${ticket.id}/report/draft`),
    onSuccess: (d) => {
      setForm((f) => ({ ...f, summary: d.summary, root_cause: d.root_cause, fix: d.fix, parts_used: d.parts_used }))
      setDrafted(true)
    },
    onError: (err) => {
      if (err instanceof ApiError && err.code === 'ai_not_configured') setNotConfigured(true)
      else toast.error(err)
    },
  })
  const valid = form.summary.trim().length >= 5 && form.fix.trim().length >= 5
  const set = (k: keyof Form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value })
  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault()
        if (valid) save.mutate()
      }}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-text-muted">
          {saved ? `Last saved ${dateTime(saved.updated_at)} by ${saved.author?.full_name ?? '—'}.` : 'Fill this in when you resolve the ticket. Managers read it in Reports.'}
        </p>
        <Button variant="ai" size="sm" disabled={draft.isPending} onClick={() => draft.mutate()}>
          <Sparkles className="size-4" /> {draft.isPending ? 'Drafting…' : 'AI draft'}
        </Button>
      </div>
      {notConfigured && (
        <div className="flex flex-wrap items-center gap-2 rounded-card border border-border bg-surface-2/50 p-3 text-sm">
          <HonestyLabel kind="not-configured" />
          AI drafting needs a Gemini API key (added at deployment). Write the report yourself for now.
        </div>
      )}
      {drafted && (
        <div className="flex flex-wrap items-center gap-2 rounded-card border border-ai/40 bg-ai/5 p-3 text-sm" data-testid="ai-draft-notice">
          <HonestyLabel kind="ai-suggestion" /> AI draft from this ticket's conversation. Check every line before saving; nothing is saved until you press Save.
        </div>
      )}
      <Field label="Issue summary">{(p) => <Textarea {...p} rows={2} maxLength={4000} value={form.summary} onChange={set('summary')} />}</Field>
      <Field label="Root cause">{(p) => <Textarea {...p} rows={2} maxLength={4000} value={form.root_cause} onChange={set('root_cause')} />}</Field>
      <Field label="Fix applied">{(p) => <Textarea {...p} rows={3} maxLength={4000} value={form.fix} onChange={set('fix')} />}</Field>
      <div className="grid gap-3 sm:grid-cols-[1fr_10rem]">
        <Field label="Parts used">{(p) => <Input {...p} maxLength={2000} value={form.parts_used} onChange={set('parts_used')} placeholder="e.g. 1 x charger" />}</Field>
        <Field label="Time spent (minutes)">{(p) => <Input {...p} type="number" min={0} value={form.minutes} onChange={set('minutes')} />}</Field>
      </div>
      <div className="flex justify-end">
        <Button type="submit" disabled={!valid || save.isPending}>
          Save report
        </Button>
      </div>
    </form>
  )
}
