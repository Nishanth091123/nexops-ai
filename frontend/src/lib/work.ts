import type { UserRef } from './types'

export interface TicketRef { id: string; number: string; title: string; priority: string; status: string }

export type PartStatus = 'requested' | 'approved' | 'rejected' | 'ordered' | 'received' | 'cancelled'
export interface PartRequest {
  id: string
  ticket: TicketRef
  item: string
  quantity: number
  reason: string
  estimated_cost: number | null
  status: PartStatus
  requested_by: UserRef | null
  decided_by: UserRef | null
  decided_at: string | null
  decision_note: string | null
  created_at: string
}
export const PART_STATUS: Record<PartStatus, { label: string; tone: 'neutral' | 'primary' | 'success' | 'warning' | 'danger' }> = {
  requested: { label: 'Waiting for approval', tone: 'warning' },
  approved: { label: 'Approved', tone: 'primary' },
  ordered: { label: 'Ordered', tone: 'primary' },
  received: { label: 'Received', tone: 'success' },
  rejected: { label: 'Rejected', tone: 'danger' },
  cancelled: { label: 'Cancelled', tone: 'neutral' },
}
export const PART_STEPS: PartStatus[] = ['requested', 'approved', 'ordered', 'received']

export interface ResolutionReport {
  id: string
  ticket: TicketRef
  summary: string
  root_cause: string | null
  fix: string
  parts_used: string | null
  time_spent_minutes: number | null
  author: UserRef | null
  assignment_group: string | null
  updated_at: string
}
export interface ReportDraft { summary: string; root_cause: string; fix: string; parts_used: string; ai_generated: true }

export interface BreakdownRow { id: string; name: string; open: number; at_risk: number; breached: number; resolved: number; p1_open: number }
export interface DashboardBreakdown { departments: BreakdownRow[]; groups: BreakdownRow[] }
export interface CriticalTicket {
  id: string
  number: string
  title: string
  priority: string
  status: string
  reasons: ('p1' | 'breached' | 'stale')[]
  assignment_group: string | null
  assignee: string | null
  created_at: string
  resolution_due_at: string | null
}
export interface CriticalIssues { p1_open: number; breached: number; stale: number; total: number; stale_days: number; items: CriticalTicket[] }

/**
 * A mailto: link for the "Email" button. It opens the mail app on the person's own computer
 * with the address, subject and text filled in; nothing is sent by PraganyaDesk itself.
 */
export function mailtoLink(to: string | null | undefined, subject: string, body: string): string {
  const q = new URLSearchParams({ subject, body }).toString().replace(/\+/g, '%20')
  return `mailto:${encodeURIComponent(to ?? '').replace(/%40/g, '@')}?${q}`
}

export function minutesLabel(total: number | null | undefined): string {
  if (total === null || total === undefined) return '—'
  const h = Math.floor(total / 60)
  const m = total % 60
  return h ? `${h}h${m ? ` ${m}m` : ''}` : `${m}m`
}
