import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { Activity, AlertTriangle, CheckCircle2, Clock, Download, FolderOpen, Inbox, PlusCircle, Star, Ticket, UserCheck } from 'lucide-react'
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
import { TicketTable } from '../components/tickets/TicketTable'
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
          <p className="text-sm text-text-muted">Here is what is happening with IT support today.</p>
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
                <KpiCard label="Total tickets" kpi={s.total} icon={Ticket} accent="primary" series={created} />
                <KpiCard label="Open now" kpi={s.open} icon={FolderOpen} accent="teal" lowerIsBetter />
                <KpiCard label="Resolved" kpi={s.resolved} icon={CheckCircle2} accent="success" series={resolved} />
                <KpiCard label="Avg resolution" kpi={s.avg_resolution_hours} icon={Clock} accent="warning" lowerIsBetter />
                <KpiCard label="SLA compliance" kpi={s.sla_compliance} icon={UserCheck} accent="success" />
                <KpiCard label="Satisfaction" kpi={s.satisfaction} icon={Star} accent="ai" />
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
            <CategoryChart data={categories.data} />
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
        <Panel title="Team workload" icon={UserCheck} className="xl:col-span-2">
          {workload.isLoading ? (
            <LoadingBlock rows={5} />
          ) : workload.isError ? (
            <ErrorState error={workload.error} onRetry={() => void workload.refetch()} />
          ) : (
            <WorkloadList rows={workload.data ?? []} />
          )}
        </Panel>
      </div>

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
