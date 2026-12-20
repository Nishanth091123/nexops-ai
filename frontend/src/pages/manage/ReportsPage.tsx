import { useState } from 'react'
import { Link } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { Download, FileText } from 'lucide-react'
import { api, download } from '../../lib/api'
import { dateTime } from '../../lib/format'
import { useToast } from '../../lib/toast'
import { minutesLabel, type ResolutionReport } from '../../lib/work'
import { Button } from '../../components/ui/Button'
import { Card } from '../../components/ui/Card'
import { Input, Select } from '../../components/ui/Field'
import { EmptyState, ErrorState, LoadingBlock } from '../../components/ui/States'

/** Management reports written by engineers when they resolve tickets: issue, root cause, fix, parts, time. */
export function ReportsPage() {
  const toast = useToast()
  const [days, setDays] = useState('30')
  const [q, setQ] = useState('')
  const [exporting, setExporting] = useState(false)
  const reports = useQuery({ queryKey: ['reports', days], queryFn: () => api.get<ResolutionReport[]>('/reports', { days, limit: 200 }) })
  const needle = q.trim().toLowerCase()
  const rows = (reports.data ?? []).filter(
    (r) => !needle || [r.ticket.number, r.ticket.title, r.summary, r.root_cause, r.fix, r.assignment_group, r.author?.full_name].some((v) => v?.toLowerCase().includes(needle)),
  )
  const totalMinutes = rows.reduce((sum, r) => sum + (r.time_spent_minutes ?? 0), 0)
  const exportCsv = async () => {
    setExporting(true)
    try {
      await download('/reports/export', { days }, `praganyadesk-reports-${days}d.csv`)
      toast.success('Reports downloaded.')
    } catch (err) {
      toast.error(err)
    } finally {
      setExporting(false)
    }
  }
  return (
    <div className="mx-auto max-w-[1400px] space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Management reports</h1>
          <p className="text-sm text-text-muted">What broke, why, how it was fixed, parts used and time spent, from each engineer's report.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Select aria-label="Period" className="w-40" value={days} onChange={(e) => setDays(e.target.value)}>
            <option value="7">Last 7 days</option>
            <option value="30">Last 30 days</option>
            <option value="90">Last 90 days</option>
            <option value="365">Last 12 months</option>
          </Select>
          <Button variant="secondary" disabled={exporting} onClick={() => void exportCsv()}>
            <Download className="size-4" /> {exporting ? 'Exporting…' : 'Export CSV'}
          </Button>
        </div>
      </div>
      <Card className="p-4">
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <Input aria-label="Search reports" placeholder="Search number, issue, cause, fix, team…" value={q} onChange={(e) => setQ(e.target.value)} className="max-w-md" />
          <span className="text-sm text-text-muted">
            {rows.length} report{rows.length === 1 ? '' : 's'} · {minutesLabel(totalMinutes)} total engineer time
          </span>
        </div>
        {reports.isLoading ? (
          <LoadingBlock rows={6} />
        ) : reports.isError ? (
          <ErrorState error={reports.error} onRetry={() => void reports.refetch()} />
        ) : !rows.length ? (
          <EmptyState title="No reports yet">Engineers fill in the Management report tab on a ticket when they resolve it.</EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-left text-sm">
              <thead className="text-xs text-text-muted uppercase">
                <tr className="border-b border-border">
                  <th className="py-2 pr-3">Ticket</th>
                  <th className="py-2 pr-3">Issue</th>
                  <th className="py-2 pr-3">Root cause</th>
                  <th className="py-2 pr-3">Fix</th>
                  <th className="py-2 pr-3">Parts</th>
                  <th className="py-2 pr-3">Time</th>
                  <th className="py-2">Engineer</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className="border-b border-border/50 align-top" data-testid="report-row">
                    <td className="py-2 pr-3">
                      <Link to={`/tickets/${r.ticket.id}`} className="hover:underline">
                        <span className="flex items-center gap-1 font-mono text-xs text-text-muted">
                          <FileText className="size-3" /> {r.ticket.number}
                        </span>
                        <span className="line-clamp-2">{r.ticket.title}</span>
                      </Link>
                    </td>
                    <td className="max-w-64 py-2 pr-3">{r.summary}</td>
                    <td className="max-w-56 py-2 pr-3 text-text-muted">{r.root_cause ?? '—'}</td>
                    <td className="max-w-64 py-2 pr-3">{r.fix}</td>
                    <td className="py-2 pr-3 text-text-muted">{r.parts_used ?? '—'}</td>
                    <td className="py-2 pr-3 tabular-nums">{minutesLabel(r.time_spent_minutes)}</td>
                    <td className="py-2">
                      {r.author?.full_name ?? '—'}
                      <span className="block text-xs text-text-subtle">
                        {r.assignment_group ?? ''} · {dateTime(r.updated_at)}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  )
}
