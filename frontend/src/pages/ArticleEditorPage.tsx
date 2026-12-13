import { useEffect, useState } from 'react'
import { useForm, useWatch } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { useNavigate, useParams } from 'react-router'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { api } from '../lib/api'
import { errorMessage, useToast } from '../lib/toast'
import type { Article } from '../lib/ai'
import type { CategoryRef } from '../lib/types'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { Field, Input, Select, Textarea } from '../components/ui/Field'
import { LoadingBlock } from '../components/ui/States'
import { Markdown } from '../components/kb/Markdown'
import { FormError } from './AuthLayout'

const schema = z.object({
  title: z.string().trim().min(3, 'At least 3 characters.').max(200),
  body: z.string().trim().min(10, 'Write at least a sentence (10 characters).').max(100000),
  category_id: z.string(),
  status: z.enum(['draft', 'published']),
  visibility: z.enum(['all', 'it_staff']),
})
type Values = z.infer<typeof schema>

export function ArticleEditorPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [preview, setPreview] = useState(false)
  const categories = useQuery({ queryKey: ['kb-categories'], queryFn: () => api.get<CategoryRef[]>('/kb/categories') })
  const existing = useQuery({ queryKey: ['kb-article', id], queryFn: () => api.get<Article>(`/kb/articles/${id}`), enabled: !!id })
  const { register, handleSubmit, reset, control, formState } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { title: '', body: '', category_id: '', status: 'published', visibility: 'all' },
  })
  const bodyText = useWatch({ control, name: 'body' })
  useEffect(() => {
    const a = existing.data
    if (a) reset({ title: a.title, body: a.body ?? '', category_id: a.category?.id ?? '', status: a.status === 'draft' ? 'draft' : 'published', visibility: a.visibility })
  }, [existing.data, reset])

  const onSubmit = handleSubmit(async (v) => {
    setError(null)
    const body = { ...v, category_id: v.category_id || null }
    try {
      const saved = id ? await api.patch<Article>(`/kb/articles/${id}`, body) : await api.post<Article>('/kb/articles', body)
      void queryClient.invalidateQueries({ queryKey: ['kb-articles'] })
      queryClient.setQueryData(['kb-article', saved.id], saved)
      toast.success(saved.status === 'published' ? 'Saved and indexed for search.' : 'Draft saved.')
      void navigate(`/kb/${saved.id}`)
    } catch (err) {
      setError(errorMessage(err))
    }
  })

  if (id && existing.isLoading) return <LoadingBlock rows={8} />
  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <Button variant="ghost" size="sm" onClick={() => void navigate(id ? `/kb/${id}` : '/kb')}>
        <ArrowLeft className="size-4" /> Back
      </Button>
      <h1 className="text-2xl font-semibold">{id ? 'Edit article' : 'New article'}</h1>
      <Card className="rounded-panel">
        <form onSubmit={onSubmit} className="space-y-5" noValidate>
          <FormError message={error ?? (existing.isError ? errorMessage(existing.error) : null)} />
          <Field label="Title" error={formState.errors.title?.message}>
            {(p) => <Input {...p} placeholder="e.g. Printer shows offline" {...register('title')} />}
          </Field>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Category">
              {(p) => (
                <Select {...p} {...register('category_id')}>
                  <option value="">None</option>
                  {categories.data?.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="Visible to">
              {(p) => (
                <Select {...p} {...register('visibility')}>
                  <option value="all">Everyone</option>
                  <option value="it_staff">IT staff only</option>
                </Select>
              )}
            </Field>
            <Field label="Status" hint="Drafts are not searchable.">
              {(p) => (
                <Select {...p} {...register('status')}>
                  <option value="published">Published</option>
                  <option value="draft">Draft</option>
                </Select>
              )}
            </Field>
          </div>
          <Field
            label="Body"
            error={formState.errors.body?.message}
            hint="Markdown: # headings, 1. numbered steps, - bullets, **bold**. Headings become citation anchors in Copilot answers."
          >
            {(p) => (preview ? <div className="min-h-48 rounded-control border border-border p-4"><Markdown source={bodyText} /></div> : <Textarea {...p} rows={16} className="font-mono" {...register('body')} />)}
          </Field>
          <div className="flex flex-wrap justify-between gap-2">
            <Button variant="ghost" onClick={() => setPreview((v) => !v)}>
              {preview ? 'Back to editing' : 'Preview'}
            </Button>
            <div className="flex gap-2">
              <Button variant="secondary" onClick={() => void navigate(id ? `/kb/${id}` : '/kb')}>
                Cancel
              </Button>
              <Button type="submit" disabled={formState.isSubmitting}>
                {formState.isSubmitting ? 'Saving…' : 'Save'}
              </Button>
            </div>
          </div>
        </form>
      </Card>
    </div>
  )
}
