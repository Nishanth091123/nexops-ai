import type { TicketDetail } from './types'

export interface QuickReply { label: string; text: string }

const first = (name: string | undefined) => (name ? name.split(' ')[0] : 'there')
const day = (iso: string) => new Date(iso).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' })

/**
 * Ready-made replies that fit the ticket's situation (status, parts, expected date). They are
 * plain templates, so they work without any AI key; the person can edit them before sending.
 */
export function quickReplies(t: TicketDetail, side: 'staff' | 'employee'): QuickReply[] {
  if (side === 'employee') {
    const out: QuickReply[] = []
    if (t.status === 'waiting_on_user') out.push({ label: 'Here are the details', text: 'Here are the details you asked for:\n' })
    if (t.status === 'resolved') {
      out.push({ label: 'Works now, thanks', text: 'It works now. Thank you for the quick help!' })
      out.push({ label: 'Still not working', text: 'The problem is still there. What I see now:\n' })
    } else {
      out.push({ label: 'Any update?', text: `Hi, is there any update on ${t.number}?` })
      out.push({ label: 'It is urgent', text: 'This is blocking my work today. Could it be looked at soon? Impact:\n' })
      out.push({ label: 'Fixed itself', text: 'The problem seems to be fixed now. You can close this ticket.' })
    }
    return out
  }
  const hi = `Hi ${first(t.requester.full_name)},`
  const out: QuickReply[] = []
  if (!t.first_response_at && t.comments.every((c) => c.author_role !== 'engineer'))
    out.push({ label: 'Acknowledge', text: `${hi} thanks for raising ${t.number}. I am looking into it now and will update you here.` })
  out.push({ label: 'Need details', text: `${hi} could you share a screenshot of the error and the time it happened? It will help me fix this faster.` })
  out.push({ label: 'Restart & retry', text: `${hi} please restart the device, try again, and reply here to tell me whether the problem is still there.` })
  if (t.waiting_for_parts) out.push({ label: 'Part on the way', text: `${hi} the part needed for this fix has been requested. I will update you as soon as it arrives.` })
  if (t.eta_at) out.push({ label: 'Share fix date', text: `${hi} I expect to have this fixed by ${day(t.eta_at)}. I will keep you posted here.` })
  if (t.status === 'in_progress' || t.status === 'escalated')
    out.push({ label: 'Please confirm fix', text: `${hi} I have applied a fix. Please check and confirm it works for you.` })
  return out
}

/** Starting points for the resolution notes the employee will read. */
export function resolutionTemplates(t: TicketDetail): QuickReply[] {
  return [
    { label: 'Fixed', text: `Resolved: ${t.title}.\nWhat was done: \nIf it happens again, reopen this ticket or reply here.` },
    { label: 'Part replaced', text: `Resolved: replaced the faulty part and tested it.\nPart: \nIf it happens again, reopen this ticket.` },
    { label: 'Guided the user', text: 'Resolved: walked you through the steps below.\n1. \n2. \nIf it happens again, reopen this ticket.' },
    { label: 'Confirmed by user', text: 'Resolved: you confirmed the problem no longer happens after the fix. Thank you for confirming.' },
  ]
}

/** Put a template into the box: replace an empty box, otherwise add it on a new line. */
export function insertText(current: string, text: string): string {
  return current.trim() ? `${current.replace(/\s+$/, '')}\n${text}` : text
}
