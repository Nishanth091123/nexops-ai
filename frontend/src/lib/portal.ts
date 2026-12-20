/**
 * One sign-in, three portals. Which one a person gets follows from their permissions
 * (the API enforces the same rules, so a hidden screen is never the only protection):
 * - management: IT Manager and Owner (dashboard, approvals, reports, settings)
 * - agent: IT engineers (their own groups' queue only)
 * - employee: everyone else (raise tickets, follow them, chat with IT)
 */
export type Portal = 'management' | 'agent' | 'employee'

export function portalFor(permissions: string[]): Portal {
  if (permissions.includes('dashboard.view')) return 'management'
  if (permissions.includes('ticket.update')) return 'agent'
  return 'employee'
}

export const PORTAL_LABEL: Record<Portal, string> = {
  management: 'Management console',
  agent: 'Agent workspace',
  employee: 'Employee portal',
}

export const PORTAL_HOME: Record<Portal, string> = {
  management: '/manage',
  agent: '/agent',
  employee: '/portal',
}
