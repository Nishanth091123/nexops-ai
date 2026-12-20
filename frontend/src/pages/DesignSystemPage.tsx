import { Button } from '../components/ui/Button'
import { Badge, HonestyLabel, type HonestyKind } from '../components/ui/Badge'
import { Card } from '../components/ui/Card'

const swatches = [
  'bg', 'surface', 'surface-2', 'border', 'text', 'text-muted', 'primary', 'primary-strong',
  'ai', 'ai-strong', 'teal', 'success', 'warning', 'danger',
] as const

const honestyKinds: HonestyKind[] = ['ai-suggestion', 'not-verified', 'synthetic', 'simulated', 'not-configured']

/**
 * Day 1 scaffold: a design-system preview so tokens and components can be reviewed.
 * Product screens (sign-in, dashboard, tickets, Copilot) are built on Day 3.
 */
export function DesignSystemPage() {
  return (
    <main className="mx-auto max-w-5xl space-y-8 px-4 py-10 sm:px-6">
      <header className="space-y-2">
        <p className="text-xs font-medium uppercase tracking-wider text-text-muted">Design system preview</p>
        <h1 className="text-3xl font-semibold">PraganyaDesk AI</h1>
        <p className="text-text-muted">
          Tokens and core components from <code className="font-mono text-primary-soft">docs/design-system</code>.
          Product screens are not built yet.
        </p>
      </header>

      <Card>
        <h2 className="mb-4 text-lg font-semibold">Colour tokens</h2>
        <ul className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
          {swatches.map((name) => (
            <li key={name} className="space-y-1">
              <div className="h-12 rounded-control border border-border" style={{ background: `var(--color-${name})` }} />
              <p className="font-mono text-xs text-text-muted">{name}</p>
            </li>
          ))}
        </ul>
      </Card>

      <Card>
        <h2 className="mb-4 text-lg font-semibold">Buttons</h2>
        <div className="flex flex-wrap gap-3">
          <Button>Primary</Button>
          <Button variant="secondary">Secondary</Button>
          <Button variant="ghost">Ghost</Button>
          <Button variant="ai">Ask Copilot</Button>
          <Button variant="danger">Delete</Button>
          <Button disabled>Disabled</Button>
        </div>
      </Card>

      <Card>
        <h2 className="mb-4 text-lg font-semibold">Badges</h2>
        <div className="flex flex-wrap gap-2">
          <Badge tone="danger">P1</Badge>
          <Badge tone="warning">P2</Badge>
          <Badge tone="primary">P3</Badge>
          <Badge>P4</Badge>
          <Badge tone="success">Within SLA</Badge>
          <Badge tone="warning">SLA at risk</Badge>
          <Badge tone="danger">SLA breached</Badge>
        </div>
        <h3 className="mt-6 mb-3 font-semibold">Honesty labels</h3>
        <div className="flex flex-wrap gap-2">
          {honestyKinds.map((kind) => (
            <HonestyLabel key={kind} kind={kind} />
          ))}
        </div>
      </Card>
    </main>
  )
}
