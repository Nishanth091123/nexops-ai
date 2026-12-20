import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { portalFor } from '../lib/portal'
import { homeFor } from '../lib/routes'
import { mailtoLink, minutesLabel } from '../lib/work'
import { StatusTimeline } from '../components/tickets/StatusTimeline'
import { EmailButtons } from '../components/tickets/EmailButton'
import type { TicketDetail } from '../lib/types'

const ticket: TicketDetail = {
  id: 't1',
  number: 'PD-000042',
  title: 'Laptop fan is loud',
  status: 'in_progress',
  priority: 'P3',
  severity: 'medium',
  category: { id: 'c1', name: 'Hardware' },
  requester: { id: 'e1', full_name: 'Karthik Subramanian' },
  assignee: { id: 'a1', full_name: 'Arjun Mehta' },
  assignment_group: { id: 'g1', name: 'Desktop Support' },
  created_at: '2026-12-20T05:00:00Z',
  resolution_due_at: '2026-12-23T05:00:00Z',
  sla_state: 'ok',
  sla_risk_score: null,
  ai_confidence: null,
  is_synthetic: false,
  description: 'It is very loud.',
  source: 'portal',
  subcategory: null,
  urgency_score: null,
  category_set_by: 'human',
  priority_set_by: null,
  response_due_at: null,
  first_response_at: null,
  resolved_at: null,
  resolution_notes: null,
  escalation_level: 0,
  rating: null,
  department: null,
  eta_at: '2026-12-22T10:00:00Z',
  waiting_for_parts: true,
  requester_email: 'karthik.subramanian@demo.example.com',
  assignee_email: 'arjun.mehta@demo.example.com',
  comments: [],
  attachments: [],
}

describe('portals', () => {
  it('picks the portal from permissions, not from the role name', () => {
    expect(portalFor(['dashboard.view', 'ticket.update'])).toBe('management')
    expect(portalFor(['ticket.update', 'ticket.read.all'])).toBe('agent')
    expect(portalFor(['ticket.create', 'ticket.read.own'])).toBe('employee')
    expect(homeFor(['dashboard.view'])).toBe('/manage')
    expect(homeFor(['ticket.update'])).toBe('/agent')
    expect(homeFor(['ticket.create'])).toBe('/portal')
  })

  it('builds a mailto link with the address, subject and body encoded', () => {
    const link = mailtoLink('arjun.mehta@demo.example.com', '[PD-000042] Fan & noise', 'Hello,\nLine two')
    expect(link.startsWith('mailto:arjun.mehta@demo.example.com?')).toBe(true)
    const params = new URLSearchParams(link.split('?')[1])
    expect(params.get('subject')).toBe('[PD-000042] Fan & noise')
    expect(params.get('body')).toBe('Hello,\nLine two')
    expect(link).not.toContain('+')
    expect(mailtoLink(null, 's', 'b').startsWith('mailto:?')).toBe(true)
    expect(minutesLabel(135)).toBe('2h 15m')
    expect(minutesLabel(null)).toBe('—')
  })

  it('shows the employee who is working on it, the expected fix date and parts', () => {
    render(<StatusTimeline ticket={ticket} />)
    expect(screen.getByText('Arjun Mehta')).toBeInTheDocument()
    expect(screen.getByText(/Expected fix by/)).toBeInTheDocument()
    expect(screen.getByText('Waiting for a spare part')).toBeInTheDocument()
    expect(screen.getByText('In progress').closest('li')).toHaveAttribute('aria-current', 'step')
  })

  it('says "Waiting on you" when IT needs a reply', () => {
    render(<StatusTimeline ticket={{ ...ticket, status: 'waiting_on_user', waiting_for_parts: false }} />)
    expect(screen.getByText('Waiting on you')).toBeInTheDocument()
  })

  it('emails the right person in each portal', () => {
    const { unmount } = render(
      <MemoryRouter>
        <EmailButtons ticket={ticket} portal="employee" />
      </MemoryRouter>,
    )
    expect(screen.getByRole('link', { name: /Email/ })).toHaveAttribute('href', expect.stringContaining('mailto:arjun.mehta@demo.example.com'))
    unmount()
    render(
      <MemoryRouter>
        <EmailButtons ticket={ticket} portal="management" />
      </MemoryRouter>,
    )
    expect(screen.getByRole('link', { name: 'Email requester' })).toHaveAttribute('href', expect.stringContaining('mailto:karthik.subramanian@demo.example.com'))
    expect(screen.getByRole('link', { name: 'Email engineer' })).toHaveAttribute('href', expect.stringContaining('subject=%5BPD-000042%5D'))
  })
})
