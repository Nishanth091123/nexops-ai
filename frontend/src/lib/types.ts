// Types mirroring docs/api/openapi.yaml (the API contract).

export type UserStatus = 'invited' | 'active' | 'disabled'
export type TicketStatus = 'new' | 'triaged' | 'in_progress' | 'waiting_on_user' | 'escalated' | 'resolved' | 'closed'
export type Priority = 'P1' | 'P2' | 'P3' | 'P4'
export type Severity = 'critical' | 'high' | 'medium' | 'low'
export type SlaState = 'ok' | 'at_risk' | 'breached' | 'met' | 'paused'

export interface Ref { id: string; full_name?: string; name?: string }
export interface UserRef { id: string; full_name: string }
export interface CategoryRef { id: string; name: string }
export interface Department { id: string; name: string; description?: string | null }

export interface User {
  id: string
  email: string
  full_name: string
  status: UserStatus
  department: Department | null
  job_title: string | null
  phone: string | null
  roles: string[]
  last_login_at: string | null
}
export interface CurrentUser extends User { permissions: string[] }

export interface TokenResponse {
  access_token: string
  token_type: 'bearer'
  expires_in: number
  csrf_token: string
  user: CurrentUser
}

export interface TicketSummary {
  id: string
  number: string
  title: string
  status: TicketStatus
  priority: Priority
  severity: Severity
  category: CategoryRef | null
  requester: UserRef
  assignee: UserRef | null
  assignment_group: CategoryRef | null
  created_at: string
  resolution_due_at: string | null
  sla_state: SlaState
  sla_risk_score: number | null
  ai_confidence: number | null
  is_synthetic: boolean
}
export interface Comment {
  id: string
  author: UserRef | null
  body: string
  is_internal: boolean
  is_ai_generated: boolean
  /** Badge in the conversation: the person who raised it, an engineer, or a manager. */
  author_role?: 'requester' | 'engineer' | 'manager' | null
  created_at: string
}
export interface Attachment { id: string; filename: string; content_type: string; size_bytes: number; created_at: string }
export interface TicketDetail extends TicketSummary {
  description: string
  source: string
  subcategory: CategoryRef | null
  urgency_score: number | null
  category_set_by: 'ai' | 'auto' | 'human' | null
  priority_set_by: 'ai' | 'human' | null
  response_due_at: string | null
  first_response_at: string | null
  resolved_at: string | null
  resolution_notes: string | null
  escalation_level: number
  rating: number | null
  department: CategoryRef | null
  /** SLA-breach prediction from the trained model (IT staff only; null when not scored). */
  sla_risk?: SlaRisk | null
  /** Expected fix date set by the engineer and shown to the requester. */
  eta_at?: string | null
  waiting_for_parts?: boolean
  requester_email?: string | null
  assignee_email?: string | null
  comments: Comment[]
  attachments: Attachment[]
}
export interface SlaFeature { feature: string; contribution: number }
export interface SlaRisk { score: number; label: 'at_risk' | 'ok'; top_features: SlaFeature[]; model_version: string; scored_at: string }
export interface Page<T> { items: T[]; next_cursor: string | null }
export interface HistoryEntry {
  event: string
  actor_type: 'user' | 'ai' | 'system'
  actor: UserRef | null
  field: string | null
  old_value: string | null
  new_value: string | null
  created_at: string
}
export interface Category {
  id: string
  name: string
  description: string | null
  is_active: boolean
  default_group_id: string | null
  subcategories: Subcategory[]
}
export interface Subcategory extends CategoryRef { is_active: boolean; default_group_id: string | null }
export interface AssignmentGroup { id: string; name: string; description?: string | null; members: UserRef[] }

export interface Kpi { value: number | null; previous: number | null; unit: 'count' | 'percent' | 'hours' | 'score' }
export interface DashboardSummary {
  range: string
  total: Kpi
  open: Kpi
  resolved: Kpi
  avg_resolution_hours: Kpi
  sla_compliance: Kpi
  satisfaction: Kpi
  pending_approvals: number
  contains_synthetic: boolean
}
export interface TrendPoint { date: string; created: number; resolved: number }
export interface CategoryShare { category: string; count: number; share: number }
export interface WorkloadRow { name: string; kind: 'engineer' | 'group'; open: number; at_risk: number; avg_age_hours: number | null }
export interface ActivityItem {
  kind: 'ticket_created' | 'ticket_resolved' | 'ticket_escalated' | 'approval_requested' | 'automation_executed'
  title: string
  ticket_id: string | null
  actor: UserRef | null
  created_at: string
}
export interface Notification {
  id: string
  kind: string
  title: string
  body: string | null
  link: string | null
  read_at: string | null
  created_at: string
}
export interface NotificationList { unread_count: number; items: Notification[] }
export interface SessionInfo {
  id: string
  user_agent: string | null
  ip_address: string | null
  created_at: string
  last_used_at: string | null
  current: boolean
}

// Administration
export interface Role { id: string; key: string; name: string; description: string | null; is_system: boolean; permissions: string[] }
export interface PermissionInfo { code: string; description: string }
export interface SlaPolicy { priority: Priority; response_minutes: number; resolution_minutes: number }
export interface IntegrationStatus {
  key: string
  name: string
  status: 'configured' | 'not_configured' | 'error' | 'disabled'
  detail: string | null
  last_checked_at: string | null
}
export interface AuditEntry {
  id: string
  actor: UserRef | null
  actor_type: 'user' | 'ai' | 'system'
  action: string
  entity_type: string
  entity_id: string | null
  before: Record<string, unknown> | null
  after: Record<string, unknown> | null
  ip_address: string | null
  request_id: string | null
  created_at: string
}
