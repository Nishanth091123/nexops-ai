import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BookOpen, FileUp, Lock, Plus, Search, Star } from 'lucide-react'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { relativeTime } from '../lib/format'
import { useToast } from '../lib/toast'
import { SEARCH_MODE_LABEL, type Article, type KbDocument, type SearchResult } from '../lib/ai'
import type { CategoryRef, Page } from '../lib/types'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { Badge, HonestyLabel } from '../components/ui/Badge'
import { Dialog } from '../components/ui/Dialog'
import { Field, Input, Select } from '../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock, Spinner } from '../components/ui/States'

const KB_TYPES = '.pdf,.docx,.txt,.md'

export function KnowledgePage() {
  const { can } = useAuth()
  const [params, setParams] = useSearchParams()
  const q = params.get('q') ?? ''
  const category = params.get('category') ?? ''
  const [draft, setDraft] = useState(q)
  const [uploading, setUploading] = useState(false)
  const navigate = useNavigate()
  const writer = can('kb.write')

  const categories = useQuery({ queryKey: ['kb-categories'], queryFn: () => api.get<CategoryRef[]>('/kb/categories') })
  const articles = useInfiniteQuery({
    queryKey: ['kb-articles', category],
    queryFn: ({ pageParam }) => api.get<Page<Article>>('/kb/articles', { cursor: pageParam, limit: 24, category_id: category }),
    initialPageParam: '' as string,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled: !q,
  })
  const search = useQuery({
    queryKey: ['kb-search', q],
    queryFn: () => api.post<SearchResult>('/kb/search', { query: q, top_k: 10 }),
    enabled: q.length >= 2,
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const next = new URLSearchParams(params)
    if (draft.trim().length >= 2) next.set('q', draft.trim())
    else next.delete('q')
    setParams(next)
  }
  const setCategory = (id: string) => {
    const next = new URLSearchParams(params)
    if (id) next.set('category', id)
    else next.delete('category')
    next.delete('q')
    setDraft('')
    setParams(next)
  }

  const items = articles.data?.pages.flatMap((p) => p.items) ?? []
  return (
    <div className="mx-auto max-w-[1400px] space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">Knowledge base</h1>
          <p className="text-sm text-text-muted">How-to guides and fixes. The Copilot answers only from these articles.</p>
        </div>
        {writer && (
          <div className="flex gap-2">
            <Button variant="secondary" onClick={() => setUploading(true)}>
              <FileUp className="size-4" /> Upload document
            </Button>
            <Button onClick={() => void navigate('/kb/new')}>
              <Plus className="size-4" /> New article
            </Button>
          </div>
        )}
      </div>

      <Card className="rounded-panel">
        <form onSubmit={submit} className="flex flex-wrap gap-2" role="search">
          <div className="relative min-w-64 flex-1">
            <Search aria-hidden className="absolute top-2.5 left-3 size-4 text-text-subtle" />
            <Input aria-label="Search the knowledge base" className="pl-9" placeholder="Search, e.g. VPN keeps disconnecting" value={draft} onChange={(e) => setDraft(e.target.value)} />
          </div>
          <Select aria-label="Category" className="w-56" value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">All categories</option>
            {categories.data?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
          <Button type="submit">Search</Button>
        </form>
      </Card>

      {q ? (
        <Card className="rounded-panel">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-semibold">Results for “{q}”</h2>
            {search.data && <Badge tone={search.data.mode === 'hybrid' ? 'ai' : 'neutral'}>{SEARCH_MODE_LABEL[search.data.mode]}</Badge>}
          </div>
          {search.isLoading ? (
            <LoadingBlock rows={4} />
          ) : search.isError ? (
            <ErrorState error={search.error} onRetry={() => void search.refetch()} />
          ) : search.data?.results.length ? (
            <ul className="divide-y divide-border/60">
              {search.data.results.map((hit) => (
                <li key={hit.chunk_id} className="py-3">
                  <Link to={`/kb/${hit.article_id}`} className="font-medium hover:underline">
                    {hit.title}
                  </Link>
                  {hit.page && <span className="ml-2 text-xs text-text-muted">page {hit.page}</span>}
                  <p className="mt-1 text-sm text-text-muted">{hit.snippet}</p>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState title="No matching articles">Try other words, or raise a ticket and IT will help.</EmptyState>
          )}
        </Card>
      ) : articles.isLoading ? (
        <LoadingBlock rows={6} />
      ) : articles.isError ? (
        <Card>
          <ErrorState error={articles.error} onRetry={() => void articles.refetch()} />
        </Card>
      ) : items.length ? (
        <>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {items.map((a) => (
              <ArticleCard key={a.id} article={a} />
            ))}
          </div>
          {articles.hasNextPage && (
            <div className="flex justify-center">
              <Button variant="secondary" disabled={articles.isFetchingNextPage} onClick={() => void articles.fetchNextPage()}>
                {articles.isFetchingNextPage ? 'Loading…' : 'Load more'}
              </Button>
            </div>
          )}
        </>
      ) : (
        <Card>
          <EmptyState title="No articles yet" action={writer ? <Button onClick={() => void navigate('/kb/new')}>Write the first article</Button> : undefined}>
            {writer ? 'Write an article or upload a PDF, Word or text document.' : 'IT has not published any articles yet.'}
          </EmptyState>
        </Card>
      )}
      {uploading && <UploadDialog open categories={categories.data ?? []} onClose={() => setUploading(false)} />}
    </div>
  )
}

function ArticleCard({ article: a }: { article: Article }) {
  return (
    <Link to={`/kb/${a.id}`} className="group block">
      <Card className="h-full rounded-panel transition-colors group-hover:border-primary/50">
        <div className="flex items-start gap-3">
          <span className="grid size-9 shrink-0 place-items-center rounded-card bg-primary/15 text-primary-soft">
            <BookOpen className="size-4" />
          </span>
          <div className="min-w-0 space-y-2">
            <p className="font-medium group-hover:underline">{a.title}</p>
            <div className="flex flex-wrap gap-1.5">
              {a.category && <Badge>{a.category.name}</Badge>}
              {a.visibility === 'it_staff' && (
                <Badge tone="primary">
                  <Lock className="size-3" /> IT staff only
                </Badge>
              )}
              {a.status === 'draft' && <Badge tone="warning">Draft</Badge>}
              {a.document && <Badge>{a.document.filename}</Badge>}
              {a.is_synthetic && <HonestyLabel kind="synthetic" />}
            </div>
            <p className="flex items-center gap-3 text-xs text-text-muted">
              <span>Updated {relativeTime(a.updated_at)}</span>
              {a.average_rating !== null && (
                <span className="inline-flex items-center gap-1">
                  <Star className="size-3 fill-warning text-warning" /> {a.average_rating.toFixed(1)}
                </span>
              )}
            </p>
          </div>
        </div>
      </Card>
    </Link>
  )
}

export function DocumentStatus({ doc }: { doc: KbDocument }) {
  const tone = doc.status === 'ready' ? 'success' : doc.status === 'failed' ? 'danger' : 'primary'
  const label = { uploaded: 'Queued', processing: 'Indexing…', ready: 'Indexed', failed: 'Failed' }[doc.status]
  return (
    <div className="space-y-1 text-sm">
      <Badge tone={tone}>
        {(doc.status === 'uploaded' || doc.status === 'processing') && <Spinner className="size-3" label="Indexing" />}
        {label}
      </Badge>
      {doc.status === 'ready' && (
        <p className="text-xs text-text-muted">
          {doc.chunk_count} passages indexed{doc.embedding_model ? ` with ${doc.embedding_model}` : ' for keyword search'}.
          {doc.flagged_chunk_count > 0 && ` ${doc.flagged_chunk_count} flagged as possible prompt injection: searchable, but never sent to the AI.`}
        </p>
      )}
      {doc.status === 'failed' && <p className="text-xs text-danger-soft">{doc.error_message}</p>}
    </div>
  )
}

function UploadDialog({ open, categories, onClose }: { open: boolean; categories: CategoryRef[]; onClose: () => void }) {
  const toast = useToast()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [file, setFile] = useState<File | null>(null)
  const [title, setTitle] = useState('')
  const [category, setCategory] = useState('')
  const [visibility, setVisibility] = useState<'all' | 'it_staff'>('all')
  const [docId, setDocId] = useState<string | null>(null)
  const status = useQuery({
    queryKey: ['kb-document', docId],
    queryFn: () => api.get<KbDocument>(`/kb/documents/${docId}`),
    enabled: !!docId,
    refetchInterval: (query) => (query.state.data && ['ready', 'failed'].includes(query.state.data.status) ? false : 1500),
  })
  const upload = useMutation({
    mutationFn: () => {
      const form = new FormData()
      form.append('file', file!)
      if (title.trim()) form.append('title', title.trim())
      if (category) form.append('category_id', category)
      form.append('visibility', visibility)
      return api.upload<KbDocument>('/kb/documents', form)
    },
    onSuccess: (doc) => {
      setDocId(doc.id)
      void queryClient.invalidateQueries({ queryKey: ['kb-articles'] })
    },
    onError: toast.error,
  })
  const doc = status.data
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Upload a document"
      footer={
        doc ? (
          <>
            <Button variant="secondary" onClick={onClose}>
              Close
            </Button>
            <Button disabled={doc.status !== 'ready'} onClick={() => void navigate(`/kb/${doc.article_id}`)}>
              Open article
            </Button>
          </>
        ) : (
          <>
            <Button variant="secondary" onClick={onClose}>
              Cancel
            </Button>
            <Button disabled={!file || upload.isPending} onClick={() => upload.mutate()}>
              {upload.isPending ? 'Uploading…' : 'Upload and index'}
            </Button>
          </>
        )
      }
    >
      {doc ? (
        <div className="space-y-2">
          <p className="text-sm">
            <span className="font-medium">{doc.filename}</span>
          </p>
          <DocumentStatus doc={doc} />
          {(doc.status === 'uploaded' || doc.status === 'processing') && (
            <p className="text-xs text-text-muted">Indexing runs in the background. You can close this window; the article updates when it is ready.</p>
          )}
        </div>
      ) : (
        <>
          <Field label="File" hint="PDF, Word (.docx), .txt or .md, up to 20 MB. Scanned PDFs need OCR, which is not supported yet.">
            {(p) => <Input {...p} type="file" accept={KB_TYPES} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}
          </Field>
          <Field label="Title" hint="Optional. Defaults to the file name.">
            {(p) => <Input {...p} maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />}
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Category">
              {(p) => (
                <Select {...p} value={category} onChange={(e) => setCategory(e.target.value)}>
                  <option value="">None</option>
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="Visible to">
              {(p) => (
                <Select {...p} value={visibility} onChange={(e) => setVisibility(e.target.value as 'all' | 'it_staff')}>
                  <option value="all">Everyone</option>
                  <option value="it_staff">IT staff only</option>
                </Select>
              )}
            </Field>
          </div>
        </>
      )}
    </Dialog>
  )
}
