import { useMutation } from '@tanstack/react-query'
import { Sparkles } from 'lucide-react'
import { useState } from 'react'
import { api, ApiError } from '../../lib/api'
import { useToast } from '../../lib/toast'
import { HonestyLabel } from '../ui/Badge'
import { Button } from '../ui/Button'

/**
 * "AI suggest": drafts the text from this ticket's public conversation. The draft lands in the
 * box for the engineer to edit; it is never sent by itself.
 */
export function useAiSuggest(ticketId: string, kind: 'reply' | 'resolution', onText: (text: string) => void) {
  const toast = useToast()
  const [state, setState] = useState<'idle' | 'drafted' | 'not-configured'>('idle')
  const m = useMutation({
    mutationFn: () => api.post<{ text: string }>(`/tickets/${ticketId}/reply-suggestion`, { kind }),
    onSuccess: (d) => {
      onText(d.text)
      setState('drafted')
    },
    onError: (err) => {
      if (err instanceof ApiError && err.code === 'ai_not_configured') setState('not-configured')
      else toast.error(err)
    },
  })
  const button = (
    <Button variant="ai" size="sm" disabled={m.isPending} onClick={() => m.mutate()}>
      <Sparkles className="size-4" /> {m.isPending ? 'Drafting…' : 'AI suggest'}
    </Button>
  )
  const notice =
    state === 'drafted' ? (
      <p className="flex flex-wrap items-center gap-2 text-xs text-text-muted" data-testid="ai-reply-notice">
        <HonestyLabel kind="ai-suggestion" /> Drafted by AI from this ticket. Check and edit it; it is sent only when you press the button.
      </p>
    ) : state === 'not-configured' ? (
      <p className="flex flex-wrap items-center gap-2 text-xs text-text-muted">
        <HonestyLabel kind="not-configured" /> AI suggestions need a Gemini API key (added at deployment). Use the quick replies for now.
      </p>
    ) : null
  return { button, notice, reset: () => setState('idle') }
}
