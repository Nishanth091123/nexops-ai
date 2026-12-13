import { useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Archive, Lock, Pencil, Star } from 'lucide-react'
import { api, ApiError } from '../lib/api'
import { useAuth } from '../lib/auth'
import { dateTime } from '../lib/format'
import { useToast } from '../lib/toast'
import type { Article } from '../lib/ai'
import { cn } from '../lib/cn'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { Badge, HonestyLabel } from '../components/ui/Badge'
import { Dialog } from '../components/ui/Dialog'
import { EmptyState, ErrorState, LoadingBlock } from '../components/ui/States'
import { Markdown } from '../components/kb/Markdown'
import { DocumentStatus } from './KnowledgePage'

export function ArticlePage() {
  const { id = '' } = useParams()
  const { can } = useAuth()
  const navigate = useNavigate()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [archiving, setArchiving] = useState(false)
  const article = useQuery({
    queryKey: ['kb-article', id],
    queryFn: () => api.get<Article>(`/kb/articles/${id}`),
    refetchInterval: (query) => {
      const doc = query.state.data?.document
      return doc && (doc.status === 'uploaded' || doc.status === 'processing') ? 2000 : false
    },
  })
  const rate = useMutation({
    mutationFn: (rating: number) => api.put<void>(`/kb/articles/${id}/rating`, { rating }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['kb-article', id] })
      void queryClient.invalidateQueries({ queryKey: ['kb-articles'] })
      toast.success('Thanks for the feedback.')
    },
    onError: toast.error,
  })
  const archive = useMutation({
    mutationFn: () => api.delete<void>(`/kb/articles/${id}`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['kb-articles'] })
      toast.success('Article archived and removed from search.')
      void navigate('/kb')
    },
    onError: toast.error,
  })

  if (article.isLoading) return <LoadingBlock rows={8} />
  if (article.isError)
    return (
      <Card>
        {article.error instanceof ApiError && article.error.status === 404 ? (
          <EmptyState title="Article not found" action={<Button onClick={() => void navigate('/kb')}>Back to knowledge base</Button>}>
            It was archived, or it is only visible to IT staff.
          </EmptyState>
        ) : (
          <ErrorState error={article.error} onRetry={() => void article.refetch()} />
        )}
      </Card>
    )
  const a = article.data!
  const writer = can('kb.write')
  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <Button variant="ghost" size="sm" onClick={() => void navigate('/kb')}>
        <ArrowLeft className="size-4" /> Knowledge base
      </Button>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-2">
          <h1 className="text-2xl font-semibold">{a.title}</h1>
          <div className="flex flex-wrap gap-2">
            {a.category && <Badge>{a.category.name}</Badge>}
            {a.visibility === 'it_staff' && (
              <Badge tone="primary">
                <Lock className="size-3" /> IT staff only
              </Badge>
            )}
            {a.status === 'draft' && <Badge tone="warning">Draft: not searchable</Badge>}
            {a.is_synthetic && <HonestyLabel kind="synthetic" />}
          </div>
          <p className="text-xs text-text-muted">Updated {dateTime(a.updated_at)}</p>
        </div>
        {writer && (
          <div className="flex gap-2">
            {!a.document && (
              <Button variant="secondary" onClick={() => void navigate(`/kb/${a.id}/edit`)}>
                <Pencil className="size-4" /> Edit
              </Button>
            )}
            <Button variant="danger" onClick={() => setArchiving(true)}>
              <Archive className="size-4" /> Archive
            </Button>
          </div>
        )}
      </div>

      {a.document && (
        <Card className="rounded-panel">
          <p className="mb-2 text-sm font-medium">Source document: {a.document.filename}</p>
          <DocumentStatus doc={a.document} />
        </Card>
      )}

      <Card className="rounded-panel">
        {a.body ? (
          <Markdown source={a.body} />
        ) : (
          <p className="text-sm text-text-muted">
            {a.document?.status === 'ready'
              ? 'This article is the uploaded document. Its passages are searchable and the Copilot cites them with page numbers.'
              : 'The document text appears in search once indexing finishes.'}
          </p>
        )}
      </Card>

      <Card className="rounded-panel">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="font-medium">Was this article helpful?</p>
            <p className="text-xs text-text-muted">
              {a.average_rating !== null ? `Average rating ${a.average_rating.toFixed(1)} of 5.` : 'No ratings yet.'}
              {a.my_rating ? ` You rated it ${a.my_rating}.` : ''}
            </p>
          </div>
          <div className="flex gap-1" role="group" aria-label="Rate this article">
            {[1, 2, 3, 4, 5].map((n) => (
              <button
                key={n}
                aria-label={`Rate ${n} of 5`}
                aria-pressed={a.my_rating === n}
                disabled={rate.isPending}
                onClick={() => rate.mutate(n)}
                className="rounded-control p-1 hover:bg-surface-2"
              >
                <Star className={cn('size-6', a.my_rating && n <= a.my_rating ? 'fill-warning text-warning' : 'text-text-subtle')} />
              </button>
            ))}
          </div>
        </div>
      </Card>

      <Dialog
        open={archiving}
        onClose={() => setArchiving(false)}
        title="Archive article"
        footer={
          <>
            <Button variant="secondary" onClick={() => setArchiving(false)}>
              Cancel
            </Button>
            <Button variant="danger" disabled={archive.isPending} onClick={() => archive.mutate()}>
              {archive.isPending ? 'Archiving…' : 'Archive'}
            </Button>
          </>
        }
      >
        <p className="text-sm">“{a.title}” will be removed from the knowledge base, search and Copilot answers. The action is recorded in the audit log.</p>
      </Dialog>
    </div>
  )
}
