/**
 * Live updates over the server-sent events stream (/notifications/stream).
 * fetch() is used instead of EventSource so the bearer token travels in a header, never in the URL.
 */
import { useEffect } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { getAccessToken, refreshSession } from './api'

interface LiveEvent { kind: string; ticket_id?: string }

export function parseSse(buffer: string): { events: LiveEvent[]; rest: string } {
  const events: LiveEvent[] = []
  const blocks = buffer.split('\n\n')
  const rest = blocks.pop() ?? ''
  for (const block of blocks) {
    const data = block
      .split('\n')
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trim())
      .join('\n')
    if (!data) continue
    try {
      events.push(JSON.parse(data) as LiveEvent)
    } catch {
      /* ignore malformed */
    }
  }
  return { events, rest }
}

export function useLiveUpdates(enabled: boolean): void {
  const queryClient = useQueryClient()
  useEffect(() => {
    if (!enabled) return
    let stopped = false
    let controller: AbortController | null = null
    let retry = 1000

    const handle = (event: LiveEvent) => {
      if (event.kind === 'notification') void queryClient.invalidateQueries({ queryKey: ['notifications'] })
      if (event.kind === 'ticket_changed') {
        void queryClient.invalidateQueries({ queryKey: ['tickets'] })
        void queryClient.invalidateQueries({ queryKey: ['dashboard'] })
        if (event.ticket_id) void queryClient.invalidateQueries({ queryKey: ['ticket', event.ticket_id] })
      }
    }

    const connect = async () => {
      while (!stopped) {
        controller = new AbortController()
        try {
          const resp = await fetch('/api/v1/notifications/stream', {
            headers: { Authorization: `Bearer ${getAccessToken() ?? ''}`, Accept: 'text/event-stream' },
            signal: controller.signal,
          })
          if (resp.status === 401) await refreshSession()
          if (resp.ok && resp.body) {
            retry = 1000
            const reader = resp.body.pipeThrough(new TextDecoderStream()).getReader()
            let buffer = ''
            for (;;) {
              const { value, done } = await reader.read()
              if (done) break
              const parsed = parseSse(buffer + value)
              buffer = parsed.rest
              parsed.events.forEach(handle)
            }
          }
        } catch {
          /* network drop or abort; retry below */
        }
        if (stopped) return
        await new Promise((r) => setTimeout(r, retry))
        retry = Math.min(retry * 2, 30000)
      }
    }
    void connect()
    return () => {
      stopped = true
      controller?.abort()
    }
  }, [enabled, queryClient])
}
