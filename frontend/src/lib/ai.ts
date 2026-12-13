/**
 * Knowledge base, AI suggestions and Copilot: types (mirroring docs/api/openapi.yaml),
 * the AI status hook and the Copilot SSE client.
 */
import { useQuery } from '@tanstack/react-query'
import { ApiError, api, getAccessToken, refreshSession, toError } from './api'
import type { CategoryRef, Priority, Severity, TicketSummary } from './types'

export type Verification = 'verified' | 'not_verified' | 'not_applicable'

export interface KbDocument {
  id: string
  article_id: string
  filename: string
  status: 'uploaded' | 'processing' | 'ready' | 'failed'
  error_message: string | null
  chunk_count: number
  flagged_chunk_count: number
  embedding_model: string | null
}
export interface Article {
  id: string
  title: string
  body: string | null
  category: CategoryRef | null
  status: 'draft' | 'published' | 'archived'
  visibility: 'all' | 'it_staff'
  document: KbDocument | null
  average_rating: number | null
  my_rating: number | null
  created_at: string
  updated_at: string
  is_synthetic: boolean
}
export interface Citation { chunk_id: string; article_id: string; title: string; page: number | null; snippet: string }
export interface SearchHit extends Citation { score: number }
export interface SearchResult { mode: 'hybrid' | 'keyword_only'; results: SearchHit[] }

export interface ClassificationFields {
  category_id: string | null
  subcategory_id: string | null
  priority: Priority | null
  severity: Severity | null
  assignment_group_id: string | null
}
export interface ClassificationSuggestion {
  fields: ClassificationFields
  urgency_score: number | null
  confidence: number
  reasons: string[]
  sources: { llm: Record<string, unknown> | null; ml: Record<string, unknown> | null }
  duplicates: { ticket: TicketSummary; relation: string; similarity: number | null }[]
}
export interface SolutionSource {
  type: 'kb' | 'ticket'
  title: string
  chunk_id?: string
  article_id?: string
  ticket_id?: string
  page?: number | null
  snippet?: string
  similarity?: number
}
export interface Suggestion {
  id: string
  kind: 'classification' | 'solution' | 'summary' | 'duplicate'
  status: 'pending' | 'applied' | 'accepted' | 'overridden' | 'rejected'
  payload: {
    fields?: ClassificationFields
    urgency_score?: number | null
    text?: string
    sources?: SolutionSource[] | Record<string, unknown>
    cited?: number[]
    model?: string
  }
  reasons: string[]
  confidence: number | null
  source: 'llm' | 'ml' | 'combined'
  citations: Citation[]
  verification: Verification
  prompt_version: string | null
  model_version: string | null
  created_at: string
}

export interface Conversation { id: string; title: string | null; ticket_id: string | null; created_at: string; updated_at: string }
export interface Message {
  id: string
  role: 'user' | 'assistant'
  content: string
  verification: Verification
  citations: Citation[]
  feedback: -1 | 1 | null
  created_at: string
}
export interface ConversationDetail extends Conversation { messages: Message[] }

export interface AiStatus {
  llm_configured: boolean
  search_mode: 'hybrid' | 'keyword_only'
  /** A trained ticket classifier is in production: triage works without an LLM. */
  ml_classifier: boolean
  /** A trained SLA-breach model is in production: staff see breach-risk scores. */
  sla_model: boolean
}

/** Triage suggestions are possible with an LLM, the trained classifier, or both. */
export const triageAvailable = (s: AiStatus | undefined): boolean => !!s && (s.llm_configured || s.ml_classifier)

export const SOURCE_LABEL: Record<'llm' | 'ml' | 'combined', string> = {
  llm: 'LLM',
  ml: 'Trained classifier',
  combined: 'LLM + trained classifier',
}

export function useAiStatus() {
  return useQuery({ queryKey: ['ai-status'], queryFn: () => api.get<AiStatus>('/ai/status'), staleTime: 60_000 })
}

export const SEARCH_MODE_LABEL: Record<SearchResult['mode'], string> = {
  hybrid: 'Hybrid search (semantic + keyword)',
  keyword_only: 'Keyword search (semantic model not configured)',
}

export const VERIFICATION_TEXT: Record<Verification, string> = {
  verified: 'Grounded: every step cites a knowledge source. Still check before acting.',
  not_verified: 'Not verified: parts of this answer are not backed by a cited source.',
  not_applicable: '',
}

/** Split text into plain parts and [n] citation markers, for rendering citation chips. */
export function splitCitations(text: string): (string | number)[] {
  const out: (string | number)[] = []
  let last = 0
  for (const m of text.matchAll(/\[(\d{1,2})\]/g)) {
    if (m.index > last) out.push(text.slice(last, m.index))
    out.push(Number(m[1]))
    last = m.index + m[0].length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

export interface SseEvent { event: string; data: Record<string, unknown> }

/** Parse complete `event:`/`data:` blocks; returns the unfinished tail to keep buffering. */
export function parseSseEvents(buffer: string): { events: SseEvent[]; rest: string } {
  const blocks = buffer.replace(/\r\n/g, '\n').split('\n\n')
  const rest = blocks.pop() ?? ''
  const events: SseEvent[] = []
  for (const block of blocks) {
    let event = 'message'
    const data: string[] = []
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) data.push(line.slice(5).trim())
    }
    if (!data.length) continue
    try {
      events.push({ event, data: JSON.parse(data.join('\n')) as Record<string, unknown> })
    } catch {
      /* ignore malformed block */
    }
  }
  return { events, rest }
}

/**
 * Send a Copilot message and stream the reply. fetch() is used instead of EventSource so the
 * bearer token travels in a header. Errors before the stream starts are thrown as ApiError.
 */
export async function streamCopilot(conversationId: string, content: string, onEvent: (e: SseEvent) => void, signal?: AbortSignal): Promise<void> {
  const send = () =>
    fetch(`/api/v1/copilot/conversations/${conversationId}/messages`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getAccessToken() ?? ''}` },
      body: JSON.stringify({ content }),
      credentials: 'same-origin',
      signal,
    })
  let resp: Response
  try {
    resp = await send()
    if (resp.status === 401 && (await refreshSession())) resp = await send()
  } catch (err) {
    if (signal?.aborted) return
    void err
    throw new ApiError(0, 'network_error', 'Cannot reach the server. Check your connection and try again.', null)
  }
  if (!resp.ok || !resp.body) throw await toError(resp)
  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    const parsed = parseSseEvents(buffer + decoder.decode(value, { stream: true }))
    buffer = parsed.rest
    parsed.events.forEach(onEvent)
  }
  if (buffer.trim()) parseSseEvents(buffer + '\n\n').events.forEach(onEvent)
}
