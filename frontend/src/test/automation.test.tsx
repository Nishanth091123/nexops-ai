import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { AuthProvider } from '../lib/auth'
import { ToastProvider } from '../lib/toast'
import { applySession } from '../lib/api'
import { approverText, paramsSummary, validateParams, type ApprovalRequest, type ParamsSchema } from '../lib/automation'
import { beatsBaseline, formatMetric, type ModelVersion } from '../lib/predictions'
import { CopilotPage } from '../pages/CopilotPage'
import { RequestDetailPage } from '../pages/automation/RequestDetailPage'
import { ModelsPage } from '../pages/admin/ModelsPage'

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
type Handler = (init: RequestInit | undefined) => Response | Promise<Response>

function api(routes: Record<string, Handler>) {
  const calls: { key: string; body: unknown; headers: Record<string, string> }[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), 'http://localhost')
      const key = `${init?.method ?? 'GET'} ${url.pathname.replace('/api/v1', '')}`
      calls.push({ key, body: typeof init?.body === 'string' ? JSON.parse(init.body) : undefined, headers: (init?.headers ?? {}) as Record<string, string> })
      const handler = routes[key]
      if (!handler) return json({ error: { code: 'not_found', message: `no stub for ${key}`, request_id: 'r' } }, 404)
      return handler(init)
    }),
  )
  return calls
}

function renderAt(path: string, routes: Parameters<typeof createMemoryRouter>[0]) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>
        <AuthProvider>
          <RouterProvider router={router} />
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>,
  )
  return router
}

beforeEach(() => {
  applySession(null)
  localStorage.clear()
})
afterEach(() => vi.unstubAllGlobals())

describe('automation helpers', () => {
  const schema: ParamsSchema = {
    properties: {
      account_email: { type: 'string', format: 'email' },
      group: { type: 'string', enum: ['vpn-users', 'sales-crm'] },
      host: { type: 'string', pattern: '^[a-z0-9][a-z0-9-]*$' },
    },
    required: ['account_email', 'group'],
  }
  it('validates parameters like the server does', () => {
    expect(validateParams(schema, {})).toEqual({ account_email: 'Required.', group: 'Required.' })
    expect(validateParams(schema, { account_email: 'a@demo.example.com', group: 'domain-admins' }).group).toBe('Choose one of the listed values.')
    expect(validateParams(schema, { account_email: 'a@demo.example.com', group: 'vpn-users', host: 'web-01; reboot' }).host).toBe('Invalid format.')
    expect(validateParams(schema, { account_email: 'a@demo.example.com', group: 'vpn-users', host: 'web-01' })).toEqual({})
  })
  it('describes targets and approvers in words', () => {
    expect(paramsSummary({ account_email: 'k@demo.example.com', group: 'vpn-users' })).toBe('Account: k@demo.example.com, Group: vpn-users')
    expect(approverText({ requires_approval: false, approver_permission: 'automation.approve' })).toMatch(/read-only/)
    expect(approverText({ requires_approval: true, approver_permission: 'automation.configure' })).toMatch(/administrator/)
  })
  it('compares metrics with the baseline in the right direction', () => {
    expect(beatsBaseline('roc_auc', 0.95, 0.81)).toBe(true)
    expect(beatsBaseline('brier', 0.04, 0.06)).toBe(true)
    expect(beatsBaseline('brier', 0.07, 0.06)).toBe(false)
    expect(beatsBaseline('test_tickets', 1149, undefined)).toBeNull()
    expect(formatMetric(0.94921)).toBe('0.949')
    expect(formatMetric(13776)).toBe('13,776')
  })
})

const engineer = {
  id: 'u1', email: 'e@demo.example.com', full_name: 'Demo Engineer', status: 'active', department: null, job_title: null, phone: null,
  roles: ['it_engineer'], last_login_at: null, permissions: ['copilot.use', 'automation.request', 'ticket.read.all'],
}
const admin = { ...engineer, id: 'u9', full_name: 'Demo Admin', roles: ['it_admin'], permissions: ['automation.request', 'automation.approve', 'automation.configure', 'ai.configure', 'analytics.view'] }
const sessionFor = (user: typeof engineer) => ({ access_token: 'tok', token_type: 'bearer', expires_in: 900, csrf_token: 'csrf', user })

describe('Copilot action proposal', () => {
  it('shows a proposal card and creates a request only when the user clicks', async () => {
    let done = false
    const answer = { id: 'm2', role: 'assistant', content: 'I could not find anything.', verification: 'not_applicable', citations: [], feedback: null, created_at: '' }
    const proposal = {
      workflow_key: 'unlock_account', workflow_name: 'Unlock account', risk_level: 'low', requires_approval: true,
      params: { account_email: 'karthik@demo.example.com' }, justification: 'Locked out after failed sign-ins.', simulated: true, message_id: 'm2',
    }
    const sse = [
      'event: step\ndata: {"label":"Checking whether an approved automation could help"}\n\n',
      'event: token\ndata: {"text":"I could not find anything."}\n\n',
      `event: action_proposal\ndata: ${JSON.stringify(proposal)}\n\n`,
      `event: done\ndata: ${JSON.stringify({ message: answer, search_mode: 'keyword_only' })}\n\n`,
    ]
    const calls = api({
      'POST /auth/refresh': () => json(sessionFor(engineer)),
      'GET /ai/status': () => json({ llm_configured: true, search_mode: 'keyword_only', ml_classifier: false, sla_model: false }),
      'GET /copilot/conversations': () => json([]),
      'POST /copilot/conversations': () => json({ id: 'c1', title: null, ticket_id: null, created_at: '', updated_at: '' }, 201),
      'POST /copilot/conversations/c1/messages': () => {
        done = true
        const body = new ReadableStream({ start(c) { sse.forEach((s) => c.enqueue(new TextEncoder().encode(s))); c.close() } })
        return new Response(body, { headers: { 'Content-Type': 'text/event-stream' } })
      },
      'GET /copilot/conversations/c1': () =>
        json({ id: 'c1', title: 'Unlock', ticket_id: null, created_at: '', updated_at: '', messages: done ? [{ id: 'm1', role: 'user', content: 'Unlock Karthik', verification: 'not_applicable', citations: [], feedback: null, created_at: '' }, answer] : [] }),
      'POST /automation/requests': () => json({ id: 'r1', status: 'pending' }, 201),
    })
    localStorage.setItem('nexops.csrf', 'csrf')
    renderAt('/copilot', [{ path: '/copilot', element: <CopilotPage /> }, { path: '/copilot/:id', element: <CopilotPage /> }])
    await userEvent.type(await screen.findByLabelText('Your question'), 'Unlock Karthik')
    await userEvent.click(screen.getByRole('button', { name: /Ask/ }))
    expect(await screen.findByText('Suggested action: Unlock account')).toBeInTheDocument()
    expect(screen.getByText('Simulated')).toBeInTheDocument()
    expect(calls.some((c) => c.key === 'POST /automation/requests')).toBe(false)
    await userEvent.click(screen.getByRole('button', { name: 'Submit for approval' }))
    await waitFor(() => expect(calls.find((c) => c.key === 'POST /automation/requests')?.body).toEqual({
      workflow_key: 'unlock_account', params: { account_email: 'karthik@demo.example.com' }, justification: 'Locked out after failed sign-ins.', copilot_message_id: 'm2',
    }))
    expect(await screen.findByRole('link', { name: 'Open request' })).toHaveAttribute('href', '/automation/requests/r1')
  })
})

const pendingRequest: ApprovalRequest = {
  id: 'r1', workflow: { key: 'unlock_account', name: 'Unlock account', risk_level: 'low' }, ticket_id: null, ticket: null,
  params: { account_email: 'karthik@demo.example.com' }, justification: 'Locked out', status: 'pending', requested_by: { id: 'u1', full_name: 'Demo Engineer' },
  requested_via: 'user', approver: null, auto_approved: false, decided_at: null, decision_comment: null, execution: null,
  created_at: '2026-12-13T10:00:00Z', expires_at: '2026-12-14T10:00:00Z', can_decide: true, can_cancel: false,
}

describe('approval request page', () => {
  it('approves, then shows the simulated execution steps', async () => {
    let isApproved = false
    const approved: ApprovalRequest = {
      ...pendingRequest, status: 'approved', approver: { id: 'u9', full_name: 'Demo Admin' }, can_decide: false, decided_at: '2026-12-13T10:05:00Z',
      execution: {
        id: 'x1', approval_request_id: 'r1', workflow: pendingRequest.workflow, status: 'succeeded', attempt: 1, is_simulated: true, started_at: '', finished_at: '2026-12-13T10:05:01Z',
        result: { account: 'karthik@demo.example.com', locked: false, simulated: true }, error_message: null, can_retry: false, created_at: '',
        steps: [{ position: 1, name: 'Look up account', status: 'succeeded', output: 'Found Karthik.', started_at: null, finished_at: null }],
      },
    }
    const calls = api({
      'POST /auth/refresh': () => json(sessionFor(admin)),
      'GET /automation/requests/r1': () => json(isApproved ? approved : pendingRequest),
      'POST /automation/requests/r1/approve': () => {
        isApproved = true
        return json(approved)
      },
    })
    localStorage.setItem('nexops.csrf', 'csrf')
    renderAt('/automation/requests/r1', [{ path: '/automation/requests/:id', element: <RequestDetailPage /> }])
    expect(await screen.findByText('Nothing has run. The workflow starts only after another person approves it.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Reject' }))
    const confirm = screen.getAllByRole('button', { name: 'Reject' }).at(-1)!
    expect(confirm).toBeDisabled() // a reason is required
    await userEvent.click(screen.getByRole('button', { name: 'Back' }))
    await userEvent.click(screen.getByRole('button', { name: 'Approve and run' }))
    expect(await screen.findByText('Found Karthik.')).toBeInTheDocument()
    expect(screen.getByText('Succeeded')).toBeInTheDocument()
    expect(calls.find((c) => c.key === 'POST /automation/requests/r1/approve')?.body).toEqual({ comment: null })
  })
})

describe('ML models page', () => {
  it('shows test metrics next to the baseline', async () => {
    const model: ModelVersion = {
      name: 'sla_breach', version: 2, stage: 'production', metrics: { roc_auc: 0.9492, brier: 0.0436 }, baseline_metrics: { roc_auc: 0.8126, brier: 0.0649 },
      training_data: 'synthetic v1, 180 days, 5,741 tickets (seed 42)', trained_at: '2026-12-13T10:00:00Z', tracked_in_mlflow: true,
    }
    api({ 'POST /auth/refresh': () => json(sessionFor(admin)), 'GET /predictions/models': () => json([model]) })
    localStorage.setItem('nexops.csrf', 'csrf')
    renderAt('/m', [{ path: '/m', element: <ModelsPage /> }])
    expect(await screen.findByText('SLA-breach risk (XGBoost)')).toBeInTheDocument()
    expect(screen.getByText('0.949')).toBeInTheDocument()
    expect(screen.getAllByLabelText('Better than baseline')).toHaveLength(2)
    expect(screen.getByText('Synthetic data')).toBeInTheDocument()
  })
})
