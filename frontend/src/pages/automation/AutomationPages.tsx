import { useState } from 'react'
import { Link, NavLink, Outlet, useNavigate } from 'react-router'
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FlaskConical, ListChecks, PlusCircle, Server } from 'lucide-react'
import { api } from '../../lib/api'
import { useAuth } from '../../lib/auth'
import { cn } from '../../lib/cn'
import { dateTime, relativeTime } from '../../lib/format'
import { useToast } from '../../lib/toast'
import {
  EXECUTION_STATUS,
  paramsSummary,
  REQUEST_STATUS,
  RISK,
  type ApprovalRequest,
  type RequestStatus,
  type SimEnvironment,
} from '../../lib/automation'
import type { Page } from '../../lib/types'
import { Badge, HonestyLabel } from '../../components/ui/Badge'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { Dialog } from '../../components/ui/Dialog'
import { Select } from '../../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock } from '../../components/ui/States'

/** Automation area: requests, the workflow catalogue and the simulated environment. */
export function AutomationLayout() {
  const tabs = [
    { to: '/automation', label: 'Requests', icon: ListChecks, end: true },
    { to: '/automation/new', label: 'New request', icon: PlusCircle, end: false },
    { to: '/automation/environment', label: 'Simulated environment', icon: Server, end: false },
  ]
  return (
    <div className="mx-auto max-w-[1400px] space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Automation</h1>
          <p className="text-sm text-text-muted">
            Predefined, typed workflows only. Anything that changes a system needs another person&apos;s approval, and every step is audited.
          </p>
        </div>
        <SimulatedNotice />
      </header>
      <nav aria-label="Automation" className="flex gap-1 overflow-x-auto border-b border-border">
        {tabs.map((t) => (
          <NavLink
            key={t.to}
            to={t.to}
            end={t.end}
            className={({ isActive }) =>
              cn(
                '-mb-px flex items-center gap-2 border-b-2 px-3 py-2.5 text-sm font-medium whitespace-nowrap',
                isActive ? 'border-primary text-text' : 'border-transparent text-text-muted hover:text-text',
              )
            }
          >
            <t.icon aria-hidden className="size-4" /> {t.label}
          </NavLink>
        ))}
      </nav>
      <Outlet />
    </div>
  )
}

export function SimulatedNotice() {
  return (
    <div className="flex max-w-md items-start gap-2 rounded-card border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-warning">
      <FlaskConical aria-hidden className="mt-0.5 size-4 shrink-0" />
      <span>
        <strong>Simulated IT environment.</strong> Workflows change a built-in demo directory, hosts and printers (synthetic). No real system is connected or changed.
      </span>
    </div>
  )
}

export function RequestsPage() {
  const { can } = useAuth()
  const navigate = useNavigate()
  const approver = can('automation.approve')
  const [status, setStatus] = useState<RequestStatus | ''>(approver ? 'pending' : '')
  const [mine, setMine] = useState(false)
  const query = { status: status || undefined, mine: mine || undefined }
  const requests = useInfiniteQuery({
    queryKey: ['automation', 'requests', query],
    queryFn: ({ pageParam }) => api.get<Page<ApprovalRequest>>('/automation/requests', { ...query, limit: 25, cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    refetchInterval: 15_000,
  })
  const rows = requests.data?.pages.flatMap((p) => p.items) ?? []

  return (
    <Card className="rounded-panel">
      <div className="flex flex-wrap items-center gap-3">
        <Select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value as RequestStatus | '')} className="w-56">
          <option value="">All statuses</option>
          {(Object.keys(REQUEST_STATUS) as RequestStatus[]).map((s) => (
            <option key={s} value={s}>
              {REQUEST_STATUS[s].label}
            </option>
          ))}
        </Select>
        {approver && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} /> Only my requests
          </label>
        )}
        <p className="text-xs text-text-muted">{approver ? 'You can approve requests made by other people.' : 'You see the requests you made.'}</p>
      </div>
      <div className="mt-4">
        {requests.isPending ? (
          <LoadingBlock rows={5} />
        ) : requests.isError ? (
          <ErrorState error={requests.error} onRetry={() => void requests.refetch()} />
        ) : rows.length === 0 ? (
          <EmptyState title="No requests" action={<Button onClick={() => void navigate('/automation/new')}>New request</Button>}>
            {status === 'pending' ? 'Nothing is waiting for approval.' : 'Requests you or your team make appear here.'}
          </EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left text-sm">
              <thead className="text-xs text-text-muted">
                <tr className="border-b border-border">
                  <th scope="col" className="py-2 pr-3 font-medium">Workflow</th>
                  <th scope="col" className="py-2 pr-3 font-medium">Target</th>
                  <th scope="col" className="py-2 pr-3 font-medium">Requested by</th>
                  <th scope="col" className="py-2 pr-3 font-medium">Status</th>
                  <th scope="col" className="py-2 pr-3 font-medium">Run</th>
                  <th scope="col" className="py-2 font-medium">Created</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr
                    key={r.id}
                    tabIndex={0}
                    onClick={() => void navigate(`/automation/requests/${r.id}`)}
                    onKeyDown={(e) => e.key === 'Enter' && void navigate(`/automation/requests/${r.id}`)}
                    className="cursor-pointer border-b border-border/60 last:border-0 hover:bg-surface-2/70 focus:bg-surface-2/70 focus:outline-none"
                  >
                    <td className="py-2.5 pr-3">
                      <span className="font-medium">{r.workflow.name}</span>{' '}
                      <Badge tone={RISK[r.workflow.risk_level].tone} className="ml-1">
                        {RISK[r.workflow.risk_level].label}
                      </Badge>
                      {r.requested_via === 'copilot' && (
                        <Badge tone="ai" className="ml-1">
                          From Copilot
                        </Badge>
                      )}
                    </td>
                    <td className="max-w-72 truncate py-2.5 pr-3 text-text-muted">{paramsSummary(r.params)}</td>
                    <td className="py-2.5 pr-3 text-text-muted">{r.requested_by.full_name}</td>
                    <td className="py-2.5 pr-3">
                      <Badge tone={REQUEST_STATUS[r.status].tone}>{r.auto_approved ? 'Auto-approved (read-only)' : REQUEST_STATUS[r.status].label}</Badge>
                    </td>
                    <td className="py-2.5 pr-3">
                      {r.execution ? <Badge tone={EXECUTION_STATUS[r.execution.status].tone}>{EXECUTION_STATUS[r.execution.status].label}</Badge> : <span className="text-xs text-text-subtle">-</span>}
                    </td>
                    <td className="py-2.5 whitespace-nowrap text-text-muted" title={dateTime(r.created_at)}>
                      {relativeTime(r.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {requests.hasNextPage && (
              <div className="mt-4 flex justify-center">
                <Button variant="secondary" disabled={requests.isFetchingNextPage} onClick={() => void requests.fetchNextPage()}>
                  {requests.isFetchingNextPage ? 'Loading…' : 'Load more'}
                </Button>
              </div>
            )}
          </div>
        )}
      </div>
    </Card>
  )
}

export function EnvironmentPage() {
  const { can } = useAuth()
  const toast = useToast()
  const queryClient = useQueryClient()
  const [confirm, setConfirm] = useState(false)
  const env = useQuery({ queryKey: ['automation', 'environment'], queryFn: () => api.get<SimEnvironment>('/automation/environment') })
  const reset = useMutation({
    mutationFn: () => api.post<{ accounts: number; hosts: number; printers: number }>('/automation/environment/reset'),
    onSuccess: (c) => {
      setConfirm(false)
      toast.success(`Simulated environment reset: ${c.accounts} accounts, ${c.hosts} hosts, ${c.printers} printers.`)
      void queryClient.invalidateQueries({ queryKey: ['automation'] })
    },
    onError: toast.error,
  })
  if (env.isPending) return <LoadingBlock rows={6} />
  if (env.isError) return <ErrorState error={env.error} onRetry={() => void env.refetch()} />
  const { accounts, hosts, printers } = env.data

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-3xl text-sm text-text-muted">
          This is the state workflows act on. Accounts mirror the platform&apos;s users; hosts and printers are fictional. Use it to check that an approved run did what it said.
        </p>
        <div className="flex items-center gap-2">
          <HonestyLabel kind="simulated" />
          <HonestyLabel kind="synthetic" />
          {can('automation.configure') && (
            <Button variant="secondary" size="sm" onClick={() => setConfirm(true)}>
              Reset to starting state
            </Button>
          )}
        </div>
      </div>
      <div className="grid gap-5 xl:grid-cols-[2fr_1fr]">
        <Card className="rounded-panel">
          <h2 className="mb-3 font-semibold">Directory accounts ({accounts.length})</h2>
          <div className="max-h-[32rem] overflow-auto">
            <table className="w-full text-left text-sm">
              <thead className="sticky top-0 bg-surface text-xs text-text-muted">
                <tr className="border-b border-border">
                  <th scope="col" className="py-2 pr-3 font-medium">Account</th>
                  <th scope="col" className="py-2 pr-3 font-medium">State</th>
                  <th scope="col" className="py-2 pr-3 font-medium">Failed sign-ins</th>
                  <th scope="col" className="py-2 font-medium">Groups</th>
                </tr>
              </thead>
              <tbody>
                {accounts.map((a) => (
                  <tr key={a.email} className="border-b border-border/60 last:border-0">
                    <td className="py-2 pr-3">
                      <span className="block font-medium">{a.display_name}</span>
                      <span className="text-xs text-text-muted">{a.email}</span>
                    </td>
                    <td className="py-2 pr-3">
                      {a.disabled ? <Badge tone="danger">Disabled</Badge> : a.locked ? <Badge tone="warning">Locked</Badge> : <Badge tone="success">Active</Badge>}
                      {a.password_reset_at && (
                        <Badge tone="primary" className="ml-1">
                          Must change password
                        </Badge>
                      )}
                    </td>
                    <td className="py-2 pr-3 text-text-muted">{a.failed_sign_ins}</td>
                    <td className="py-2 text-xs text-text-muted">{a.groups.join(', ')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
        <div className="space-y-5">
          <Card className="rounded-panel">
            <h2 className="mb-3 font-semibold">Hosts</h2>
            <ul className="space-y-3 text-sm">
              {hosts.map((h) => (
                <li key={h.name}>
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono">{h.name}</span>
                    <Badge tone={h.online ? 'success' : 'danger'}>{h.online ? 'Online' : 'Offline'}</Badge>
                  </div>
                  <p className="mt-1 text-xs text-text-muted">
                    {Object.entries(h.services)
                      .map(([s, st]) => `${s}: ${st}`)
                      .join(' · ')}
                  </p>
                </li>
              ))}
            </ul>
          </Card>
          <Card className="rounded-panel">
            <h2 className="mb-3 font-semibold">Printers</h2>
            <ul className="space-y-2 text-sm">
              {printers.map((p) => (
                <li key={p.name} className="flex items-center justify-between gap-2">
                  <span>
                    <span className="font-mono">{p.name}</span>
                    <span className="block text-xs text-text-muted">{p.location}</span>
                  </span>
                  <span className="text-right text-xs">
                    <Badge tone={p.status === 'ready' ? 'success' : 'warning'}>{p.status}</Badge>
                    <span className="mt-1 block text-text-muted">{p.queued_jobs} queued</span>
                  </span>
                </li>
              ))}
            </ul>
          </Card>
        </div>
      </div>
      <Dialog
        open={confirm}
        onClose={() => setConfirm(false)}
        title="Reset the simulated environment?"
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirm(false)}>
              Cancel
            </Button>
            <Button variant="danger" disabled={reset.isPending} onClick={() => reset.mutate()}>
              {reset.isPending ? 'Resetting…' : 'Reset'}
            </Button>
          </>
        }
      >
        <p className="text-sm text-text-muted">
          All simulated accounts, hosts and printers go back to their starting state. Requests and their audit history are kept. This is recorded in the audit log.
        </p>
      </Dialog>
      <p className="text-xs text-text-subtle">
        Want to change something? <Link to="/automation/new" className="text-primary-soft hover:underline">Request a workflow</Link>.
      </p>
    </div>
  )
}
