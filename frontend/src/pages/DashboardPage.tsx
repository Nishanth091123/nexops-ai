import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { Activity, AlertTriangle, BrainCircuit, CheckCircle2, Clock, Download, FolderOpen, Inbox, PlusCircle, Star, Ticket, UserCheck, Workflow } from 'lucide-react'
import { api, download } from '../lib/api'
import { useAuth } from '../lib/auth'
import { relativeTime } from '../lib/format'
import { useToast } from '../lib/toast'
import type { ActivityItem, CategoryShare, DashboardSummary, Page, TicketSummary, TrendPoint, WorkloadRow } from '../lib/types'
import { Card } from '../components/ui/Card'
import { Button } from '../components/ui/Button'
import { HonestyLabel } from '../components/ui/Badge'
import { Select } from '../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock, Skeleton } from '../components/ui/States'
import { KpiCard } from '../components/dashboard/KpiCard'
import { CategoryChart, TrendChart } from '../components/dashboard/Charts'
import { CriticalBanner } from '../components/dashboard/CriticalBanner'
import { OPEN_STATUSES } from '../lib/tickets'
import { useNow } from '../lib/useNow'
import type { Category } from '../lib/types'
import { TicketTable } from '../components/tickets/TicketTable'
import { PriorityBadge, RiskBadge } from '../components/tickets/TicketBadges'
import type { SlaRiskList } from '../lib/predictions'
import { paramsSummary, RISK, type ApprovalRequest } from '../lib/automation'
import { Badge } from '../components/ui/Badge'
import { cn } from '../lib/cn'

type Range = '7d' | '30d' | '90d'
const RANGE_LABEL: Record<Range, string> = { '7d': 'Last 7 days', '30d': 'Last 30 days', '90d': 'Last 90 days' }

function Panel({ title, icon: Icon, action, children, className }: { title: string; icon: typeof Ticket; action?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <Card className={cn('rounded-panel', className)}>
      <div className="mb-4 flex items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-semibold">
          <Icon aria-hidden className="size-5 text-primary-soft" /> {title}
        </h2>
        {action}
      </div>
      {children}
    </Card>
  )
}

const ACTIVITY_ICON: Record<ActivityItem['kind'], typeof Ticket> = {
  ticket_created: PlusCircle,
  ticket_resolved: CheckCircle2,
  ticket_escalated: AlertTriangle,
  approval_requested: UserCheck,
  automation_executed: Activity,
}

export function DashboardPage() {
  const { user, can } = useAuth()
  const navigate = useNavigate()
  const toast = useToast()
  const [range, setRange] = useState<Range>('30d')
  const [exporting, setExporting] = useState(false)
  const [today] = useState(() => new Date().toLocaleDateString('en', { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' }))

  const summary = useQuery({ queryKey: ['dashboard', 'summary', range], queryFn: () => api.get<DashboardSummary>('/dashboard/summary', { range }) })
  const trends = useQuery({ queryKey: ['dashboard', 'trends', range], queryFn: () => api.get<TrendPoint[]>('/dashboard/trends', { range }) })
  const categories = useQuery({ queryKey: ['dashboard', 'categories', range], queryFn: () => api.get<CategoryShare[]>('/dashboard/categories', { range }) })
  const workload = useQuery({ queryKey: ['dashboard', 'workload'], queryFn: () => api.get<WorkloadRow[]>('/dashboard/workload') })
  const activity = useQuery({ queryKey: ['dashboard', 'activity'], queryFn: () => api.get<ActivityItem[]>('/dashboard/activity', { limit: 8 }) })
  const recent = useQuery({ queryKey: ['tickets', 'recent'], queryFn: () => api.get<Page<TicketSummary>>('/tickets', { limit: 6 }) })
  const categoryList = useQuery({ queryKey: ['categories'], queryFn: () => api.get<Category[]>('/ticket-categories') })
  // Drill-down targets: every card and chart opens the ticket list with the same filter.
  const now = useNow(3_600_000)
  const since = `created_from=${encodeURIComponent(new Date(now - { '7d': 7, '30d': 30, '90d': 90 }[range] * 86_400_000).toISOString())}`
  const openQs = OPEN_STATUSES.map((st) => `status=${st}`).join('&')
  const openCategory = (name: string) => {
    const id = categoryList.data?.find((c) => c.name === name)?.id
    void navigate(id ? `/tickets?category_id=${id}&${since}` : `/tickets?${since}`)
  }

  const exportCsv = async () => {
    setExporting(true)
    try {
      await download('/analytics/export', { format: 'csv', range }, `nexops-tickets-${range}.csv`)
      toast.success('Export downloaded.')
    } catch (err) {
      toast.error(err)
    } finally {
      setExporting(false)
    }
  }

  const firstName = user?.full_name.split(' ')[0] ?? ''
  const s = summary.data
  const created = trends.data?.map((t) => t.created)
  const resolved = trends.data?.map((t) => t.resolved)

  return (
    <div className="mx-auto max-w-[1400px] space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold">Welcome back, {firstName}</h1>
          <p className="text-sm text-text-muted">Management console: every card, chart and number opens the tickets behind it.</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {s?.contains_synthetic && <HonestyLabel kind="synthetic" />}
          <span className="text-sm text-text-muted">{today}</span>
          <Select aria-label="Date range" value={range} onChange={(e) => setRange(e.target.value as Range)} className="w-40">
            {Object.entries(RANGE_LABEL).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </Select>
          {can('analytics.view') && (
            <Button variant="secondary" onClick={() => void exportCsv()} disabled={exporting}>
              <Download className="size-4" /> {exporting ? 'Exporting…' : 'Export CSV'}
            </Button>
          )}
        </div>
      </div>

      <CriticalBanner />

      {summary.isError ? (
        <Card>
          <ErrorState error={summary.error} onRetry={() => void summary.refetch()} />
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-6">
          {!s
            ? Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-32 rounded-panel" />)
            : (
              <>
                <KpiCard label="Total tickets" kpi={s.total} icon={Ticket} accent="primary" series={created} to={`/tickets?${since}`} />
                <KpiCard label="Open now" kpi={s.open} icon={FolderOpen} accent="teal" lowerIsBetter to={`/tickets?${openQs}&view=open`} />
                <KpiCard label="Resolved" kpi={s.resolved} icon={CheckCircle2} accent="success" series={resolved} to={`/tickets?status=resolved&status=closed&${since}`} />
                <KpiCard label="Avg resolution" kpi={s.avg_resolution_hours} icon={Clock} accent="warning" lowerIsBetter to={`/tickets?status=resolved&status=closed&${since}`} />
                <KpiCard label="SLA compliance" kpi={s.sla_compliance} icon={UserCheck} accent="success" to={`/tickets?sla=breached&${since}`} />
                <KpiCard label="Satisfaction" kpi={s.satisfaction} icon={Star} accent="ai" to={`/tickets?status=resolved&status=closed&${since}`} />
              </>
            )}
        </div>
      )}

      <div className="grid gap-6 xl:grid-cols-5">
        <Panel title="Ticket analytics" icon={Activity} className="xl:col-span-3">
          {trends.isLoading ? <Skeleton className="h-64" /> : trends.isError ? <ErrorState error={trends.error} onRetry={() => void trends.refetch()} /> : <TrendChart data={trends.data ?? []} />}
        </Panel>
        <Panel title="Issue categories" icon={FolderOpen} className="xl:col-span-2">
          {categories.isLoading ? (
            <Skeleton className="h-44" />
          ) : categories.isError ? (
            <ErrorState error={categories.error} onRetry={() => void categories.refetch()} />
          ) : categories.data?.length ? (
            <CategoryChart data={categories.data} onSelect={openCategory} />
          ) : (
            <EmptyState title="No tickets in this range" />
          )}
        </Panel>
      </div>

      <div className="grid gap-6 xl:grid-cols-5">
        <Panel
          title="Recent tickets"
          icon={Ticket}
          className="xl:col-span-3"
          action={
            <Link to="/tickets" className="text-sm text-primary-soft hover:underline">
              View all →
            </Link>
          }
        >
          {recent.isLoading ? <LoadingBlock rows={5} /> : recent.isError ? <ErrorState error={recent.error} onRetry={() => void recent.refetch()} /> : recent.data?.items.length ? <TicketTable tickets={recent.data.items} compact /> : <EmptyState title="No tickets yet" />}
        </Panel>
        <Panel
          title="Team workload"
          icon={UserCheck}
          className="xl:col-span-2"
          action={
            <Link to="/manage/departments" className="text-sm text-primary-soft hover:underline">
              Departments & teams →
            </Link>
          }
        >
          {workload.isLoading ? (
            <LoadingBlock rows={5} />
          ) : workload.isError ? (
            <ErrorState error={workload.error} onRetry={() => void workload.refetch()} />
          ) : (
            <WorkloadList rows={workload.data ?? []} />
          )}
        </Panel>
      </div>

      {(can('analytics.view') || can('automation.request')) && (
        <div className="grid gap-6 xl:grid-cols-5">
          {can('analytics.view') && <RiskPanel />}
          {can('automation.request') && <ApprovalsPanel />}
        </div>
      )}

      <div className="grid gap-6 xl:grid-cols-5">
        <Panel title="Quick actions" icon={PlusCircle} className="self-start xl:col-span-3">
          <div className="grid gap-3 sm:grid-cols-2 2xl:grid-cols-4">
            <Button size="lg" onClick={() => void navigate('/tickets/new')}>
              <PlusCircle className="size-4" /> Create ticket
            </Button>
            <Button size="lg" variant="ai" onClick={() => void navigate('/tickets?assignee_id=none&status=new')}>
              <Inbox className="size-4" /> Unassigned queue
            </Button>
            <Button size="lg" className="bg-success/80 hover:bg-success" onClick={() => void navigate('/tickets?assignee_id=me')}>
              <UserCheck className="size-4" /> My assigned
            </Button>
            <Button size="lg" className="bg-warning/80 hover:bg-warning" onClick={() => void navigate('/tickets?sla=at_risk')}>
              <AlertTriangle className="size-4" /> SLA at risk
            </Button>
          </div>
        </Panel>
        <Panel title="Recent activity" icon={Activity} className="xl:col-span-2">
          {activity.isLoading ? (
            <LoadingBlock rows={4} />
          ) : activity.isError ? (
            <ErrorState error={activity.error} onRetry={() => void activity.refetch()} />
          ) : activity.data?.length ? (
            <ul className="space-y-3">
              {activity.data.map((a, i) => {
                const Icon = ACTIVITY_ICON[a.kind]
                return (
                  <li key={`${a.kind}-${a.created_at}-${i}`} className="flex gap-3 text-sm">
                    <Icon aria-hidden className={cn('mt-0.5 size-4 shrink-0', a.kind === 'ticket_escalated' ? 'text-warning' : a.kind === 'ticket_resolved' ? 'text-success' : 'text-primary-soft')} />
                    <div className="min-w-0 flex-1">
                      {a.ticket_id ? (
                        <Link to={`/tickets/${a.ticket_id}`} className="line-clamp-1 hover:underline">
                          {a.title}
                        </Link>
                      ) : (
                        <p className="line-clamp-1">{a.title}</p>
                      )}
                      <p className="text-xs text-text-muted">
                        {a.actor?.full_name ?? 'System'} · {relativeTime(a.created_at)}
                      </p>
                    </div>
                  </li>
                )
              })}
            </ul>
          ) : (
            <EmptyState title="No activity yet" />
          )}
        </Panel>
      </div>
    </div>
  )
}

function WorkloadList({ rows }: { rows: WorkloadRow[] }) {
  const engineers = rows.filter((r) => r.kind === 'engineer')
  const max = Math.max(1, ...engineers.map((r) => r.open))
  if (!engineers.length) return <EmptyState title="No engineers yet" />
  return (
    <ul className="space-y-3">
      {engineers.slice(0, 7).map((r) => (
        <li key={r.name} className="text-sm">
          <div className="flex items-center justify-between">
            <span>{r.name}</span>
            <span className="text-xs text-text-muted tabular-nums">
              {r.open} open{r.at_risk ? ` · ${r.at_risk} at risk` : ''}
            </span>
          </div>
          <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-surface-2" aria-hidden>
            <div className="h-full rounded-full bg-gradient-to-r from-primary to-ai" style={{ width: `${(r.open / max) * 100}%` }} />
          </div>
        </li>
      ))}
    </ul>
  )
}

function RiskPanel() {
  const risk = useQuery({
    queryKey: ['predictions', 'sla-risk', 'dashboard'],
    queryFn: () => api.get<SlaRiskList>('/predictions/sla-risk', { limit: 6 }),
    refetchInterval: 60_000,
  })
  return (
    <Panel
      title="Predicted SLA breaches"
      icon={BrainCircuit}
      className="xl:col-span-3"
      action={risk.data?.model_state === 'ready' ? <HonestyLabel kind="synthetic" /> : undefined}
    >
      {risk.isLoading ? (
        <LoadingBlock rows={4} />
      ) : risk.isError ? (
        <ErrorState error={risk.error} onRetry={() => void risk.refetch()} />
      ) : risk.data?.model_state === 'not_trained' ? (
        <EmptyState title="No SLA model trained yet">An administrator can train it with make train. Until then no risk scores are shown.</EmptyState>
      ) : risk.data?.items.length ? (
        <>
          <ul className="divide-y divide-border/60">
            {risk.data.items.map((i) => (
              <li key={i.ticket.id} className="flex items-center gap-3 py-2 text-sm">
                <RiskBadge score={i.score} threshold={risk.data.threshold ?? 0.3} />
                <Link to={`/tickets/${i.ticket.id}`} className="min-w-0 flex-1 hover:underline">
                  <span className="mr-2 font-mono text-xs text-text-muted">{i.ticket.number}</span>
                  <span className="line-clamp-1 inline">{i.ticket.title}</span>
                </Link>
                <PriorityBadge priority={i.ticket.priority} short />
                <span className="hidden max-w-48 truncate text-xs text-text-muted md:inline" title={i.top_features.map((f) => f.feature).join(', ')}>
                  {i.top_features[0]?.feature}
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-text-subtle">
            Probability of missing the resolution SLA from {risk.data.model ? `${risk.data.model.name} v${risk.data.model.version}` : 'the model'}. Re-scored every 5 minutes.
          </p>
        </>
      ) : (
        <EmptyState title="No open tickets to score" />
      )}
    </Panel>
  )
}

function ApprovalsPanel() {
  const { can } = useAuth()
  const approver = can('automation.approve')
  const pending = useQuery({
    queryKey: ['automation', 'requests', 'dashboard', approver],
    queryFn: () => api.get<Page<ApprovalRequest>>('/automation/requests', { status: 'pending', limit: 5, mine: approver ? undefined : true }),
    refetchInterval: 30_000,
  })
  return (
    <Panel
      title={approver ? 'Waiting for approval' : 'My automation requests'}
      icon={Workflow}
      className="xl:col-span-2"
      action={
        <Link to="/automation" className="text-sm text-primary-soft hover:underline">
          Open →
        </Link>
      }
    >
      {pending.isLoading ? (
        <LoadingBlock rows={3} />
      ) : pending.isError ? (
        <ErrorState error={pending.error} onRetry={() => void pending.refetch()} />
      ) : pending.data?.items.length ? (
        <ul className="space-y-3">
          {pending.data.items.map((r) => (
            <li key={r.id} className="text-sm">
              <Link to={`/automation/requests/${r.id}`} className="font-medium hover:underline">
                {r.workflow.name}
              </Link>{' '}
              <Badge tone={RISK[r.workflow.risk_level].tone}>{RISK[r.workflow.risk_level].label}</Badge>
              <p className="truncate text-xs text-text-muted">
                {paramsSummary(r.params)} · {r.requested_by.full_name} · {relativeTime(r.created_at)}
              </p>
            </li>
          ))}
        </ul>
      ) : (
        <EmptyState title="Nothing pending" />
      )}
    </Panel>
  )
}
