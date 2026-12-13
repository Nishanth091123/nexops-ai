import type { TicketStatus } from './types'

// Mirrors backend/src/nexops/modules/tickets/domain/constants.py (ALLOWED_TRANSITIONS).
export const ALLOWED_TRANSITIONS: Record<TicketStatus, TicketStatus[]> = {
  new: ['triaged', 'in_progress', 'escalated', 'resolved', 'closed'],
  triaged: ['in_progress', 'escalated', 'resolved'],
  in_progress: ['waiting_on_user', 'escalated', 'resolved'],
  waiting_on_user: ['in_progress', 'escalated', 'resolved', 'closed'],
  escalated: ['in_progress', 'resolved'],
  resolved: ['closed', 'in_progress'],
  closed: [],
}

export const OPEN_STATUSES: TicketStatus[] = ['new', 'triaged', 'in_progress', 'waiting_on_user', 'escalated']

/** Statuses settable through the status menu (resolve/escalate/reopen have their own actions). */
export function statusMenuOptions(current: TicketStatus): TicketStatus[] {
  return ALLOWED_TRANSITIONS[current].filter((s) => s !== 'resolved' && s !== 'escalated' && !(current === 'resolved' && s === 'in_progress'))
}
