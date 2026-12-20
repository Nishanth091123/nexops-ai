import type { LucideIcon } from 'lucide-react'
import { ArrowDownRight, ArrowUpRight, Minus } from 'lucide-react'
import { Link } from 'react-router'
import { Area, AreaChart, ResponsiveContainer } from 'recharts'
import { changePercent } from '../../lib/format'
import { cn } from '../../lib/cn'
import type { Kpi } from '../../lib/types'

const ACCENTS = {
  primary: { card: 'from-primary/25 to-surface', icon: 'from-primary to-primary-strong', stroke: 'var(--color-primary)' },
  success: { card: 'from-success/20 to-surface', icon: 'from-success to-teal', stroke: 'var(--color-success)' },
  warning: { card: 'from-warning/20 to-surface', icon: 'from-warning to-danger', stroke: 'var(--color-warning)' },
  ai: { card: 'from-ai/25 to-surface', icon: 'from-ai to-ai-strong', stroke: 'var(--color-ai)' },
  teal: { card: 'from-teal/20 to-surface', icon: 'from-teal to-primary', stroke: 'var(--color-teal)' },
} as const

interface KpiCardProps {
  label: string
  kpi: Kpi
  icon: LucideIcon
  accent: keyof typeof ACCENTS
  lowerIsBetter?: boolean
  series?: number[]
  /** Drill-down: the card opens this filtered ticket list. */
  to?: string
}

function formatValue(kpi: Kpi): string {
  if (kpi.value === null) return '—'
  switch (kpi.unit) {
    case 'percent':
      return `${kpi.value.toFixed(1)}%`
    case 'hours':
      return `${kpi.value.toFixed(1)}h`
    case 'score':
      return kpi.value.toFixed(2)
    default:
      return kpi.value.toLocaleString()
  }
}

export function KpiCard({ label, kpi, icon: Icon, accent, lowerIsBetter = false, series, to }: KpiCardProps) {
  const change = kpi.unit === 'percent' && kpi.value !== null && kpi.previous !== null ? kpi.value - kpi.previous : changePercent(kpi.value, kpi.previous)
  const good = change === null || change === 0 ? null : lowerIsBetter ? change < 0 : change > 0
  const Arrow = change === null || Math.abs(change) < 0.05 ? Minus : change > 0 ? ArrowUpRight : ArrowDownRight
  const a = ACCENTS[accent]
  const body = (
    <>
      <div className="flex items-start gap-3">
        <span aria-hidden className={cn('grid size-11 shrink-0 place-items-center rounded-full bg-gradient-to-br text-white shadow-lg', a.icon)}>
          <Icon className="size-5" />
        </span>
        <div className="min-w-0">
          <p className="text-2xl font-semibold tabular-nums">
            {formatValue(kpi)}
            {kpi.unit === 'score' && kpi.value !== null && <span className="text-sm text-text-muted">/5</span>}
          </p>
          <p className="truncate text-sm text-text-muted">{label}</p>
        </div>
      </div>
      <div className="mt-3 flex items-end justify-between gap-2">
        <p
          className={cn('inline-flex items-center gap-1 text-xs font-medium', good === null ? 'text-text-muted' : good ? 'text-success' : 'text-danger-soft')}
          title="Compared with the previous period of the same length"
        >
          <Arrow className="size-3.5" />
          {change === null ? 'No previous data' : `${Math.abs(change).toFixed(1)}${kpi.unit === 'percent' ? ' pts' : '%'} vs previous`}
        </p>
        {series && series.length > 1 && (
          <div className="h-8 w-20" aria-hidden>
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={series.map((v, i) => ({ i, v }))}>
                <Area type="monotone" dataKey="v" stroke={a.stroke} fill={a.stroke} fillOpacity={0.15} strokeWidth={1.5} isAnimationActive={false} />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
    </>
  )
  const cls = cn('relative block overflow-hidden rounded-panel border border-border bg-gradient-to-br p-4 transition-transform hover:-translate-y-0.5', a.card, to && 'hover:border-primary/60')
  return to ? (
    <Link to={to} className={cls} aria-label={`${label}: open the matching tickets`}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  )
}
