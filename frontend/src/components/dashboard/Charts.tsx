import { Area, AreaChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { CategoryShare, TrendPoint } from '../../lib/types'

const tooltipStyle = {
  background: 'var(--color-surface-2)',
  border: '1px solid var(--color-border)',
  borderRadius: 8,
  color: 'var(--color-text)',
  fontSize: 12,
}

const shortDate = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString('en', { month: 'short', day: 'numeric', timeZone: 'UTC' })

export function TrendChart({ data }: { data: TrendPoint[] }) {
  return (
    <div className="h-64" role="img" aria-label="Tickets created and resolved per day">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ left: -16, right: 8, top: 8 }}>
          <defs>
            <linearGradient id="gCreated" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--color-primary)" stopOpacity={0.45} />
              <stop offset="100%" stopColor="var(--color-primary)" stopOpacity={0} />
            </linearGradient>
            <linearGradient id="gResolved" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--color-success)" stopOpacity={0.35} />
              <stop offset="100%" stopColor="var(--color-success)" stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke="var(--color-border)" strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="date" tickFormatter={shortDate} stroke="var(--color-text-muted)" fontSize={11} tickLine={false} axisLine={false} minTickGap={24} />
          <YAxis stroke="var(--color-text-muted)" fontSize={11} tickLine={false} axisLine={false} allowDecimals={false} />
          <Tooltip contentStyle={tooltipStyle} labelFormatter={(v) => shortDate(String(v))} />
          <Legend verticalAlign="top" align="right" height={28} iconType="circle" wrapperStyle={{ fontSize: 12 }} />
          <Area type="monotone" dataKey="created" name="Created" stroke="var(--color-primary)" fill="url(#gCreated)" strokeWidth={2} />
          <Area type="monotone" dataKey="resolved" name="Resolved" stroke="var(--color-success)" fill="url(#gResolved)" strokeWidth={2} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  )
}

const PALETTE = ['var(--color-primary)', 'var(--color-success)', 'var(--color-warning)', 'var(--color-ai)', 'var(--color-teal)', 'var(--color-danger)', 'var(--color-text-muted)']

export function CategoryChart({ data, onSelect }: { data: CategoryShare[]; onSelect?: (category: string) => void }) {
  const total = data.reduce((s, d) => s + d.count, 0)
  return (
    <div className="flex flex-col items-center gap-4 sm:flex-row">
      <div className="relative size-44 shrink-0" role="img" aria-label="Share of tickets by category">
        <ResponsiveContainer width="100%" height="100%">
          <PieChart>
            <Pie
              data={data}
              dataKey="count"
              nameKey="category"
              innerRadius="62%"
              outerRadius="100%"
              paddingAngle={2}
              stroke="none"
              className={onSelect ? 'cursor-pointer' : undefined}
              onClick={(_, index) => { const d = data[index]; if (d) onSelect?.(d.category) }}
            >
              {data.map((d, i) => (
                <Cell key={d.category} fill={PALETTE[i % PALETTE.length]} />
              ))}
            </Pie>
            <Tooltip contentStyle={tooltipStyle} />
          </PieChart>
        </ResponsiveContainer>
        <div className="pointer-events-none absolute inset-0 grid place-items-center text-center">
          <div>
            <p className="text-2xl font-semibold tabular-nums">{total.toLocaleString()}</p>
            <p className="text-xs text-text-muted">Tickets</p>
          </div>
        </div>
      </div>
      <ul className="w-full space-y-2 text-sm">
        {data.map((d, i) => (
          <li key={d.category}>
            <button
              type="button"
              disabled={!onSelect}
              onClick={() => onSelect?.(d.category)}
              className="flex w-full items-center gap-2 rounded px-1 text-left enabled:hover:bg-surface-2"
              title={onSelect ? `Show ${d.category} tickets` : undefined}
            >
              <span aria-hidden className="size-2.5 rounded-full" style={{ background: PALETTE[i % PALETTE.length] }} />
              <span className="flex-1 text-text-muted">{d.category}</span>
              <span className="tabular-nums">{(d.share * 100).toFixed(0)}%</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}
