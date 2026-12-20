import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { AuthProvider } from '../lib/auth'
import { ToastProvider } from '../lib/toast'
import { applySession } from '../lib/api'
import { LoginPage } from '../pages/LoginPage'
import { RequireAuth } from '../components/layout/RouteGuards'
import { TicketTable } from '../components/tickets/TicketTable'
import { KpiCard } from '../components/dashboard/KpiCard'
import type { CurrentUser, TicketSummary } from '../lib/types'
import { Activity } from 'lucide-react'

const engineer: CurrentUser = {
  id: 'u1',
  email: 'engineer@demo.example.com',
  full_name: 'Demo Engineer',
  status: 'active',
  department: null,
  job_title: null,
  phone: null,
  roles: ['it_engineer'],
  last_login_at: null,
  permissions: ['dashboard.view', 'ticket.read.all'],
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function renderRoutes(routes: Parameters<typeof createMemoryRouter>[0], initial: string) {
  const router = createMemoryRouter(routes, { initialEntries: [initial] })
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

describe('sign in', () => {
  it('validates the form before calling the API', async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    renderRoutes([{ path: '/login', element: <LoginPage /> }], '/login')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('Enter a valid email address.')).toBeInTheDocument()
    expect(screen.getByText('Enter your password.')).toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('shows the server error message on bad credentials', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ error: { code: 'invalid_credentials', message: 'Email or password is incorrect.', request_id: 'r1' } }, 401)))
    renderRoutes([{ path: '/login', element: <LoginPage /> }], '/login')
    await userEvent.type(screen.getByLabelText('Work email'), 'engineer@demo.example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'wrong-password')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Email or password is incorrect.')
  })

  it('signs in, keeps the token out of storage and returns to the requested page', async () => {
    const fetchMock = vi.fn().mockResolvedValue(json({ access_token: 'tok', token_type: 'bearer', expires_in: 900, csrf_token: 'csrf', user: engineer }))
    vi.stubGlobal('fetch', fetchMock)
    const router = renderRoutes(
      [
        { path: '/login', element: <LoginPage /> },
        { path: '/tickets', element: <RequireAuth><p>Ticket queue</p></RequireAuth> },
      ],
      '/tickets',
    )
    // Signed out: the protected page redirects to /login.
    await waitFor(() => expect(router.state.location.pathname).toBe('/login'))
    await userEvent.type(screen.getByLabelText('Work email'), 'engineer@demo.example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'NexOps-Demo#2026')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('Ticket queue')).toBeInTheDocument()
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url).toBe('/api/v1/auth/login')
    expect(init.method).toBe('POST')
    expect(localStorage.getItem('nexops.csrf')).toBe('csrf')
    expect(JSON.stringify(localStorage)).not.toContain('tok')
  })
})

describe('components', () => {
  const ticket: TicketSummary = {
    id: 't1',
    number: 'PD-000042',
    title: 'VPN drops every hour',
    status: 'in_progress',
    priority: 'P2',
    severity: 'high',
    category: { id: 'c1', name: 'Network' },
    requester: { id: 'u2', full_name: 'Demo Employee' },
    assignee: null,
    assignment_group: null,
    created_at: new Date().toISOString(),
    resolution_due_at: null,
    sla_state: 'at_risk',
    sla_risk_score: null,
    ai_confidence: null,
    is_synthetic: true,
  }

  it('renders ticket rows with SLA state and a synthetic label', () => {
    renderRoutes([{ path: '/', element: <TicketTable tickets={[ticket]} /> }], '/')
    expect(screen.getByText('PD-000042')).toBeInTheDocument()
    expect(screen.getByText('VPN drops every hour')).toBeInTheDocument()
    expect(screen.getByText(/at risk/i)).toBeInTheDocument()
    expect(screen.getByText(/synthetic/i)).toBeInTheDocument()
  })

  it('shows a dash, not a made-up number, when a KPI has no data', () => {
    render(<KpiCard label="CSAT" kpi={{ value: null, previous: null, unit: 'score' }} icon={Activity} accent="ai" />)
    expect(screen.getByText('CSAT')).toBeInTheDocument()
    expect(screen.getByText('—')).toBeInTheDocument()
  })
})
