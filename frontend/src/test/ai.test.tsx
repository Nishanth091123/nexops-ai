import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { AuthProvider } from '../lib/auth'
import { ToastProvider } from '../lib/toast'
import { applySession } from '../lib/api'
import { parseSseEvents, splitCitations, type Suggestion } from '../lib/ai'
import { parseBlocks } from '../lib/markdown'
import { CopilotPage } from '../pages/CopilotPage'
import { ArticlePage } from '../pages/ArticlePage'
import { AiPanel } from '../components/tickets/AiPanel'
import type { CurrentUser, TicketDetail } from '../lib/types'

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
type Handler = (init: RequestInit | undefined, url: string) => Response | Promise<Response>

/** fetch stub that routes "METHOD /path" to handlers and records every call. */
function api(routes: Record<string, Handler>) {
  const calls: { key: string; body: unknown }[] = []
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost')
    const key = `${init?.method ?? 'GET'} ${url.pathname.replace('/api/v1', '')}`
    calls.push({ key, body: typeof init?.body === 'string' ? JSON.parse(init.body) : undefined })
    const handler = routes[key]
    if (!handler) return json({ error: { code: 'not_found', message: `no stub for ${key}`, request_id: 'r' } }, 404)
    return handler(init, url.toString())
  })
  vi.stubGlobal('fetch', fn)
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

const engineer: CurrentUser = {
  id: 'u1', email: 'e@demo.example.com', full_name: 'Demo Engineer', status: 'active', department: null, job_title: null, phone: null,
  roles: ['it_engineer'], last_login_at: null, permissions: ['ticket.read.all', 'ticket.update', 'ai.override', 'kb.read', 'copilot.use'],
}
const session = { access_token: 'tok', token_type: 'bearer', expires_in: 900, csrf_token: 'csrf', user: engineer }

beforeEach(() => {
  applySession(null)
  localStorage.clear()
})
afterEach(() => vi.unstubAllGlobals())

describe('AI helpers', () => {
  it('splits citation markers out of answer text', () => {
    expect(splitCitations('Restart it [1]. Then [2]')).toEqual(['Restart it ', 1, '. Then ', 2])
    expect(splitCitations('no citations')).toEqual(['no citations'])
  })
  it('parses SSE blocks and keeps an unfinished tail', () => {
    const { events, rest } = parseSseEvents('event: step\r\ndata: {"label":"Searching"}\r\n\r\nevent: token\ndata: {"text":"Hi"}\n\nevent: tok')
    expect(events).toEqual([{ event: 'step', data: { label: 'Searching' } }, { event: 'token', data: { text: 'Hi' } }])
    expect(rest).toBe('event: tok')
  })
  it('parses the article markdown subset', () => {
    expect(parseBlocks('# Steps\n1. One\n2. Two\n   more\n\nText **bold**')).toEqual([
      { kind: 'h', level: 1, text: 'Steps' },
      { kind: 'ol', items: ['One', 'Two more'] },
      { kind: 'p', text: 'Text **bold**' },
    ])
  })
})

const copilotRoutes = [
  { path: '/copilot', element: <CopilotPage /> },
  { path: '/copilot/:id', element: <CopilotPage /> },
]

describe('Copilot', () => {
  it('is switched off with a knowledge-base fallback when no AI provider is configured', async () => {
    api({ 'GET /ai/status': () => json({ llm_configured: false, search_mode: 'keyword_only', ml_classifier: false, sla_model: false }), 'GET /copilot/conversations': () => json([]) })
    renderAt('/copilot', copilotRoutes)
    expect(await screen.findByText('The Copilot needs an AI provider.')).toBeInTheDocument()
    expect(screen.getByRole('search')).toBeInTheDocument()
    expect(screen.queryByLabelText('Your question')).toBeNull()
  })

  it('streams an answer, then shows it with its cited source', async () => {
    const answer = {
      id: 'm2', role: 'assistant', content: 'Use the TCP profile [1].', verification: 'verified', feedback: null, created_at: '2026-12-13T10:00:00Z',
      citations: [{ chunk_id: 'k1', article_id: 'a1', title: 'VPN drops', page: null, snippet: 'Switch to TCP' }],
    }
    let done = false
    const sse = [
      'event: step\ndata: {"label":"Searching the knowledge base"}\n\n',
      'event: token\ndata: {"text":"Use the TCP "}\n\n',
      'event: token\ndata: {"text":"profile [1]."}\n\n',
      `event: done\ndata: ${JSON.stringify({ message: answer, search_mode: 'keyword_only' })}\n\n`,
    ]
    const calls = api({
      'GET /ai/status': () => json({ llm_configured: true, search_mode: 'keyword_only', ml_classifier: false, sla_model: false }),
      'GET /copilot/conversations': () => json(done ? [{ id: 'c1', title: 'VPN drops', ticket_id: null, created_at: '', updated_at: '2026-12-13T10:00:00Z' }] : []),
      'POST /copilot/conversations': () => json({ id: 'c1', title: null, ticket_id: null, created_at: '', updated_at: '' }, 201),
      'POST /copilot/conversations/c1/messages': () => {
        done = true
        const body = new ReadableStream({ start(c) { sse.forEach((s) => c.enqueue(new TextEncoder().encode(s))); c.close() } })
        return new Response(body, { headers: { 'Content-Type': 'text/event-stream' } })
      },
      'GET /copilot/conversations/c1': () =>
        json({ id: 'c1', title: 'VPN drops', ticket_id: null, created_at: '', updated_at: '', messages: [{ id: 'm1', role: 'user', content: 'VPN drops', verification: 'not_applicable', citations: [], feedback: null, created_at: '' }, answer] }),
    })
    const router = renderAt('/copilot', copilotRoutes)
    await userEvent.type(await screen.findByLabelText('Your question'), 'VPN drops')
    await userEvent.click(screen.getByRole('button', { name: /Ask/ }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/copilot/c1'))
    expect(await screen.findByText('Cites sources')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '[1] VPN drops' })).toHaveAttribute('href', '/kb/a1')
    expect(calls.find((c) => c.key === 'POST /copilot/conversations/c1/messages')?.body).toEqual({ content: 'VPN drops' })
  })
})

describe('knowledge article', () => {
  it('renders a synthetic article and saves a rating', async () => {
    const article = {
      id: 'a1', title: 'VPN drops', body: '# Steps\n1. Open the client', category: null, status: 'published', visibility: 'all', document: null,
      average_rating: null, my_rating: null, created_at: '', updated_at: '2026-12-13T10:00:00Z', is_synthetic: true,
    }
    const calls = api({ 'GET /kb/articles/a1': () => json(article), 'PUT /kb/articles/a1/rating': () => new Response(null, { status: 204 }) })
    renderAt('/kb/a1', [{ path: '/kb/:id', element: <ArticlePage /> }])
    expect(await screen.findByRole('heading', { name: 'VPN drops' })).toBeInTheDocument()
    expect(screen.getByText('Synthetic data')).toBeInTheDocument()
    expect(screen.getByText('Open the client')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Rate 4 of 5' }))
    await waitFor(() => expect(calls.find((c) => c.key === 'PUT /kb/articles/a1/rating')?.body).toEqual({ rating: 4 }))
  })
})

describe('ticket AI panel', () => {
  const ticket = { id: 't1', status: 'triaged', priority: 'P4', severity: 'low', category: null, subcategory: null, assignment_group: null } as unknown as TicketDetail
  const suggestion: Suggestion = {
    id: 's1', kind: 'classification', status: 'pending', source: 'llm', confidence: 0.82, citations: [], verification: 'not_applicable',
    reasons: ['Mentions VPN disconnecting'], prompt_version: 'ticket_classify@v1', model_version: 'gemini:gemini-3.8-flash', created_at: '2026-12-13T10:00:00Z',
    payload: { fields: { category_id: null, subcategory_id: null, priority: 'P2', severity: 'medium', assignment_group_id: null } },
  }

  it('never applies a suggestion until an engineer accepts it', async () => {
    let decided = false
    const calls = api({
      'POST /auth/refresh': () => json(session),
      'GET /ai/status': () => json({ llm_configured: true, search_mode: 'keyword_only', ml_classifier: false, sla_model: false }),
      'GET /tickets/t1/suggestions': () => json([decided ? { ...suggestion, status: 'accepted' } : suggestion]),
      'GET /ticket-categories': () => json([]),
      'GET /assignment-groups': () => json([]),
      'POST /suggestions/s1/decision': () => {
        decided = true
        return json({ ...suggestion, status: 'accepted' })
      },
    })
    localStorage.setItem('nexops.csrf', 'csrf')
    const onApplied = vi.fn()
    renderAt('/t', [{ path: '/t', element: <AiPanel ticket={ticket} onApplied={onApplied} /> }])
    expect(await screen.findByText('Mentions VPN disconnecting')).toBeInTheDocument()
    expect(screen.getByText('Confidence 82%')).toBeInTheDocument()
    expect(calls.some((c) => c.key.startsWith('POST /suggestions'))).toBe(false)
    await userEvent.click(await screen.findByRole('button', { name: /Accept/ }))
    await waitFor(() => expect(onApplied).toHaveBeenCalled())
    expect(calls.find((c) => c.key === 'POST /suggestions/s1/decision')?.body).toEqual({ decision: 'accept' })
  })
})
