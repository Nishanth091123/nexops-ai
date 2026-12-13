import { describe, expect, it } from 'vitest'
import { parseSse } from '../lib/live'
import { statusMenuOptions, ALLOWED_TRANSITIONS } from '../lib/tickets'
import { changePercent, fileSize, initials, relativeTime } from '../lib/format'

describe('parseSse', () => {
  it('parses complete events and keeps the incomplete remainder', () => {
    const { events, rest } = parseSse('data: {"kind":"notification"}\n\n: heartbeat\n\ndata: {"kind":"ticket_changed","ticket_id":"t1"}\n\ndata: {"kin')
    expect(events).toEqual([{ kind: 'notification' }, { kind: 'ticket_changed', ticket_id: 't1' }])
    expect(rest).toBe('data: {"kin')
  })
  it('ignores malformed JSON', () => {
    expect(parseSse('data: not-json\n\n').events).toEqual([])
  })
})

describe('statusMenuOptions', () => {
  it('leaves resolve and escalate to their own actions', () => {
    expect(statusMenuOptions('in_progress')).toEqual(['waiting_on_user'])
    expect(statusMenuOptions('new')).toEqual(['triaged', 'in_progress', 'closed'])
  })
  it('only offers close on a resolved ticket (reopen has its own action)', () => {
    expect(statusMenuOptions('resolved')).toEqual(['closed'])
    expect(statusMenuOptions('closed')).toEqual([])
  })
  it('never offers a transition the state machine forbids', () => {
    for (const [from, to] of Object.entries(ALLOWED_TRANSITIONS)) {
      for (const s of statusMenuOptions(from as keyof typeof ALLOWED_TRANSITIONS)) expect(to).toContain(s)
    }
  })
})

describe('format helpers', () => {
  it('computes change percentages and refuses to divide by zero', () => {
    expect(changePercent(120, 100)).toBeCloseTo(20)
    expect(changePercent(80, 100)).toBeCloseTo(-20)
    expect(changePercent(5, 0)).toBeNull()
    expect(changePercent(null, 4)).toBeNull()
  })
  it('formats sizes, initials and relative times', () => {
    expect(fileSize(512)).toMatch(/512\s?B/)
    expect(initials('Priya  Raman Kumar')).toBe('PR')
    const now = Date.parse('2026-12-13T12:00:00Z')
    expect(relativeTime('2026-12-13T11:55:00Z', now)).toBe('5 minutes ago')
  })
})
