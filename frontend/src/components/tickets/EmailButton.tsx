import { Mail } from 'lucide-react'
import { STATUS_LABEL } from '../../lib/format'
import type { TicketDetail } from '../../lib/types'
import { mailtoLink } from '../../lib/work'
import type { Portal } from '../../lib/portal'

interface Target { key: string; label: string; to: string | null | undefined; name: string | undefined }

function targets(t: TicketDetail, portal: Portal): Target[] {
  const requester = { key: 'requester', label: 'Email requester', to: t.requester_email, name: t.requester.full_name }
  const engineer = { key: 'engineer', label: 'Email engineer', to: t.assignee_email, name: t.assignee?.full_name }
  if (portal === 'employee') return [{ ...engineer, label: 'Email' }]
  if (portal === 'agent') return [{ ...requester, label: 'Email' }]
  return t.assignee ? [requester, engineer] : [requester]
}

/**
 * Opens the mail app on this computer (Outlook, Gmail in the browser, Mail…) with the address,
 * subject and ticket summary filled in. PraganyaDesk does not send the email itself, so no mail
 * password or SMTP setup is needed; the person can still edit everything before sending.
 */
export function EmailButtons({ ticket: t, portal }: { ticket: TicketDetail; portal: Portal }) {
  const link = `${window.location.origin}/tickets/${t.id}`
  return (
    <>
      {targets(t, portal).map((target) => {
        const greeting = target.name ? `Hello ${target.name.split(' ')[0]},` : 'Hello,'
        const body = [
          greeting,
          '',
          '',
          '',
          '---',
          `Ticket: ${t.number} - ${t.title}`,
          `Status: ${STATUS_LABEL[t.status] ?? t.status} · Priority: ${t.priority}`,
          t.eta_at ? `Expected fix date: ${new Date(t.eta_at).toLocaleDateString()}` : null,
          `Open in PraganyaDesk: ${link}`,
        ]
          .filter((l) => l !== null)
          .join('\n')
        const subject = `[${t.number}] ${t.title}`
        return (
          <a
            key={target.key}
            href={mailtoLink(target.to, subject, body)}
            title={target.to ? `Opens your mail app to write to ${target.to}` : 'Opens your mail app; add the address yourself'}
            className="inline-flex h-9 items-center justify-center gap-2 rounded-control border border-border bg-surface-2 px-4 font-medium text-text transition-colors hover:bg-border"
          >
            <Mail className="size-4" /> {target.label}
          </a>
        )
      })}
    </>
  )
}
