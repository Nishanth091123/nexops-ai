import { useState } from 'react'
import { useForm, useWatch } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useNavigate } from 'react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Paperclip } from 'lucide-react'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { errorMessage, useToast } from '../lib/toast'
import type { Category, TicketDetail } from '../lib/types'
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
            <Field label="Category" hint="Optional. AI suggestions arrive in a later stage.">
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
