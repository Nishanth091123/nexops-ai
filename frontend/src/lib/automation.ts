/**
 * Approval-gated automation: types (mirroring docs/api/openapi.yaml), labels and helpers.
 * Every workflow runs against the labelled simulated IT environment; nothing real is changed.
 */
import type { BadgeTone } from '../components/ui/Badge'
import type { UserRef } from './types'

export type RiskLevel = 'read_only' | 'low' | 'medium' | 'high'
export type RequestStatus = 'pending' | 'approved' | 'rejected' | 'expired' | 'cancelled'
export type ExecutionStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'compensated'
export type StepStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'skipped'

export interface JsonSchemaProp {
  type?: string
  enum?: string[]
  format?: string
  description?: string
  minLength?: number
  maxLength?: number
  pattern?: string
  title?: string
}
export interface ParamsSchema {
  properties: Record<string, JsonSchemaProp>
  required?: string[]
}
export interface IntegrationRef { key: string; name: string; status: string; detail: string | null }
export interface Workflow {
  id: string
  key: string
  name: string
  description: string
  risk_level: RiskLevel
  params_schema: ParamsSchema
  requires_approval: boolean
  approver_permission: 'automation.approve' | 'automation.configure'
  enabled: boolean
  integration: IntegrationRef
}
export interface WorkflowRef { key: string; name: string; risk_level: RiskLevel }
export interface ExecutionStep {
  position: number
  name: string
  status: StepStatus
  output: string | null
  started_at: string | null
  finished_at: string | null
}
export interface Execution {
  id: string
  approval_request_id: string
  workflow: WorkflowRef
  status: ExecutionStatus
  attempt: number
  is_simulated: boolean
  started_at: string | null
  finished_at: string | null
  result: Record<string, unknown> | null
  error_message: string | null
  steps: ExecutionStep[]
  can_retry: boolean
  created_at: string
}
export interface ApprovalRequest {
  id: string
  workflow: WorkflowRef
  ticket_id: string | null
  ticket: { id: string; number: string; title: string } | null
  params: Record<string, string>
  justification: string
  status: RequestStatus
  requested_by: UserRef
  requested_via: 'user' | 'copilot'
  approver: UserRef | null
  auto_approved: boolean
  decided_at: string | null
  decision_comment: string | null
  execution: Execution | null
  created_at: string
  expires_at: string
  can_decide: boolean
  can_cancel: boolean
}
export interface SimAccount { email: string; display_name: string; locked: boolean; disabled: boolean; failed_sign_ins: number; groups: string[]; password_reset_at: string | null }
export interface SimHost { name: string; online: boolean; services: Record<string, string> }
export interface SimPrinter { name: string; location: string; queued_jobs: number; status: string }
export interface SimEnvironment { simulated: true; accounts: SimAccount[]; hosts: SimHost[]; printers: SimPrinter[]; allowed_groups: string[] }

export interface RequestInput {
  workflow_key: string
  params: Record<string, string>
  justification: string
  ticket_id?: string | null
  copilot_message_id?: string | null
}

/** A Copilot suggestion; it does nothing until the user submits it as a request. */
export interface ActionProposal {
  workflow_key: string
  workflow_name: string
  risk_level: RiskLevel
  requires_approval: boolean
  params: Record<string, string>
  justification: string
  simulated: true
  message_id: string
}

export const RISK: Record<RiskLevel, { label: string; tone: BadgeTone }> = {
  read_only: { label: 'Read-only', tone: 'success' },
  low: { label: 'Low risk', tone: 'primary' },
  medium: { label: 'Medium risk', tone: 'warning' },
  high: { label: 'High risk', tone: 'danger' },
}

export const REQUEST_STATUS: Record<RequestStatus, { label: string; tone: BadgeTone }> = {
  pending: { label: 'Waiting for approval', tone: 'warning' },
  approved: { label: 'Approved', tone: 'success' },
  rejected: { label: 'Rejected', tone: 'danger' },
  expired: { label: 'Expired', tone: 'neutral' },
  cancelled: { label: 'Cancelled', tone: 'neutral' },
}

export const EXECUTION_STATUS: Record<ExecutionStatus, { label: string; tone: BadgeTone }> = {
  queued: { label: 'Queued', tone: 'neutral' },
  running: { label: 'Running', tone: 'primary' },
  succeeded: { label: 'Succeeded', tone: 'success' },
  failed: { label: 'Failed', tone: 'danger' },
  compensated: { label: 'Rolled back', tone: 'warning' },
}

export const PARAM_LABEL: Record<string, string> = {
  account_email: 'Account',
  group: 'Group',
  host: 'Host',
  service: 'Service',
  printer: 'Printer',
  reason: 'Reason',
}

/** "Account: karthik@…, Group: vpn-users" */
export function paramsSummary(params: Record<string, string>): string {
  return Object.entries(params)
    .map(([k, v]) => `${PARAM_LABEL[k] ?? k}: ${v}`)
    .join(', ')
}

/** Who can approve a workflow, in words. */
export function approverText(w: Pick<Workflow, 'requires_approval' | 'approver_permission'>): string {
  if (!w.requires_approval) return 'Runs immediately (read-only, changes nothing).'
  return w.approver_permission === 'automation.configure'
    ? 'Needs approval from an automation administrator (not the requester).'
    : 'Needs approval from another person with approval rights.'
}

/** Field order and empty draft for a workflow's parameter form. */
export function paramFields(schema: ParamsSchema): string[] {
  return Object.keys(schema.properties)
}

/** Client-side checks that mirror the server's pydantic model (the server checks again). */
export function validateParams(schema: ParamsSchema, values: Record<string, string>): Record<string, string> {
  const errors: Record<string, string> = {}
  for (const [name, prop] of Object.entries(schema.properties)) {
    const v = (values[name] ?? '').trim()
    if (!v) {
      if (schema.required?.includes(name)) errors[name] = 'Required.'
      continue
    }
    if (prop.enum && !prop.enum.includes(v)) errors[name] = 'Choose one of the listed values.'
    if (prop.minLength && v.length < prop.minLength) errors[name] = `At least ${prop.minLength} characters.`
    if (prop.maxLength && v.length > prop.maxLength) errors[name] = `At most ${prop.maxLength} characters.`
    if (prop.pattern && !new RegExp(prop.pattern).test(v)) errors[name] = 'Invalid format.'
  }
  return errors
}

export function isActive(ex: Execution | null | undefined): boolean {
  return !!ex && (ex.status === 'queued' || ex.status === 'running')
}
