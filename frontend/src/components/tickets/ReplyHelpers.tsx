import { Zap } from 'lucide-react'
import type { QuickReply } from '../../lib/replies'

/** Quick-reply chips (templates, always available). */
export function QuickReplies({ replies, onPick }: { replies: QuickReply[]; onPick: (text: string) => void }) {
  if (!replies.length) return null
  return (
    <div className="flex flex-wrap items-center gap-1.5" aria-label="Quick replies" role="group">
      <Zap aria-hidden className="size-3.5 text-text-subtle" />
      {replies.map((r) => (
        <button
          key={r.label}
          type="button"
          onClick={() => onPick(r.text)}
          className="rounded-full border border-border bg-surface-2/60 px-2.5 py-0.5 text-xs text-text-muted hover:border-primary hover:text-text"
        >
          {r.label}
        </button>
      ))}
    </div>
  )
}
