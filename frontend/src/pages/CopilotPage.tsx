import { useEffect, useRef, useState, type Dispatch, type FormEvent, type SetStateAction } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bot, MessageSquarePlus, Search, Send, ThumbsDown, ThumbsUp, TicketPlus, UserRound } from 'lucide-react'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { relativeTime } from '../lib/format'
import { errorMessage, useToast } from '../lib/toast'
import { cn } from '../lib/cn'
import {
  splitCitations,
  streamCopilot,
  useAiStatus,
  VERIFICATION_TEXT,
  type Citation,
  type Conversation,
  type ConversationDetail,
  type Message,
} from '../lib/ai'
import type { TicketDetail } from '../lib/types'
import type { ActionProposal } from '../lib/automation'
import { ProposalCard } from '../components/automation/ProposalCard'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { Badge, HonestyLabel } from '../components/ui/Badge'
import { Textarea } from '../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock, Spinner } from '../components/ui/States'

interface Pending { question: string; steps: string[]; text: string; citations: Citation[]; error: string | null }

const EXAMPLES = ['My VPN disconnects every few minutes', 'How do I reset my password?', 'Outlook is not syncing', 'I clicked a suspicious link in an email']

export function CopilotPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const status = useAiStatus()
  const conversations = useQuery({ queryKey: ['copilot-conversations'], queryFn: () => api.get<Conversation[]>('/copilot/conversations') })
  const startNew = () => void navigate('/copilot')
  // Action proposals arrive in the stream and are kept for this visit only (here, so they survive
  // the switch from "new" to the saved conversation). Each is tied to its answer; none runs by itself.
  const [proposals, setProposals] = useState<Record<string, ActionProposal>>({})

  if (status.data && !status.data.llm_configured) return <NotConfigured />
  return (
    <div className="mx-auto grid max-w-[1400px] gap-5 lg:grid-cols-[18rem_1fr]">
      <Card className="h-fit rounded-panel">
        <Button className="w-full" onClick={startNew}>
          <MessageSquarePlus className="size-4" /> New conversation
        </Button>
        <h2 className="mt-4 mb-2 text-xs font-semibold tracking-wide text-text-muted uppercase">Recent</h2>
        {conversations.isLoading ? (
          <LoadingBlock rows={3} />
        ) : conversations.data?.length ? (
          <ul className="space-y-1">
            {conversations.data.map((c) => (
              <li key={c.id}>
                <Link
                  to={`/copilot/${c.id}`}
                  className={cn('block rounded-control px-3 py-2 text-sm hover:bg-surface-2', c.id === id && 'bg-surface-2 ring-1 ring-primary/30')}
                >
                  <span className="block truncate">{c.title ?? 'New conversation'}</span>
                  <span className="text-xs text-text-muted">{relativeTime(c.updated_at)}</span>
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-text-muted">No conversations yet.</p>
        )}
      </Card>
      <Chat key={id ?? 'new'} conversationId={id ?? null} proposals={proposals} setProposals={setProposals} onCreated={(cid) => { void queryClient.invalidateQueries({ queryKey: ['copilot-conversations'] }); void navigate(`/copilot/${cid}`, { replace: true }) }} />
    </div>
  )
}

function NotConfigured() {
  const [q, setQ] = useState('')
  const navigate = useNavigate()
  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <h1 className="text-2xl font-semibold">AI Copilot</h1>
      <Card className="space-y-4 rounded-panel">
        <div className="flex items-center gap-2">
          <HonestyLabel kind="not-configured" />
          <p className="font-medium">The Copilot needs an AI provider.</p>
        </div>
        <p className="text-sm text-text-muted">
          An administrator has to add a Gemini API key (or a fallback model) in the server settings. Until then the Copilot is switched off instead of
          giving made-up answers. You can still search the knowledge base or raise a ticket.
        </p>
        <form
          role="search"
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            if (q.trim().length >= 2) void navigate(`/kb?q=${encodeURIComponent(q.trim())}`)
          }}
        >
          <input aria-label="Search the knowledge base" className="flex-1 rounded-control border border-border bg-bg/60 px-3 py-2 text-sm" placeholder="Search the knowledge base" value={q} onChange={(e) => setQ(e.target.value)} />
          <Button type="submit">
            <Search className="size-4" /> Search
          </Button>
        </form>
        <Button variant="secondary" onClick={() => void navigate('/tickets/new')}>
          <TicketPlus className="size-4" /> Raise a ticket
        </Button>
      </Card>
    </div>
  )
}

function Chat({
  conversationId,
  onCreated,
  proposals,
  setProposals,
}: {
  conversationId: string | null
  onCreated: (id: string) => void
  proposals: Record<string, ActionProposal>
  setProposals: Dispatch<SetStateAction<Record<string, ActionProposal>>>
}) {
  const { can } = useAuth()
  const toast = useToast()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState<Pending | null>(null)
  const bottom = useRef<HTMLDivElement>(null)
  const abort = useRef<AbortController | null>(null)
  const detail = useQuery({
    queryKey: ['copilot-conversation', conversationId],
    queryFn: () => api.get<ConversationDetail>(`/copilot/conversations/${conversationId}`),
    enabled: !!conversationId,
  })
  useEffect(() => () => abort.current?.abort(), [])
  useEffect(() => {
    // Braces matter: newer browsers return a Promise here, which React would treat as a cleanup.
    void bottom.current?.scrollIntoView?.({ block: 'end' })
  }, [pending?.text, detail.data?.messages.length])

  const createTicket = useMutation({
    mutationFn: () => api.post<TicketDetail>(`/copilot/conversations/${conversationId}/create-ticket`),
    onSuccess: (t) => {
      toast.success(`Ticket ${t.number} created from this conversation.`)
      void queryClient.invalidateQueries({ queryKey: ['tickets'] })
      void navigate(`/tickets/${t.id}`)
    },
    onError: toast.error,
  })

  const ask = async (question: string) => {
    const content = question.trim()
    if (!content || pending) return
    setDraft('')
    setPending({ question: content, steps: [], text: '', citations: [], error: null })
    let cid = conversationId
    try {
      if (!cid) cid = (await api.post<Conversation>('/copilot/conversations', {})).id
      abort.current = new AbortController()
      await streamCopilot(
        cid,
        content,
        ({ event, data }) => {
          if (event === 'action_proposal') {
            const proposal = data as unknown as ActionProposal
            setProposals((all) => ({ ...all, [proposal.message_id]: proposal }))
            return
          }
          setPending((p) => {
            if (!p) return p
            if (event === 'step') return { ...p, steps: [...p.steps, String(data.label)] }
            if (event === 'token') return { ...p, text: p.text + String(data.text) }
            if (event === 'citation') return { ...p, citations: [...p.citations, data as unknown as Citation] }
            if (event === 'error') return { ...p, error: String(data.message) }
            return p
          })
        },
        abort.current.signal,
      )
      await queryClient.invalidateQueries({ queryKey: ['copilot-conversation', cid] })
      setPending((p) => (p?.error ? p : null))
      if (!conversationId) onCreated(cid)
    } catch (err) {
      setPending((p) => (p ? { ...p, error: errorMessage(err) } : p))
    }
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void ask(draft)
  }
  const messages = detail.data?.messages ?? []
  const hasAnswer = messages.some((m) => m.role === 'assistant')

  return (
    <Card className="flex min-h-[70vh] flex-col rounded-panel p-0">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3">
        <div className="flex items-center gap-2">
          <Bot className="size-5 text-ai-soft" />
          <h1 className="font-semibold">{detail.data?.title ?? 'AI Copilot'}</h1>
        </div>
        {conversationId && hasAnswer && can('ticket.create') && (
          <Button variant="secondary" size="sm" disabled={createTicket.isPending} onClick={() => createTicket.mutate()}>
            <TicketPlus className="size-4" /> {createTicket.isPending ? 'Creating…' : 'Still stuck? Create a ticket'}
          </Button>
        )}
      </div>
      <div className="flex-1 space-y-5 overflow-y-auto px-5 py-5" aria-live="polite">
        {detail.isLoading ? (
          <LoadingBlock rows={4} />
        ) : detail.isError ? (
          <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />
        ) : !messages.length && !pending ? (
          <EmptyState title="Ask about an IT problem">
            Answers come only from the knowledge base, with sources you can open. If nothing matches, the Copilot says so instead of guessing.
            <span className="mt-3 flex flex-wrap justify-center gap-2">
              {EXAMPLES.map((ex) => (
                <button key={ex} onClick={() => void ask(ex)} className="rounded-full border border-border px-3 py-1 text-xs text-text hover:border-primary">
                  {ex}
                </button>
              ))}
            </span>
          </EmptyState>
        ) : (
          messages.map((m) => (
            <MessageView
              key={m.id}
              message={m}
              conversationId={conversationId!}
              proposal={proposals[m.id]}
              onDismiss={() => setProposals(({ [m.id]: _gone, ...rest }) => rest)}
            />
          ))
        )}
        {pending && (
          <>
            <UserBubble text={pending.question} />
            <div className="flex gap-3">
              <Avatar ai />
              <div className="min-w-0 flex-1 space-y-2">
                <ul className="space-y-1 text-xs text-text-muted">
                  {pending.steps.map((s, i) => (
                    <li key={i} className="flex items-center gap-2">
                      {i === pending.steps.length - 1 && !pending.text && !pending.error ? <Spinner className="size-3" /> : <span className="size-1.5 rounded-full bg-ai" />}
                      {s}
                    </li>
                  ))}
                  {!pending.steps.length && !pending.error && (
                    <li className="flex items-center gap-2">
                      <Spinner className="size-3" /> Starting…
                    </li>
                  )}
                </ul>
                {pending.text && <AnswerText text={pending.text} citations={[]} />}
                {pending.error && (
                  <p role="alert" className="text-sm text-danger-soft">
                    {pending.error}
                  </p>
                )}
              </div>
            </div>
          </>
        )}
        <div ref={bottom} />
      </div>
      <form onSubmit={submit} className="flex gap-2 border-t border-border p-4">
        <Textarea
          aria-label="Your question"
          rows={2}
          maxLength={4000}
          placeholder="Describe the problem, e.g. Outlook shows Disconnected since this morning"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              void ask(draft)
            }
          }}
        />
        <Button type="submit" variant="ai" className="h-auto" disabled={!draft.trim() || !!(pending && !pending.error)}>
          <Send className="size-4" /> Ask
        </Button>
      </form>
    </Card>
  )
}

function Avatar({ ai = false }: { ai?: boolean }) {
  return (
    <span aria-hidden className={cn('grid size-8 shrink-0 place-items-center rounded-full', ai ? 'bg-ai/20 text-ai-soft' : 'bg-primary/20 text-primary-soft')}>
      {ai ? <Bot className="size-4" /> : <UserRound className="size-4" />}
    </span>
  )
}

function UserBubble({ text }: { text: string }) {
  return (
    <div className="flex flex-row-reverse gap-3">
      <Avatar />
      <p className="max-w-[80%] rounded-card bg-primary/15 px-4 py-2 text-sm whitespace-pre-wrap">{text}</p>
    </div>
  )
}

function AnswerText({ text, citations }: { text: string; citations: Citation[] }) {
  return (
    <p className="text-sm leading-relaxed whitespace-pre-wrap">
      {splitCitations(text).map((part, i) => {
        if (typeof part === 'string') return part
        const c = citations[part - 1]
        return c ? (
          <Link key={i} to={`/kb/${c.article_id}`} title={c.title} className="mx-0.5 rounded bg-ai/20 px-1 text-xs font-semibold text-ai-soft hover:bg-ai/30">
            {part}
          </Link>
        ) : (
          <span key={i} className="mx-0.5 rounded bg-surface-2 px-1 text-xs text-text-muted">
            {part}
          </span>
        )
      })}
    </p>
  )
}

function MessageView({
  message: m,
  conversationId,
  proposal,
  onDismiss,
}: {
  message: Message
  conversationId: string
  proposal?: ActionProposal
  onDismiss: () => void
}) {
  const toast = useToast()
  const queryClient = useQueryClient()
  const feedback = useMutation({
    mutationFn: (value: 1 | -1) => api.post<void>(`/copilot/messages/${m.id}/feedback`, { value }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ['copilot-conversation', conversationId] }),
    onError: toast.error,
  })
  if (m.role === 'user') return <UserBubble text={m.content} />
  return (
    <div className="flex gap-3">
      <Avatar ai />
      <div className="min-w-0 flex-1 space-y-3">
        <div className="flex flex-wrap gap-2">
          <HonestyLabel kind="ai-suggestion" />
          {m.verification === 'verified' && (
            <Badge tone="success">
              <span title={VERIFICATION_TEXT.verified}>Cites sources</span>
            </Badge>
          )}
          {m.verification === 'not_verified' && <HonestyLabel kind="not-verified" />}
        </div>
        <AnswerText text={m.content} citations={m.citations} />
        {m.verification !== 'not_applicable' && <p className="text-xs text-text-muted">{VERIFICATION_TEXT[m.verification]}</p>}
        {m.citations.length > 0 && (
          <ol className="space-y-2">
            {m.citations.map((c, i) => (
              <li key={c.chunk_id} className="rounded-card border border-border bg-surface-2/50 p-3 text-sm">
                <Link to={`/kb/${c.article_id}`} className="font-medium hover:underline">
                  [{i + 1}] {c.title}
                  {c.page ? `, page ${c.page}` : ''}
                </Link>
                <p className="mt-1 line-clamp-2 text-xs text-text-muted">{c.snippet}</p>
              </li>
            ))}
          </ol>
        )}
        {proposal && <ProposalCard proposal={proposal} onDismiss={onDismiss} />}
        <div className="flex items-center gap-1 text-xs text-text-muted">
          <span className="mr-1">Helpful?</span>
          <button aria-label="Helpful" aria-pressed={m.feedback === 1} disabled={feedback.isPending} onClick={() => feedback.mutate(1)} className="rounded-control p-1 hover:bg-surface-2">
            <ThumbsUp className={cn('size-4', m.feedback === 1 && 'fill-success text-success')} />
          </button>
          <button aria-label="Not helpful" aria-pressed={m.feedback === -1} disabled={feedback.isPending} onClick={() => feedback.mutate(-1)} className="rounded-control p-1 hover:bg-surface-2">
            <ThumbsDown className={cn('size-4', m.feedback === -1 && 'fill-danger text-danger')} />
          </button>
        </div>
      </div>
    </div>
  )
}
