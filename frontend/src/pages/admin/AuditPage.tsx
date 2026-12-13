import { Fragment, useState } from 'react'
import { useInfiniteQuery } from '@tanstack/react-query'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { Link } from 'react-router'
import { api } from '../../lib/api'
import { auditActionLabel, changedFields } from '../../lib/admin'
import { dateTime } from '../../lib/format'
import type { AuditEntry, Page } from '../../lib/types'
import { Badge } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { Input, Select } from '../../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock } from '../../components/ui/States'

const ENTITY_TYPES = ['user', 'session', 'role', 'department', 'ticket', 'ticket_category', 'sla_policy', 'integration', 'approval_request', 'workflow_execution', 'automation_workflow', 'simulated_environment']

const show = (v: unknown) => (v === undefined ? '—' : typeof v === 'string' ? v : JSON.stringify(v))

export function AuditPage() {
  const [filters, setFilters] = useState({ action: '', entity_type: '', from: '', to: '' })
  const [actionInput, setActionInput] = useState('')
  const [open, setOpen] = useState<string | null>(null)
  const query = {
    action: filters.action || undefined,
    entity_type: filters.entity_type || undefined,
    from: filters.from ? new Date(`${filters.from}T00:00:00`).toISOString() : undefined,
    to: filters.to ? new Date(`${filters.to}T23:59:59.999`).toISOString() : undefined,
  }
  const logs = useInfiniteQuery({
    queryKey: ['admin', 'audit', query],
    queryFn: ({ pageParam }) => api.get<Page<AuditEntry>>('/audit-logs', { ...query, limit: 50, cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  })
  const rows = logs.data?.pages.flatMap((p) => p.items) ?? []

  return (
    <Card className="rounded-panel">
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          setFilters((f) => ({ ...f, action: actionInput.trim() }))
        }}
      >
        <Input aria-label="Action starts with" placeholder="Action, e.g. ticket. or user.login" value={actionInput} onChange={(e) => setActionInput(e.target.value)} className="w-64" />
        <Select aria-label="Entity type" value={filters.entity_type} onChange={(e) => setFilters((f) => ({ ...f, entity_type: e.target.value }))} className="w-48">
          <option value="">Any entity</option>
          {ENTITY_TYPES.map((t) => (
            <option key={t} value={t}>{t.replace(/_/g, ' ')}</option>
          ))}
        </Select>
        <Input aria-label="From date" type="date" value={filters.from} onChange={(e) => setFilters((f) => ({ ...f, from: e.target.value }))} className="w-40" />
        <Input aria-label="To date" type="date" value={filters.to} onChange={(e) => setFilters((f) => ({ ...f, to: e.target.value }))} className="w-40" />
        <Button type="submit" variant="secondary">Apply</Button>
      </form>
      <p className="mt-2 text-xs text-text-muted">The audit log is append-only: the database rejects any change or deletion of an entry.</p>

      <div className="mt-4">
        {logs.isPending ? (
          <LoadingBlock rows={8} />
        ) : logs.isError ? (
          <ErrorState error={logs.error} onRetry={() => void logs.refetch()} />
        ) : rows.length === 0 ? (
          <EmptyState title="No audit entries match these filters" />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[860px] text-left text-sm">
              <thead className="text-xs text-text-muted">
                <tr className="border-b border-border">
                  <th scope="col" className="w-8 py-2" />
                  <th scope="col" className="py-2 pr-3 font-medium">When</th>
                  <th scope="col" className="py-2 pr-3 font-medium">Who</th>
                  <th scope="col" className="py-2 pr-3 font-medium">Action</th>
                  <th scope="col" className="py-2 pr-3 font-medium">Entity</th>
                  <th scope="col" className="py-2 font-medium">IP address</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const expanded = open === r.id
                  const changes = changedFields(r.before, r.after)
                  return (
                    <Fragment key={r.id}>
                      <tr className="border-b border-border/60">
                        <td className="py-2">
                          <button aria-label={expanded ? 'Hide details' : 'Show details'} aria-expanded={expanded} onClick={() => setOpen(expanded ? null : r.id)} className="rounded p-1 text-text-muted hover:bg-surface-2">
                            {expanded ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
                          </button>
                        </td>
                        <td className="py-2 pr-3 whitespace-nowrap text-text-muted">{dateTime(r.created_at)}</td>
                        <td className="py-2 pr-3">{r.actor?.full_name ?? <Badge tone={r.actor_type === 'ai' ? 'ai' : 'neutral'}>{r.actor_type}</Badge>}</td>
                        <td className="py-2 pr-3">
                          <span className="font-mono text-xs">{r.action}</span>
                          <span className="block text-xs text-text-muted">{auditActionLabel(r.action)}</span>
                        </td>
                        <td className="py-2 pr-3 text-xs">
                          {r.entity_type === 'ticket' && r.entity_id ? (
                            <Link to={`/tickets/${r.entity_id}`} className="text-primary-soft hover:underline">ticket</Link>
                          ) : (
                            r.entity_type.replace(/_/g, ' ')
                          )}
                        </td>
                        <td className="py-2 font-mono text-xs text-text-muted">{r.ip_address ?? '—'}</td>
                      </tr>
                      {expanded && (
                        <tr className="border-b border-border/60 bg-bg/40">
                          <td />
                          <td colSpan={5} className="py-3 pr-3">
                            {changes.length ? (
                              <table className="text-xs">
                                <tbody>
                                  {changes.map((c) => (
                                    <tr key={c.field}>
                                      <th scope="row" className="py-0.5 pr-4 text-left font-medium text-text-muted">{c.field}</th>
                                      <td className="py-0.5 pr-2 font-mono text-danger-soft line-through decoration-danger/50">{show(c.before)}</td>
                                      <td className="py-0.5 font-mono text-success">{show(c.after)}</td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            ) : (
                              <p className="text-xs text-text-muted">No field changes recorded.</p>
                            )}
                            <p className="mt-2 text-xs text-text-subtle">
                              Entity id {r.entity_id ?? '—'} · request {r.request_id ?? '—'}
                            </p>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
            {logs.hasNextPage && (
              <div className="mt-4 text-center">
                <Button variant="secondary" disabled={logs.isFetchingNextPage} onClick={() => void logs.fetchNextPage()}>
                  {logs.isFetchingNextPage ? 'Loading…' : 'Load more'}
                </Button>
              </div>
            )}
          </div>
        )}
      </div>
    </Card>
  )
}
