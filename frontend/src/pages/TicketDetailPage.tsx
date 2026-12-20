import { useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Download, Link2, Lock, PackageSearch, Paperclip, Send, Star, Workflow } from 'lucide-react'
import { api, download, ApiError } from '../lib/api'
import { useAuth } from '../lib/auth'
import { dateTime, fileSize, relativeTime, STATUS_LABEL } from '../lib/format'
import { OPEN_STATUSES, statusMenuOptions } from '../lib/tickets'
import { useToast } from '../lib/toast'
import type { AssignmentGroup, Category, HistoryEntry, Page, SlaRisk, TicketDetail, TicketSummary } from '../lib/types'
import { cn } from '../lib/cn'
import { useNow } from '../lib/useNow'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { Badge, HonestyLabel } from '../components/ui/Badge'
import { Dialog } from '../components/ui/Dialog'
import { Field, Input, Select, Textarea } from '../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock, Spinner } from '../components/ui/States'
import { PriorityBadge, RiskBadge, SlaBadge, StatusBadge } from '../components/tickets/TicketBadges'
import { AiPanel } from '../components/tickets/AiPanel'
import { EmailButtons } from '../components/tickets/EmailButton'
import { StatusTimeline } from '../components/tickets/StatusTimeline'
import { EtaCard } from '../components/tickets/EtaCard'
import { PartsPanel } from '../components/tickets/PartsPanel'
import { ReportPanel } from '../components/tickets/ReportPanel'
import { portalFor, type Portal } from '../lib/portal'
import { insertText, quickReplies, resolutionTemplates } from '../lib/replies'
import { QuickReplies } from '../components/tickets/ReplyHelpers'
import { useAiSuggest } from '../components/tickets/useAiSuggest'

type DialogKind = 'assign' | 'edit' | 'escalate' | 'resolve' | 'reopen' | 'rate' | 'link' | null
type TabKey = 'conversation' | 'requirements' | 'report' | 'history' | 'related'
const TAB_LABEL: Record<TabKey, string> = {
  conversation: 'Conversation',
  requirements: 'Requirements',
  report: 'Management report',
  history: 'History',
  related: 'Related',
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-4 py-1.5 text-sm">
      <dt className="text-text-muted">{label}</dt>
      <dd className="text-right">{children}</dd>
    </div>
  )
}

export function TicketDetailPage() {
  const { id = '' } = useParams()
  const { user, can } = useAuth()
  const navigate = useNavigate()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [dialog, setDialog] = useState<DialogKind>(null)
  const [tab, setTab] = useState<TabKey>('conversation')
  const ticket = useQuery({ queryKey: ['ticket', id], queryFn: () => api.get<TicketDetail>(`/tickets/${id}`) })

  const staff = can('ticket.update')
  const refresh = (t?: TicketDetail) => {
    if (t) queryClient.setQueryData(['ticket', id], t)
    void queryClient.invalidateQueries({ queryKey: ['ticket', id] })
    void queryClient.invalidateQueries({ queryKey: ['tickets'] })
    void queryClient.invalidateQueries({ queryKey: ['history', id] })
  }
  const action = useMutation({
    mutationFn: ({ path, body, method = 'POST' }: { path: string; body: unknown; method?: 'POST' | 'PATCH' | 'PUT' }) =>
      method === 'PATCH' ? api.patch<TicketDetail>(path, body) : method === 'PUT' ? api.put<TicketDetail>(path, body) : api.post<TicketDetail>(path, body),
    onSuccess: (data, vars) => {
      refresh(vars.method === 'PUT' ? undefined : data)
      setDialog(null)
      toast.success('Saved.')
    },
    onError: toast.error,
  })
  const run = (path: string, body: unknown, method?: 'POST' | 'PATCH' | 'PUT') => action.mutate({ path, body, method })

  if (ticket.isLoading) return <LoadingBlock rows={10} />
  if (ticket.isError)
    return (
      <Card>
        {ticket.error instanceof ApiError && ticket.error.status === 404 ? (
          <EmptyState title="Ticket not found" action={<Button onClick={() => void navigate('/tickets')}>Back to tickets</Button>}>
            It does not exist or you do not have access to it.
          </EmptyState>
        ) : (
          <ErrorState error={ticket.error} onRetry={() => void ticket.refetch()} />
        )}
      </Card>
    )
  const t = ticket.data!
  const isRequester = t.requester.id === user?.id
  const open = OPEN_STATUSES.includes(t.status)
  const canEscalate = open && (staff || (isRequester && t.escalation_level === 0))
  const canReopen = t.status === 'resolved' && (staff || isRequester)
  const canRate = isRequester && (t.status === 'resolved' || t.status === 'closed')
  const statusOptions = staff ? statusMenuOptions(t.status) : []
  const portal: Portal = portalFor(user?.permissions ?? [])
  const tabs: TabKey[] = staff ? ['conversation', 'requirements', 'report', 'history', 'related'] : ['conversation', 'history']

  return (
    <div className="mx-auto max-w-[1400px] space-y-5">
      <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-sm text-text-muted">
        <Link to={portal === 'agent' ? '/agent' : '/tickets'} className="inline-flex items-center gap-1 hover:text-text">
          <ArrowLeft className="size-4" /> {portal === 'employee' ? 'My tickets' : portal === 'agent' ? 'My queue' : 'Tickets'}
        </Link>
        <span aria-hidden>/</span>
        <span className="font-mono text-text">{t.number}</span>
      </nav>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 space-y-2">
          <p className="font-mono text-sm text-text-muted">{t.number}</p>
          <h1 className="text-2xl font-semibold break-words">{t.title}</h1>
          <div className="flex flex-wrap gap-2">
            {portal === 'employee' && t.status === 'waiting_on_user' ? <Badge tone="warning">Waiting on you</Badge> : <StatusBadge status={t.status} />}
            <PriorityBadge priority={t.priority} />
            <SlaBadge state={t.sla_state} />
            {t.waiting_for_parts && open && (
              <Badge tone="warning">
                <PackageSearch className="size-3" /> Waiting for parts
              </Badge>
            )}
            {t.escalation_level > 0 && <Badge tone="danger">Escalation level {t.escalation_level}</Badge>}
            {t.is_synthetic && <HonestyLabel kind="synthetic" />}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <EmailButtons ticket={t} portal={portal} />
          {staff && statusOptions.length > 0 && (
            <Select
              aria-label="Change status"
              className="w-48"
              value=""
              disabled={action.isPending}
              onChange={(e) => e.target.value && run(`/tickets/${t.id}`, { status: e.target.value }, 'PATCH')}
            >
              <option value="">Move to…</option>
              {statusOptions.map((s) => (
                <option key={s} value={s}>
                  {STATUS_LABEL[s]}
                </option>
              ))}
            </Select>
          )}
          {can('ticket.assign') && staff && open && t.assignee?.id !== user?.id && (
            <Button variant="secondary" disabled={action.isPending} onClick={() => user && run(`/tickets/${t.id}/assign`, { assignee_id: user.id })}>
              Assign to me
            </Button>
          )}
          {can('ticket.assign') && t.status !== 'closed' && (
            <Button variant="secondary" onClick={() => setDialog('assign')}>
              Assign
            </Button>
          )}
          {staff && t.status !== 'closed' && (
            <Button variant="secondary" onClick={() => setDialog('edit')}>
              Edit
            </Button>
          )}
          {can('automation.request') && t.status !== 'closed' && (
            <Button variant="secondary" onClick={() => void navigate(`/automation/new?ticket=${t.id}`)}>
              <Workflow className="size-4" /> Automate
            </Button>
          )}
          {canEscalate && (
            <Button variant="secondary" onClick={() => setDialog('escalate')}>
              Escalate
            </Button>
          )}
          {canReopen && (
            <Button variant="secondary" onClick={() => setDialog('reopen')}>
              Reopen
            </Button>
          )}
          {canRate && (
            <Button variant="ai" onClick={() => setDialog('rate')}>
              <Star className="size-4" /> {t.rating ? `Rated ${t.rating}/5` : 'Rate support'}
            </Button>
          )}
          {staff && open && <Button onClick={() => setDialog('resolve')}>Resolve</Button>}
        </div>
      </div>

      <div className="grid gap-5 xl:grid-cols-3">
        <div className="space-y-5 xl:col-span-2">
          {!staff && <StatusTimeline ticket={t} />}
          <Card className="rounded-panel">
            <h2 className="mb-2 text-sm font-semibold text-text-muted">Description</h2>
            <p className="whitespace-pre-wrap break-words">{t.description}</p>
            {t.resolution_notes && (
              <div className="mt-4 rounded-card border border-success/30 bg-success/5 p-3">
                <p className="text-xs font-semibold text-success">Resolution</p>
                <p className="mt-1 text-sm whitespace-pre-wrap">{t.resolution_notes}</p>
              </div>
            )}
          </Card>

          <Card className="rounded-panel">
            <div role="tablist" className="mb-4 flex gap-1 overflow-x-auto border-b border-border">
              {tabs.map((name) => (
                <button
                  key={name}
                  role="tab"
                  aria-selected={tab === name}
                  onClick={() => setTab(name)}
                  className={cn('-mb-px shrink-0 border-b-2 px-3 py-2 text-sm', tab === name ? 'border-primary text-text' : 'border-transparent text-text-muted hover:text-text')}
                >
                  {name === 'conversation' && staff ? 'Employee chat' : TAB_LABEL[name]}
                  {name === 'conversation' && ` (${t.comments.length})`}
                </button>
              ))}
            </div>
            {tab === 'conversation' && <Conversation ticket={t} onChange={() => refresh()} />}
            {tab === 'requirements' && <PartsPanel ticket={t} onChange={() => refresh()} />}
            {tab === 'report' && <ReportPanel ticket={t} />}
            {tab === 'history' && <History ticketId={t.id} />}
            {tab === 'related' && <Related ticketId={t.id} onLink={() => setDialog('link')} canLink={staff} />}
          </Card>
        </div>

        <div className="space-y-5">
          {staff && open && <EtaCard ticket={t} onSaved={(x) => refresh(x)} />}
          <SlaTargetsCard ticket={t} />
          {t.sla_risk && <SlaRiskCard risk={t.sla_risk} />}
          {can('ticket.read.all') && <AiPanel ticket={t} onApplied={() => refresh()} />}
          <Card className="rounded-panel">
            <h2 className="mb-2 font-semibold">Details</h2>
            <dl className="divide-y divide-border/60">
              <Row label="Requester">{t.requester.full_name}</Row>
              {t.department && <Row label="Department">{t.department.name}</Row>}
              <Row label="Category">
                {t.category?.name ?? 'Uncategorised'}
                {t.subcategory && ` / ${t.subcategory.name}`}
                {t.category_set_by === 'ai' && <span className="ml-1 text-xs text-ai-soft" title="Suggested by AI and accepted by an engineer">(AI, accepted)</span>}
                {t.category_set_by === 'auto' && (
                  <span className="ml-1 text-xs text-ai-soft" title="Detected from the description by the trained classifier when the ticket was created. Staff can change it with Edit." data-testid="auto-routed">
                    (auto-routed by AI)
                  </span>
                )}
              </Row>
              <Row label="Group">{t.assignment_group?.name ?? '—'}</Row>
              <Row label="Assignee">{t.assignee?.full_name ?? 'Unassigned'}</Row>
              <Row label="Severity">
                <span className="capitalize">{t.severity}</span>
              </Row>
              <Row label="Source">
                <span className="capitalize">{t.source}</span>
              </Row>
              <Row label="Created">{dateTime(t.created_at)}</Row>
              <Row label="Response due">{dateTime(t.response_due_at)}</Row>
              <Row label="First response">{dateTime(t.first_response_at)}</Row>
              <Row label="Resolution due">{dateTime(t.resolution_due_at)}</Row>
              {t.resolved_at && <Row label="Resolved">{dateTime(t.resolved_at)}</Row>}
            </dl>
          </Card>
          <Attachments ticket={t} canUpload={t.status !== 'closed' && (staff || isRequester)} onChange={() => refresh()} />
        </div>
      </div>

      <AssignDialog open={dialog === 'assign'} ticket={t} onClose={() => setDialog(null)} onSave={(b) => run(`/tickets/${t.id}/assign`, b)} busy={action.isPending} />
      <EditDialog open={dialog === 'edit'} ticket={t} onClose={() => setDialog(null)} onSave={(b) => run(`/tickets/${t.id}`, b, 'PATCH')} busy={action.isPending} />
      <ReasonDialog
        open={dialog === 'escalate'}
        title="Escalate ticket"
        label="Why does this need escalation?"
        submit="Escalate"
        onClose={() => setDialog(null)}
        onSave={(reason) => run(`/tickets/${t.id}/escalate`, { reason })}
        busy={action.isPending}
        hint={staff ? undefined : 'You can escalate a ticket once. IT will be notified.'}
      />
      <ReasonDialog open={dialog === 'reopen'} title="Reopen ticket" label="What is still wrong?" submit="Reopen" onClose={() => setDialog(null)} onSave={(reason) => run(`/tickets/${t.id}/reopen`, { reason })} busy={action.isPending} />
      <ResolveDialog open={dialog === 'resolve'} ticket={t} onClose={() => setDialog(null)} onSave={(notes) => run(`/tickets/${t.id}/resolve`, { resolution_notes: notes })} busy={action.isPending} />
      <RateDialog open={dialog === 'rate'} initial={t.rating} onClose={() => setDialog(null)} onSave={(b) => run(`/tickets/${t.id}/rating`, b, 'PUT')} busy={action.isPending} />
      <LinkDialog open={dialog === 'link'} ticket={t} onClose={() => setDialog(null)} onLinked={() => { setDialog(null); void queryClient.invalidateQueries({ queryKey: ['related', t.id] }) }} />
    </div>
  )
}

const ROLE_BADGE: Record<string, { label: string; tone: 'neutral' | 'primary' | 'ai' }> = {
  requester: { label: 'Employee', tone: 'neutral' },
  engineer: { label: 'IT Engineer', tone: 'primary' },
  manager: { label: 'Manager', tone: 'ai' },
}

/** Chat-style thread between the employee, the engineer and managers; internal notes stay with IT. */
function Conversation({ ticket, onChange }: { ticket: TicketDetail; onChange: () => void }) {
  const { user, can } = useAuth()
  const toast = useToast()
  const [body, setBody] = useState('')
  const [internal, setInternal] = useState(false)
  const staff = can('ticket.note.internal')
  const ai = useAiSuggest(ticket.id, 'reply', (text) => {
    setInternal(false)
    setBody(text)
  })
  const send = useMutation({
    mutationFn: () => api.post(`/tickets/${ticket.id}/comments`, { body: body.trim(), is_internal: internal }),
    onSuccess: () => {
      setBody('')
      ai.reset()
      onChange()
    },
    onError: toast.error,
  })
  return (
    <div className="space-y-4">
      {ticket.comments.length === 0 && <p className="text-sm text-text-muted">No messages yet. {staff ? 'Reply to the employee or add an internal note.' : 'Write to IT support below.'}</p>}
      <ul className="space-y-3" aria-label="Conversation">
        {ticket.comments.map((c) => {
          const mine = c.author?.id === user?.id
          const badge = c.author_role ? ROLE_BADGE[c.author_role] : null
          return (
            <li key={c.id} className={cn('flex', mine ? 'justify-end' : 'justify-start')} data-testid="comment">
              <div
                className={cn(
                  'max-w-[85%] rounded-2xl border px-3.5 py-2.5',
                  c.is_internal ? 'border-warning/40 bg-warning/5' : mine ? 'rounded-br-sm border-primary/40 bg-primary/15' : 'rounded-bl-sm border-border bg-surface-2/60',
                )}
              >
                <div className="mb-1 flex flex-wrap items-center gap-2 text-xs text-text-muted">
                  <span className="font-medium text-text">{mine ? 'You' : (c.author?.full_name ?? 'System')}</span>
                  {badge && <Badge tone={badge.tone}>{badge.label}</Badge>}
                  {c.is_internal && (
                    <Badge tone="warning">
                      <Lock className="size-3" /> Internal note
                    </Badge>
                  )}
                  {c.is_ai_generated && <HonestyLabel kind="ai-suggestion" />}
                  <span title={dateTime(c.created_at)}>{relativeTime(c.created_at)}</span>
                </div>
                <p className="text-sm whitespace-pre-wrap break-words">{c.body}</p>
              </div>
            </li>
          )
        })}
      </ul>
      {ticket.status !== 'closed' ? (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (body.trim()) send.mutate()
          }}
          className="space-y-2"
        >
          {staff && (
            <div role="radiogroup" aria-label="Message type" className="inline-flex rounded-control border border-border p-0.5 text-sm">
              {[
                { value: false, label: 'Reply to employee' },
                { value: true, label: 'Internal note' },
              ].map((o) => (
                <button
                  key={o.label}
                  type="button"
                  role="radio"
                  aria-checked={internal === o.value}
                  onClick={() => setInternal(o.value)}
                  className={cn('rounded-[6px] px-3 py-1', internal === o.value ? (o.value ? 'bg-warning/20 text-warning' : 'bg-primary/20 text-text') : 'text-text-muted hover:text-text')}
                >
                  {o.label}
                </button>
              ))}
            </div>
          )}
          <Textarea
            aria-label="Write a reply"
            value={body}
            onChange={(e) => setBody(e.target.value)}
            maxLength={10000}
            placeholder={internal ? 'Internal note (only IT staff and managers can see this)' : staff ? 'Reply to the employee (they get a notification)' : 'Write to IT support'}
            rows={3}
          />
          {!internal && <QuickReplies replies={quickReplies(ticket, staff ? 'staff' : 'employee')} onPick={(text) => setBody((b) => insertText(b, text))} />}
          {ai.notice}
          <div className="flex items-center justify-end gap-2">
            {staff && !internal && ai.button}
            <Button type="submit" variant={internal ? 'secondary' : 'primary'} disabled={!body.trim() || send.isPending}>
              {send.isPending ? <Spinner className="size-4 text-white" /> : <Send className="size-4" />} {internal ? 'Add note' : 'Send'}
            </Button>
          </div>
        </form>
      ) : (
        <p className="text-sm text-text-muted">This ticket is closed. Create a new ticket if the problem comes back.</p>
      )}
    </div>
  )
}

const EVENT_LABEL: Record<string, string> = {
  created: 'created the ticket',
  auto_routed: 'auto-routed the ticket from its description to',
  status_changed: 'changed status',
  field_changed: 'changed',
  assigned: 'changed the assignee',
  group_changed: 'changed the group',
  escalated: 'escalated the ticket',
  reopened: 'reopened the ticket',
  comment_added: 'added a comment',
  internal_note_added: 'added an internal note',
  attachment_added: 'attached a file',
  rated: 'rated the support',
  linked: 'linked a ticket',
  automation_requested: 'requested an automation:',
  automation_approved: 'approved an automation:',
  automation_rejected: 'rejected an automation:',
  automation_cancelled: 'cancelled an automation:',
  automation_executed: 'ran an automation:',
  eta_set: 'set the expected fix date',
  part_requested: 'requested a part:',
  part_approved: 'approved a part:',
  part_rejected: 'rejected a part:',
  part_status: 'updated a part:',
  report_saved: 'saved the management report',
  report_updated: 'updated the management report',
}

function History({ ticketId }: { ticketId: string }) {
  const history = useQuery({ queryKey: ['history', ticketId], queryFn: () => api.get<HistoryEntry[]>(`/tickets/${ticketId}/history`) })
  if (history.isLoading) return <LoadingBlock rows={4} />
  if (history.isError) return <ErrorState error={history.error} onRetry={() => void history.refetch()} />
  return (
    <ol className="space-y-3 border-l border-border pl-4">
      {history.data?.map((h, i) => (
        <li key={i} className="text-sm">
          <span className="font-medium">{h.actor?.full_name ?? (h.actor_type === 'system' ? 'System' : h.actor_type === 'ai' ? 'AI' : 'Someone')}</span>{' '}
          <span className="text-text-muted">{EVENT_LABEL[h.event] ?? h.event}</span>
          {h.field && h.event === 'status_changed' && (
            <span>
              {' '}
              {STATUS_LABEL[h.old_value ?? ''] ?? h.old_value} → {STATUS_LABEL[h.new_value ?? ''] ?? h.new_value}
            </span>
          )}
          {h.field && h.event === 'field_changed' && ['priority', 'severity', 'title'].includes(h.field) && (
            <span>
              {' '}
              {h.field}: {h.old_value} → {h.new_value}
            </span>
          )}
          {h.event === 'field_changed' && !['priority', 'severity', 'title'].includes(h.field ?? '') && <span> {h.field}</span>}
          {(h.event.startsWith('automation_') || h.event.startsWith('part_') || h.event === 'auto_routed') && <span> {h.new_value}</span>}
          <span className="block text-xs text-text-subtle">{dateTime(h.created_at)}</span>
        </li>
      ))}
    </ol>
  )
}

function Related({ ticketId, onLink, canLink }: { ticketId: string; onLink: () => void; canLink: boolean }) {
  const related = useQuery({
    queryKey: ['related', ticketId],
    queryFn: () => api.get<{ ticket: TicketSummary; relation: string; direction: string }[]>(`/tickets/${ticketId}/related`),
  })
  return (
    <div className="space-y-3">
      <p className="text-xs text-text-muted">Tickets linked by IT staff (duplicates, parent and related incidents).</p>
      {related.isLoading ? (
        <LoadingBlock rows={2} />
      ) : related.isError ? (
        <ErrorState error={related.error} onRetry={() => void related.refetch()} />
      ) : related.data?.length ? (
        <ul className="space-y-2">
          {related.data.map((r) => (
            <li key={`${r.ticket.id}-${r.relation}-${r.direction}`} className="flex items-center gap-3 text-sm">
              <Badge>{r.relation.replace('_', ' ')}{r.direction === 'incoming' ? ' (from)' : ''}</Badge>
              <Link to={`/tickets/${r.ticket.id}`} className="hover:underline">
                <span className="font-mono text-text-muted">{r.ticket.number}</span> {r.ticket.title}
              </Link>
              <StatusBadge status={r.ticket.status} />
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-text-muted">No linked tickets.</p>
      )}
      {canLink && (
        <Button variant="secondary" size="sm" onClick={onLink}>
          <Link2 className="size-4" /> Link a ticket
        </Button>
      )}
    </div>
  )
}

function Attachments({ ticket, canUpload, onChange }: { ticket: TicketDetail; canUpload: boolean; onChange: () => void }) {
  const toast = useToast()
  const upload = useMutation({
    mutationFn: (file: File) => {
      const form = new FormData()
      form.append('file', file)
      return api.upload(`/tickets/${ticket.id}/attachments`, form)
    },
    onSuccess: () => {
      toast.success('File attached.')
      onChange()
    },
    onError: toast.error,
  })
  return (
    <Card className="rounded-panel">
      <h2 className="mb-3 font-semibold">Attachments</h2>
      {ticket.attachments.length === 0 && <p className="text-sm text-text-muted">No files attached.</p>}
      <ul className="space-y-2">
        {ticket.attachments.map((a) => (
          <li key={a.id} className="flex items-center gap-2 text-sm">
            <Paperclip aria-hidden className="size-4 text-text-muted" />
            <span className="min-w-0 flex-1 truncate">{a.filename}</span>
            <span className="text-xs text-text-muted">{fileSize(a.size_bytes)}</span>
            <button
              aria-label={`Download ${a.filename}`}
              className="rounded-control p-1 text-primary-soft hover:bg-surface-2"
              onClick={() => void download(`/tickets/${ticket.id}/attachments/${a.id}`, undefined, a.filename).catch(toast.error)}
            >
              <Download className="size-4" />
            </button>
          </li>
        ))}
      </ul>
      {canUpload && (
        <label className="mt-3 flex cursor-pointer items-center justify-center gap-2 rounded-control border border-dashed border-border px-3 py-2 text-sm text-text-muted hover:border-primary">
          {upload.isPending ? <Spinner className="size-4" /> : <Paperclip className="size-4" />}
          {upload.isPending ? 'Uploading…' : 'Attach a file'}
          <input
            type="file"
            className="sr-only"
            accept=".png,.jpg,.jpeg,.pdf,.txt,.log,.docx,.xlsx,.zip"
            disabled={upload.isPending}
            onChange={(e) => {
              const file = e.target.files?.[0]
              if (file) upload.mutate(file)
              e.target.value = ''
            }}
          />
        </label>
      )}
    </Card>
  )
}

function AssignDialog({ open, ticket, onClose, onSave, busy }: { open: boolean; ticket: TicketDetail; onClose: () => void; onSave: (b: object) => void; busy: boolean }) {
  const groups = useQuery({ queryKey: ['groups'], queryFn: () => api.get<AssignmentGroup[]>('/assignment-groups'), enabled: open })
  const [groupId, setGroupId] = useState(ticket.assignment_group?.id ?? '')
  const [assigneeId, setAssigneeId] = useState(ticket.assignee?.id ?? '')
  const members = groups.data?.find((g) => g.id === groupId)?.members ?? []
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Assign ticket"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={busy} onClick={() => onSave({ assignment_group_id: groupId || null, assignee_id: assigneeId || null })}>
            Save
          </Button>
        </>
      }
    >
      {groups.isLoading ? (
        <LoadingBlock rows={2} />
      ) : (
        <>
          <Field label="Assignment group">
            {(p) => (
              <Select {...p} value={groupId} onChange={(e) => { setGroupId(e.target.value); setAssigneeId('') }}>
                <option value="">No group</option>
                {groups.data?.map((g) => (
                  <option key={g.id} value={g.id}>
                    {g.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Assignee" hint={groupId ? 'Members of the selected group.' : 'Choose a group first.'}>
            {(p) => (
              <Select {...p} value={assigneeId} disabled={!groupId} onChange={(e) => setAssigneeId(e.target.value)}>
                <option value="">Unassigned</option>
                {members.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.full_name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </>
      )}
    </Dialog>
  )
}

function EditDialog({ open, ticket, onClose, onSave, busy }: { open: boolean; ticket: TicketDetail; onClose: () => void; onSave: (b: object) => void; busy: boolean }) {
  const categories = useQuery({ queryKey: ['categories'], queryFn: () => api.get<Category[]>('/ticket-categories'), enabled: open })
  const [priority, setPriority] = useState(ticket.priority)
  const [severity, setSeverity] = useState(ticket.severity)
  const [categoryId, setCategoryId] = useState(ticket.category?.id ?? '')
  const [subId, setSubId] = useState(ticket.subcategory?.id ?? '')
  const subs = categories.data?.find((c) => c.id === categoryId)?.subcategories.filter((sc) => sc.is_active || sc.id === ticket.subcategory?.id) ?? []
  const save = () => {
    const body: Record<string, unknown> = {}
    if (priority !== ticket.priority) body.priority = priority
    if (severity !== ticket.severity) body.severity = severity
    if (categoryId !== (ticket.category?.id ?? '') || subId !== (ticket.subcategory?.id ?? '')) {
      body.category_id = categoryId || null
      body.subcategory_id = subId || null
    }
    if (Object.keys(body).length === 0) return onClose()
    onSave(body)
  }
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Edit classification"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={busy} onClick={save}>
            Save
          </Button>
        </>
      }
    >
      <p className="text-xs text-text-muted">Changing the priority recalculates the SLA due times from the policy.</p>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Priority">
          {(p) => (
            <Select {...p} value={priority} onChange={(e) => setPriority(e.target.value as TicketDetail['priority'])}>
              {['P1', 'P2', 'P3', 'P4'].map((x) => (
                <option key={x}>{x}</option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Severity">
          {(p) => (
            <Select {...p} value={severity} onChange={(e) => setSeverity(e.target.value as TicketDetail['severity'])}>
              {['critical', 'high', 'medium', 'low'].map((x) => (
                <option key={x} value={x}>
                  {x[0].toUpperCase() + x.slice(1)}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Category">
          {(p) => (
            <Select {...p} value={categoryId} onChange={(e) => { setCategoryId(e.target.value); setSubId('') }}>
              <option value="">Uncategorised</option>
              {categories.data?.filter((c) => c.is_active || c.id === ticket.category?.id).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Subcategory">
          {(p) => (
            <Select {...p} value={subId} disabled={!subs.length} onChange={(e) => setSubId(e.target.value)}>
              <option value="">—</option>
              {subs.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>
    </Dialog>
  )
}

function ReasonDialog(props: { open: boolean; title: string; label: string; submit: string; hint?: string; max?: number; onClose: () => void; onSave: (text: string) => void; busy: boolean }) {
  const [text, setText] = useState('')
  const valid = text.trim().length >= 5
  return (
    <Dialog
      open={props.open}
      onClose={props.onClose}
      title={props.title}
      footer={
        <>
          <Button variant="secondary" onClick={props.onClose}>
            Cancel
          </Button>
          <Button disabled={!valid || props.busy} onClick={() => props.onSave(text.trim())}>
            {props.submit}
          </Button>
        </>
      }
    >
      <Field label={props.label} hint={props.hint ?? 'At least 5 characters.'}>
        {(p) => <Textarea {...p} value={text} maxLength={props.max ?? 2000} onChange={(e) => setText(e.target.value)} rows={4} />}
      </Field>
    </Dialog>
  )
}

function ResolveDialog({ open, ticket, onClose, onSave, busy }: { open: boolean; ticket: TicketDetail; onClose: () => void; onSave: (notes: string) => void; busy: boolean }) {
  const [text, setText] = useState('')
  const ai = useAiSuggest(ticket.id, 'resolution', setText)
  const valid = text.trim().length >= 5
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Resolve ticket"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={!valid || busy} onClick={() => onSave(text.trim())}>
            Resolve
          </Button>
        </>
      }
    >
      <p className="text-xs text-text-muted">You will be recorded as the engineer who resolved this ticket.</p>
      <Field label="Resolution notes (visible to the requester)" hint="At least 5 characters.">
        {(p) => <Textarea {...p} value={text} maxLength={10000} onChange={(e) => setText(e.target.value)} rows={5} />}
      </Field>
      <QuickReplies replies={resolutionTemplates(ticket)} onPick={(x) => setText((cur) => insertText(cur, x))} />
      <div className="flex justify-end">{ai.button}</div>
      {ai.notice}
    </Dialog>
  )
}

function RateDialog({ open, initial, onClose, onSave, busy }: { open: boolean; initial: number | null; onClose: () => void; onSave: (b: object) => void; busy: boolean }) {
  const [score, setScore] = useState(initial ?? 0)
  const [comment, setComment] = useState('')
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="How was the support?"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={!score || busy} onClick={() => onSave({ score, comment: comment.trim() || null })}>
            Submit rating
          </Button>
        </>
      }
    >
      <div role="radiogroup" aria-label="Rating" className="flex gap-1">
        {[1, 2, 3, 4, 5].map((n) => (
          <button key={n} role="radio" aria-checked={score === n} aria-label={`${n} star${n > 1 ? 's' : ''}`} onClick={() => setScore(n)} className="p-1">
            <Star className={cn('size-7', n <= score ? 'fill-warning text-warning' : 'text-text-subtle')} />
          </button>
        ))}
      </div>
      <Field label="Comment (optional)">
        {(p) => <Textarea {...p} value={comment} maxLength={2000} onChange={(e) => setComment(e.target.value)} rows={3} />}
      </Field>
    </Dialog>
  )
}

function LinkDialog({ open, ticket, onClose, onLinked }: { open: boolean; ticket: TicketDetail; onClose: () => void; onLinked: () => void }) {
  const toast = useToast()
  const [number, setNumber] = useState('')
  const [type, setType] = useState('related_to')
  const [busy, setBusy] = useState(false)
  const submit = async () => {
    setBusy(true)
    try {
      const found = await api.get<Page<TicketSummary>>('/tickets', { q: number.trim(), limit: 5 })
      const target = found.items.find((x) => x.number.toUpperCase() === number.trim().toUpperCase() || x.number.endsWith(number.trim()))
      if (!target) throw new ApiError(404, 'not_found', `No ticket ${number.trim()} found.`, null)
      await api.post(`/tickets/${ticket.id}/related`, { target_ticket_id: target.id, link_type: type })
      toast.success(`Linked ${target.number}.`)
      setNumber('')
      onLinked()
    } catch (err) {
      toast.error(err)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Link a ticket"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={!number.trim() || busy} onClick={() => void submit()}>
            Link
          </Button>
        </>
      }
    >
      <Field label="Ticket number" hint="For example PD-001042">
        {(p) => <Input {...p} value={number} onChange={(e) => setNumber(e.target.value)} />}
      </Field>
      <Field label="Relationship">
        {(p) => (
          <Select {...p} value={type} onChange={(e) => setType(e.target.value)}>
            <option value="related_to">Related to</option>
            <option value="duplicate_of">This is a duplicate of</option>
            <option value="caused_by">Caused by</option>
          </Select>
        )}
      </Field>
    </Dialog>
  )
}

/** SLA-breach prediction with the features that pushed it up or down (staff only). */
function SlaRiskCard({ risk }: { risk: SlaRisk }) {
  const max = Math.max(...risk.top_features.map((f) => Math.abs(f.contribution)), 0.01)
  return (
    <Card className="space-y-3 rounded-panel" data-testid="sla-risk">
      <div className="flex items-center justify-between gap-2">
        <h2 className="font-semibold">SLA breach risk</h2>
        <RiskBadge score={risk.score} />
      </div>
      <p className="text-xs text-text-muted">
        {risk.label === 'at_risk' ? 'Likely to miss its resolution target unless it moves soon.' : 'On track by the model\'s estimate.'} Prediction from {risk.model_version}, trained
        on synthetic tickets; updated {relativeTime(risk.scored_at)}.
      </p>
      {risk.top_features.length > 0 && (
        <ul className="space-y-1.5">
          {risk.top_features.map((f) => (
            <li key={f.feature} className="text-xs">
              <div className="flex justify-between gap-2">
                <span>{f.feature}</span>
                <span className={f.contribution > 0 ? 'text-danger-soft' : 'text-success'}>{f.contribution > 0 ? 'raises risk' : 'lowers risk'}</span>
              </div>
              <div className="mt-0.5 h-1.5 rounded-full bg-surface-2">
                <div
                  className={f.contribution > 0 ? 'h-1.5 rounded-full bg-danger/70' : 'h-1.5 rounded-full bg-success/70'}
                  style={{ width: `${Math.round((Math.abs(f.contribution) / max) * 100)}%` }}
                />
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

/** Response and resolution targets with time left, like the SLA timers of a service desk. */
function SlaTargetsCard({ ticket: t }: { ticket: TicketDetail }) {
  const now = useNow()
  const open = OPEN_STATUSES.includes(t.status)
  const rows = [
    { label: 'First response', due: t.response_due_at, done: t.first_response_at },
    { label: 'Resolution', due: t.resolution_due_at, done: t.resolved_at },
  ]
  return (
    <Card className="rounded-panel">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="font-semibold">SLA targets</h2>
        <SlaBadge state={t.sla_state} />
      </div>
      <div className="space-y-4">
        {rows.map((r) => {
          if (!r.due) return null
          const start = new Date(t.created_at).getTime()
          const due = new Date(r.due).getTime()
          const end = r.done ? new Date(r.done).getTime() : now
          const used = Math.min(1, Math.max(0, (end - start) / Math.max(1, due - start)))
          const late = end > due
          const paused = t.sla_state === 'paused' && !r.done
          const text = r.done
            ? `${late ? 'Missed' : 'Met'} · ${dateTime(r.done)}`
            : !open
              ? 'Not applicable'
              : paused
                ? 'Paused while waiting on the requester'
                : late
                  ? `Overdue by ${relativeTime(r.due, now).replace(' ago', '')}`
                  : `Due ${relativeTime(r.due, now)}`
          return (
            <div key={r.label}>
              <div className="flex items-baseline justify-between gap-2 text-sm">
                <span className="font-medium whitespace-nowrap">{r.label}</span>
                <span title={`Target: ${dateTime(r.due)}`} className={cn('text-right text-xs', late ? 'text-danger-soft' : 'text-text-muted')}>
                  {text}
                </span>
              </div>
              <div
                className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-surface-2"
                role="meter"
                aria-label={`${r.label} target time used`}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={Math.round(used * 100)}
              >
                <div className={cn('h-full rounded-full', late ? 'bg-danger' : used > 0.75 ? 'bg-warning' : 'bg-success')} style={{ width: `${Math.round(used * 100)}%` }} />
              </div>
            </div>
          )
        })}
      </div>
    </Card>
  )
}
