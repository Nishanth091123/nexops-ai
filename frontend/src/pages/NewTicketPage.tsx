import { useEffect, useState } from 'react'
import { useForm, useWatch } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useNavigate, useSearchParams } from 'react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Paperclip, Sparkles } from 'lucide-react'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { errorMessage, useToast } from '../lib/toast'
import type { Category, TicketDetail } from '../lib/types'
import { triageAvailable, useAiStatus, type ClassificationSuggestion } from '../lib/ai'
import { Badge, HonestyLabel } from '../components/ui/Badge'
import { Spinner } from '../components/ui/States'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { Field, Input, Select, Textarea } from '../components/ui/Field'
import { FormError } from './AuthLayout'

const schema = z.object({
  title: z.string().trim().min(3, 'Give a short title (at least 3 characters).').max(200),
  description: z.string().trim().min(5, 'Describe the problem (at least 5 characters).').max(10000),
  category_id: z.string(),
  subcategory_id: z.string(),
  priority: z.string(),
})
type Values = z.infer<typeof schema>

export function NewTicketPage() {
  const { can } = useAuth()
  const staff = can('ticket.update')
  const navigate = useNavigate()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [files, setFiles] = useState<File[]>([])
  const [idemKey] = useState(() => crypto.randomUUID())
  const categories = useQuery({ queryKey: ['categories'], queryFn: () => api.get<Category[]>('/ticket-categories') })
  const { register, handleSubmit, control, setValue, formState } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { title: '', description: '', category_id: '', subcategory_id: '', priority: '' },
  })
  const categoryId = useWatch({ control, name: 'category_id' })
  const title = useWatch({ control, name: 'title' })
  const description = useWatch({ control, name: 'description' })
  const aiStatus = useAiStatus()
  // Opened from a service tile in the portal (?category_id=...): preselect that service.
  const [params] = useSearchParams()
  const preset = params.get('category_id')
  useEffect(() => {
    if (preset && categories.data?.some((c) => c.id === preset)) setValue('category_id', preset)
  }, [preset, categories.data, setValue])
  const [debounced, setDebounced] = useState({ title: '', description: '' })
  useEffect(() => {
    const id = setTimeout(() => setDebounced({ title: title.trim(), description: description.trim() }), 900)
    return () => clearTimeout(id)
  }, [title, description])
  const preview = useQuery({
    queryKey: ['classify-preview', debounced],
    queryFn: () => api.post<ClassificationSuggestion>('/ai/tickets/classify', debounced),
    enabled: triageAvailable(aiStatus.data) && debounced.title.length >= 3 && debounced.description.length >= 15,
    staleTime: Infinity,
    retry: false,
  })
  const applySuggestion = (s: ClassificationSuggestion) => {
    setValue('category_id', s.fields.category_id ?? '')
    setValue('subcategory_id', s.fields.subcategory_id ?? '')
    if (s.fields.priority && (staff || s.fields.priority !== 'P1')) setValue('priority', s.fields.priority)
    toast.success('AI suggestion copied into the form. Review it before creating the ticket.')
  }
  const subcategories = categories.data?.find((c) => c.id === categoryId)?.subcategories.filter((sc) => sc.is_active) ?? []

  const onSubmit = handleSubmit(async (v) => {
    setError(null)
    try {
      const ticket = await api.post<TicketDetail>(
        '/tickets',
        {
          title: v.title,
          description: v.description,
          category_id: v.category_id || null,
          subcategory_id: v.subcategory_id || null,
          priority: v.priority || null,
          source: 'portal',
        },
        { 'Idempotency-Key': idemKey },
      )
      const failed: string[] = []
      for (const file of files) {
        const form = new FormData()
        form.append('file', file)
        try {
          await api.upload(`/tickets/${ticket.id}/attachments`, form)
        } catch (err) {
          failed.push(`${file.name}: ${errorMessage(err)}`)
        }
      }
      void queryClient.invalidateQueries({ queryKey: ['tickets'] })
      if (failed.length) toast.failure(`Ticket created, but some files were not attached. ${failed.join(' ')}`)
      else toast.success(`Ticket ${ticket.number} created.`)
      void navigate(`/tickets/${ticket.id}`)
    } catch (err) {
      setError(errorMessage(err))
    }
  })

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <Button variant="ghost" size="sm" onClick={() => void navigate(-1)}>
        <ArrowLeft className="size-4" /> Back
      </Button>
      <div>
        <h1 className="text-2xl font-semibold">New ticket</h1>
        <p className="text-sm text-text-muted">Describe what is wrong. Include error messages, the device and when it started.</p>
      </div>
      <Card className="rounded-panel">
        <form onSubmit={onSubmit} className="space-y-5" noValidate>
          <FormError message={error} />
          <Field label="Title" error={formState.errors.title?.message}>
            {(p) => <Input {...p} placeholder="e.g. Laptop very slow after update" {...register('title')} />}
          </Field>
          <Field label="Description" error={formState.errors.description?.message}>
            {(p) => <Textarea {...p} rows={6} placeholder="What happened, what you tried, and how it affects your work." {...register('description')} />}
          </Field>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Category" hint="Not sure? Leave it empty. NexOps AI reads your description and sends it to the right team.">
              {(p) => (
                <Select {...p} {...register('category_id', { onChange: () => setValue('subcategory_id', '') })}>
                  <option value="">Not sure</option>
                  {categories.data?.filter((c) => c.is_active).map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="Subcategory">
              {(p) => (
                <Select {...p} disabled={!subcategories.length} {...register('subcategory_id')}>
                  <option value="">—</option>
                  {subcategories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="Priority" hint={staff ? undefined : 'IT can raise it to P1 if needed.'}>
              {(p) => (
                <Select {...p} {...register('priority')}>
                  <option value="">Default (P3)</option>
                  {staff && <option value="P1">P1 Critical</option>}
                  <option value="P2">P2 High</option>
                  <option value="P3">P3 Medium</option>
                  <option value="P4">P4 Low</option>
                </Select>
              )}
            </Field>
          </div>
          {triageAvailable(aiStatus.data) && <PreviewCard query={preview} categories={categories.data ?? []} onApply={applySuggestion} />}
          <Field label="Attachments" hint="Optional. PNG, JPEG, PDF, TXT, LOG, DOCX, XLSX or ZIP, up to 20 MB each.">
            {(p) => (
              <label className="flex cursor-pointer items-center gap-2 rounded-control border border-dashed border-border px-3 py-3 text-sm text-text-muted hover:border-primary">
                <Paperclip className="size-4" />
                <span>{files.length ? files.map((f) => f.name).join(', ') : 'Choose files'}</span>
                <input
                  {...p}
                  type="file"
                  multiple
                  className="sr-only"
                  accept=".png,.jpg,.jpeg,.pdf,.txt,.log,.docx,.xlsx,.zip"
                  onChange={(e) => setFiles(Array.from(e.target.files ?? []))}
                />
              </label>
            )}
          </Field>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={() => void navigate('/tickets')}>
              Cancel
            </Button>
            <Button type="submit" disabled={formState.isSubmitting}>
              {formState.isSubmitting ? 'Creating…' : 'Create ticket'}
            </Button>
          </div>
        </form>
      </Card>
    </div>
  )
}

function PreviewCard({ query, categories, onApply }: { query: { data?: ClassificationSuggestion; isFetching: boolean; isError: boolean; error: unknown }; categories: Category[]; onApply: (s: ClassificationSuggestion) => void }) {
  const s = query.data
  if (!s && !query.isFetching && !query.isError) {
    return <p className="flex items-center gap-2 text-xs text-text-muted"><Sparkles className="size-3.5 text-ai-soft" /> Describe the problem and AI will suggest a category and priority.</p>
  }
  const cat = categories.find((c) => c.id === s?.fields.category_id)
  const sub = cat?.subcategories.find((c) => c.id === s?.fields.subcategory_id)
  return (
    <div className="space-y-2 rounded-card border border-ai/30 bg-ai/5 p-3 text-sm" aria-live="polite">
      <div className="flex flex-wrap items-center gap-2">
        <HonestyLabel kind="ai-suggestion" />
        {query.isFetching && <Spinner className="size-3.5" label="Analysing" />}
        {s && <Badge>Confidence {Math.round(s.confidence * 100)}%</Badge>}
      </div>
      {query.isError ? (
        <p className="text-xs text-text-muted">AI suggestion unavailable right now ({errorMessage(query.error)}). You can still create the ticket.</p>
      ) : s ? (
        <>
          <p>
            {cat ? `${cat.name}${sub ? ` / ${sub.name}` : ''}` : 'No category match'}
            {s.fields.priority && ` · ${s.fields.priority}`}
            {s.fields.severity && ` · ${s.fields.severity} severity`}
          </p>
          <ul className="list-disc pl-4 text-xs text-text-muted">
            {s.reasons.map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
          {s.duplicates.length > 0 && (
            <div className="text-xs">
              <p className="font-medium">Possibly the same issue:</p>
              <ul className="mt-1 space-y-0.5">
                {s.duplicates.map((d) => (
                  <li key={d.ticket.id}>
                    <a className="hover:underline" href={`/tickets/${d.ticket.id}`} target="_blank" rel="noreferrer">
                      <span className="font-mono text-text-muted">{d.ticket.number}</span> {d.ticket.title}
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <Button size="sm" variant="ai" onClick={() => onApply(s)}>
            Use these values
          </Button>
        </>
      ) : null}
    </div>
  )
}
