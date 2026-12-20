import { useState } from 'react'
import { Link } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { Building2, Users } from 'lucide-react'
import { api } from '../../lib/api'
import { OPEN_STATUSES } from '../../lib/tickets'
import type { BreakdownRow, DashboardBreakdown } from '../../lib/work'
import { cn } from '../../lib/cn'
import { Card } from '../../components/ui/Card'
import { Select } from '../../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock } from '../../components/ui/States'

const OPEN = OPEN_STATUSES.map((s) => `status=${s}`).join('&')

/** Department and support-team view for managers. Every number opens the matching ticket list. */
export function DepartmentsViewPage() {
  const [range, setRange] = useState('30d')
  const data = useQuery({ queryKey: ['dashboard', 'breakdown', range], queryFn: () => api.get<DashboardBreakdown>('/dashboard/breakdown', { range }) })
  return (
    <div className="mx-auto max-w-[1400px] space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Departments & teams</h1>
          <p className="text-sm text-text-muted">Open work by the department that raised it and by the IT team handling it. Click a number to see those tickets.</p>
        </div>
        <Select aria-label="Resolved in" className="w-44" value={range} onChange={(e) => setRange(e.target.value)}>
          <option value="7d">Resolved: last 7 days</option>
          <option value="30d">Resolved: last 30 days</option>
          <option value="90d">Resolved: last 90 days</option>
        </Select>
      </div>
      {data.isLoading ? (
        <LoadingBlock rows={8} />
      ) : data.isError ? (
        <Card>
          <ErrorState error={data.error} onRetry={() => void data.refetch()} />
        </Card>
      ) : (
        <div className="grid gap-5 xl:grid-cols-2">
          <Breakdown title="By department (who raised it)" icon={Building2} rows={data.data?.departments ?? []} param="department_id" />
          <Breakdown title="By IT team (who is fixing it)" icon={Users} rows={data.data?.groups ?? []} param="group_id" />
        </div>
      )}
    </div>
  )
}

function Breakdown({ title, icon: Icon, rows, param }: { title: string; icon: typeof Users; rows: BreakdownRow[]; param: string }) {
  const cell = (r: BreakdownRow, value: number, extra: string, tone?: string) => (
    <td className="py-2 pr-3 text-right tabular-nums">
      <Link to={`/tickets?${param}=${r.id}&${extra}`} className={cn('rounded px-1.5 py-0.5 hover:bg-surface-2 hover:underline', value > 0 && tone)}>
        {value}
      </Link>
    </td>
  )
  return (
    <Card className="rounded-panel">
      <h2 className="mb-3 flex items-center gap-2 font-semibold">
        <Icon className="size-5 text-primary-soft" /> {title}
      </h2>
      {!rows.length ? (
        <EmptyState title="Nothing to show" />
      ) : (
        <table className="w-full text-sm">
          <thead className="text-xs text-text-muted uppercase">
            <tr className="border-b border-border">
              <th className="py-2 pr-3 text-left">Name</th>
              <th className="py-2 pr-3 text-right">Open</th>
              <th className="py-2 pr-3 text-right">P1</th>
              <th className="py-2 pr-3 text-right">At risk</th>
              <th className="py-2 pr-3 text-right">Breached</th>
              <th className="py-2 pr-3 text-right">Resolved</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className="border-b border-border/50" data-testid="breakdown-row">
                <td className="py-2 pr-3">{r.name}</td>
                {cell(r, r.open, OPEN)}
                {cell(r, r.p1_open, `priority=P1&${OPEN}`, 'text-danger-soft font-semibold')}
                {cell(r, r.at_risk, `sla=at_risk&${OPEN}`, 'text-warning')}
                {cell(r, r.breached, `sla=breached&${OPEN}`, 'text-danger-soft')}
                {cell(r, r.resolved, 'status=resolved&status=closed')}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  )
}
