import { Badge, type BadgeTone } from '../ui/Badge'
import { SLA_LABEL, STATUS_LABEL } from '../../lib/format'
import type { Priority, SlaState, TicketStatus } from '../../lib/types'

const PRIORITY_TONE: Record<Priority, BadgeTone> = { P1: 'danger', P2: 'warning', P3: 'primary', P4: 'neutral' }
const PRIORITY_TEXT: Record<Priority, string> = { P1: 'P1 Critical', P2: 'P2 High', P3: 'P3 Medium', P4: 'P4 Low' }
const STATUS_TONE: Record<TicketStatus, BadgeTone> = {
  new: 'ai',
  triaged: 'primary',
  in_progress: 'primary',
  waiting_on_user: 'warning',
  escalated: 'danger',
  resolved: 'success',
  closed: 'neutral',
}
const SLA_TONE: Record<SlaState, BadgeTone> = { ok: 'success', met: 'success', at_risk: 'warning', breached: 'danger', paused: 'neutral' }

export function PriorityBadge({ priority, short = false }: { priority: Priority; short?: boolean }) {
  return <Badge tone={PRIORITY_TONE[priority]}>{short ? priority : PRIORITY_TEXT[priority]}</Badge>
}

export function StatusBadge({ status }: { status: TicketStatus }) {
  return <Badge tone={STATUS_TONE[status]}>{STATUS_LABEL[status]}</Badge>
}

export function SlaBadge({ state }: { state: SlaState }) {
  return <Badge tone={SLA_TONE[state]}>{SLA_LABEL[state]}</Badge>
}
