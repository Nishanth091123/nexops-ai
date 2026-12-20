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

const LOCK = 'nexops-live-stream'
const CHANNEL = 'nexops-live-events'

/**
 * Browsers allow only 6 open HTTP/1.1 connections per site. One stream per tab used them up once
 * a few tabs were open, and every other request then waited forever. So only one tab (the holder
 * of a Web Lock) keeps the stream open and passes each event to the other tabs over a
 * BroadcastChannel; when that tab closes, another one takes over.
 */
export function useLiveUpdates(enabled: boolean): void {
  const queryClient = useQueryClient()
  useEffect(() => {
    if (!enabled) return
    let stopped = false
    let controller: AbortController | null = null
    let retry = 1000
    const lockAbort = new AbortController()
    const channel = typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel(CHANNEL)

    const handle = (event: LiveEvent) => {
      if (event.kind === 'notification') void queryClient.invalidateQueries({ queryKey: ['notifications'] })
      if (event.kind === 'ticket_changed') {
        void queryClient.invalidateQueries({ queryKey: ['tickets'] })
        void queryClient.invalidateQueries({ queryKey: ['dashboard'] })
        if (event.ticket_id) void queryClient.invalidateQueries({ queryKey: ['ticket', event.ticket_id] })
      }
    }
    if (channel) channel.onmessage = (m: MessageEvent<LiveEvent>) => handle(m.data)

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
              for (const event of parsed.events) {
                handle(event)
                channel?.postMessage(event)
              }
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

    if (typeof navigator !== 'undefined' && navigator.locks) {
      // Waits until no other tab holds the lock; held until this tab stops (unmount or close).
      navigator.locks.request(LOCK, { signal: lockAbort.signal }, () => connect()).catch(() => undefined)
    } else {
      void connect()
    }
    return () => {
      stopped = true
      lockAbort.abort()
      controller?.abort()
      channel?.close()
    }
  }, [enabled, queryClient])
}
