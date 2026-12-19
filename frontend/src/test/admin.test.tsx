import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { auditActionLabel, changedFields, formatMinutes, groupPermissions, toPolicies, verificationText } from '../lib/admin'
import { ToastProvider } from '../lib/toast'
import { SlaPage } from '../pages/admin/SlaPage'
import { IntegrationsPage } from '../pages/admin/IntegrationsPage'
import { GroupsPage } from '../pages/admin/GroupsPage'
import { AuthProvider } from '../lib/auth'
import type { IntegrationStatus } from '../lib/types'

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const wrap = (ui: React.ReactNode) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider>{ui}</ToastProvider>
    </QueryClientProvider>,
  )
afterEach(() => vi.unstubAllGlobals())

describe('admin helpers', () => {
  it('formats minutes', () => {
    expect(formatMinutes(90)).toBe('1h 30m')
    expect(formatMinutes(2880)).toBe('2d')
    expect(formatMinutes(0)).toBe('0m')
  })
  it('converts SLA hours to minutes and rejects bad input', () => {
    const ok = { P1: { response: '0.5', resolution: '4' }, P2: { response: '1', resolution: '8' }, P3: { response: '4', resolution: '72' }, P4: { response: '8', resolution: '120' } }
    expect(toPolicies(ok)).toEqual([
      { priority: 'P1', response_minutes: 30, resolution_minutes: 240 },
      { priority: 'P2', response_minutes: 60, resolution_minutes: 480 },
      { priority: 'P3', response_minutes: 240, resolution_minutes: 4320 },
      { priority: 'P4', response_minutes: 480, resolution_minutes: 7200 },
    ])
    expect(toPolicies({ ...ok, P2: { response: '10', resolution: '8' } })).toMatch(/P2: the response target/)
    expect(toPolicies({ ...ok, P4: { response: '', resolution: '8' } })).toMatch(/P4: enter positive/)
  })
  it('lists only changed audit fields', () => {
    expect(changedFields({ status: 'active', name: 'A' }, { status: 'disabled', name: 'A' })).toEqual([{ field: 'status', before: 'active', after: 'disabled' }])
    expect(changedFields(null, { email: 'x' })).toEqual([{ field: 'email', before: undefined, after: 'x' }])
    expect(auditActionLabel('ticket.status_changed')).toBe('ticket: status changed')
  })
  it('groups permissions by area', () => {
    const groups = groupPermissions([{ code: 'ticket.create', description: '' }, { code: 'audit.read', description: '' }, { code: 'user.manage', description: '' }])
    expect(groups.map(([g, p]) => [g, p.length])).toEqual([['Tickets', 1], ['Administration', 2]])
  })
  it('never calls an untested integration verified', () => {
    const row: IntegrationStatus = { key: 'gemini', name: 'Gemini', status: 'configured', detail: null, last_checked_at: null }
    expect(verificationText(row)).toBe('Setting present, not tested yet')
  })
})

describe('admin screens', () => {
  it('SLA page blocks a response target longer than resolution, without calling the API', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      json([
        { priority: 'P1', response_minutes: 15, resolution_minutes: 240 },
        { priority: 'P2', response_minutes: 60, resolution_minutes: 480 },
        { priority: 'P3', response_minutes: 240, resolution_minutes: 1440 },
        { priority: 'P4', response_minutes: 480, resolution_minutes: 4320 },
      ]),
    )
    vi.stubGlobal('fetch', fetchMock)
    wrap(<SlaPage />)
    const p2 = await screen.findByLabelText('P2 first response hours')
    await userEvent.clear(p2)
    await userEvent.type(p2, '20')
    await userEvent.click(screen.getByRole('button', { name: 'Save policies' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('P2: the response target cannot be longer')
    expect(fetchMock).toHaveBeenCalledTimes(1) // only the initial GET
  })

  it('integrations page shows Not configured with setup steps and no Test button', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(json([{ key: 'gemini', name: 'Google Gemini', status: 'not_configured', detail: 'Set GEMINI_API_KEY in the backend environment.', last_checked_at: null }])),
    )
    wrap(<IntegrationsPage />)
    expect(await screen.findByText('Set GEMINI_API_KEY in the backend environment.')).toBeInTheDocument()
    expect(screen.getAllByText(/not configured/i).length).toBeGreaterThan(0)
    expect(screen.queryByRole('button', { name: 'Test' })).toBeNull()
  })
})

describe('assignment groups screen', () => {
  const groups = [{ id: 'g1', name: 'Desktop Support', description: 'Laptops', members: [{ id: 'u-eng', full_name: 'Arjun Mehta' }] }]
  const users = {
    items: [
      { id: 'u-eng', email: 'a@demo.example.com', full_name: 'Arjun Mehta', status: 'active', roles: ['it_engineer'], department: null, last_login_at: null },
      { id: 'u-eng2', email: 'v@demo.example.com', full_name: 'Vikram Singh', status: 'active', roles: ['it_engineer'], department: null, last_login_at: null },
      { id: 'u-emp', email: 'k@demo.example.com', full_name: 'Karthik Subramanian', status: 'active', roles: ['employee'], department: null, last_login_at: null },
    ],
    next_cursor: null,
  }
  function stub(extra: Record<string, (init?: RequestInit) => Response> = {}) {
    const calls: { key: string; body: unknown }[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), 'http://localhost')
        const key = `${init?.method ?? 'GET'} ${url.pathname.replace('/api/v1', '')}`
        calls.push({ key, body: typeof init?.body === 'string' ? JSON.parse(init.body) : undefined })
        if (extra[key]) return extra[key](init)
        if (key === 'GET /assignment-groups') return json(groups)
        if (key === 'GET /users') return json(users)
        return json({ error: { code: 'unauthorized', message: 'no session', request_id: 'r' } }, 401)
      }),
    )
    return calls
  }
  const show = () => wrap(<AuthProvider><GroupsPage /></AuthProvider>)

  it('creates a group with only IT staff offered as members', async () => {
    const calls = stub({ 'POST /admin/assignment-groups': () => json({ id: 'g2', name: 'Cloud Ops', description: null, members: [] }, 201) })
    show()
    expect(await screen.findByText('Desktop Support')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /New group/ }))
    await userEvent.type(screen.getByLabelText('Name'), 'Cloud Ops')
    await userEvent.click(await screen.findByLabelText('Vikram Singh'))
    expect(screen.queryByLabelText('Karthik Subramanian')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(calls.some((c) => c.key === 'POST /admin/assignment-groups')).toBe(true))
    expect(calls.find((c) => c.key === 'POST /admin/assignment-groups')?.body).toEqual({ name: 'Cloud Ops', description: null, member_ids: ['u-eng2'] })
  })

  it('shows why a group with open tickets cannot be deleted', async () => {
    stub({
      'DELETE /admin/assignment-groups/g1': () =>
        json({ error: { code: 'group_in_use', message: '2 open ticket(s) are still assigned to this group. Move them to another group first.', request_id: 'r' } }, 409),
    })
    show()
    await userEvent.click(await screen.findByRole('button', { name: 'Delete Desktop Support' }))
    await userEvent.click(screen.getByRole('button', { name: 'Delete group' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('2 open ticket(s) are still assigned')
  })
})
