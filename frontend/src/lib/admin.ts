import { dateTime } from './format'
import type { IntegrationStatus, PermissionInfo, Priority, SlaPolicy } from './types'
import { BrainCircuit, Building2, FolderTree, KeyRound, PlugZap, ScrollText, Timer, Users, UsersRound } from 'lucide-react'

export const ADMIN_SECTIONS = [
  { to: '/admin/users', label: 'Users', icon: Users, permission: 'user.manage' },
  { to: '/admin/roles', label: 'Roles', icon: KeyRound, permission: 'role.manage' },
  { to: '/admin/departments', label: 'Departments', icon: Building2, permission: 'department.manage' },
  { to: '/admin/categories', label: 'Categories', icon: FolderTree, permission: 'category.manage' },
  { to: '/admin/groups', label: 'Assignment groups', icon: UsersRound, permission: 'category.manage' },
  { to: '/admin/sla', label: 'SLA policies', icon: Timer, permission: 'sla.configure' },
  { to: '/admin/integrations', label: 'Integrations', icon: PlugZap, permission: 'settings.manage' },
  { to: '/admin/models', label: 'ML models', icon: BrainCircuit, permission: 'ai.configure' },
  { to: '/admin/audit', label: 'Audit log', icon: ScrollText, permission: 'audit.read' },
] as const

export const ADMIN_PERMISSIONS: string[] = ADMIN_SECTIONS.map((s) => s.permission)

export const ROLE_LABEL: Record<string, string> = { owner: 'Owner', it_admin: 'IT Manager', it_engineer: 'IT Engineer', employee: 'Employee' }

/** Minutes to a short human duration, e.g. 90 -> "1h 30m", 2880 -> "2d". */
export function formatMinutes(total: number): string {
  const d = Math.floor(total / 1440)
  const h = Math.floor((total % 1440) / 60)
  const m = total % 60
  return [d && `${d}d`, h && `${h}h`, m && `${m}m`].filter(Boolean).join(' ') || '0m'
}

/** Human label for an audit action such as "ticket.status_changed". */
export function auditActionLabel(action: string): string {
  const [entity, verb = ''] = action.split('.')
  return `${entity.replace(/_/g, ' ')}: ${verb.replace(/_/g, ' ')}`.trim()
}

const GROUP_LABEL: Record<string, string> = {
  ticket: 'Tickets', copilot: 'Copilot', ai: 'AI', kb: 'Knowledge base', automation: 'Automation', dashboard: 'Analytics',
  analytics: 'Analytics', user: 'Administration', role: 'Administration', department: 'Administration', category: 'Administration',
  sla: 'Administration', audit: 'Administration', settings: 'Administration',
}

export function groupPermissions(perms: PermissionInfo[]): [string, PermissionInfo[]][] {
  const groups = new Map<string, PermissionInfo[]>()
  for (const p of perms) {
    const label = GROUP_LABEL[p.code.split('.')[0]] ?? 'Other'
    groups.set(label, [...(groups.get(label) ?? []), p])
  }
  return [...groups.entries()]
}

/** Validates the hour fields; returns the API payload or an error message. */
export const PRIORITIES: Priority[] = ['P1', 'P2', 'P3', 'P4']
export type SlaDraft = Record<Priority, { response: string; resolution: string }>

export function toPolicies(draft: SlaDraft): SlaPolicy[] | string {
  const out: SlaPolicy[] = []
  for (const p of PRIORITIES) {
    const response = Number(draft[p].response)
    const resolution = Number(draft[p].resolution)
    if (!Number.isFinite(response) || !Number.isFinite(resolution) || response <= 0 || resolution <= 0) {
      return `${p}: enter positive numbers of hours.`
    }
    if (response > resolution) return `${p}: the response target cannot be longer than the resolution target.`
    out.push({ priority: p, response_minutes: Math.round(response * 60), resolution_minutes: Math.round(resolution * 60) })
  }
  return out
}

/** A "configured" row only means the setting exists; it counts as verified after a successful live test. */
export function verificationText(row: IntegrationStatus): string {
  if (row.status === 'configured') return row.last_checked_at ? `Checked ${dateTime(row.last_checked_at)}` : 'Setting present, not tested yet'
  if (row.status === 'error') return row.last_checked_at ? `Failed ${dateTime(row.last_checked_at)}` : 'Failed'
  return ''
}

/** Fields whose value differs between before and after (both sides shown). */
export function changedFields(before: Record<string, unknown> | null, after: Record<string, unknown> | null): { field: string; before: unknown; after: unknown }[] {
  const keys = new Set([...Object.keys(before ?? {}), ...Object.keys(after ?? {})])
  return [...keys]
    .filter((k) => JSON.stringify(before?.[k]) !== JSON.stringify(after?.[k]))
    .map((k) => ({ field: k, before: before?.[k], after: after?.[k] }))
}
