/**
 * HTTP client for the PraganyaDesk AI API.
 * - The access token lives only in memory; the refresh token is an HttpOnly cookie the
 *   browser sends to /api/v1/auth/refresh. The CSRF token is kept in localStorage so a
 *   page reload or a new tab can restore the session. It is not secret on its own: it only
 *   works together with the HttpOnly cookie, and SameSite=Strict blocks cross-site use.
 * - A 401 triggers one silent refresh (shared by concurrent requests), then a retry.
 * - Errors are thrown as ApiError with the server's code, message and request ID.
 */
import type { TokenResponse } from './types'

const BASE = '/api/v1'
const CSRF_KEY = 'nexops.csrf'

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly requestId: string | null
  readonly details: { field?: string; issue?: string }[]

  constructor(status: number, code: string, message: string, requestId: string | null, details: ApiError['details'] = []) {
    super(message)
    this.status = status
    this.code = code
    this.requestId = requestId
    this.details = details
  }
}

let accessToken: string | null = null
let refreshing: Promise<TokenResponse | null> | null = null
let onSessionChange: ((session: TokenResponse | null) => void) | null = null

export function setSessionListener(listener: (session: TokenResponse | null) => void): void {
  onSessionChange = listener
}

export function applySession(session: TokenResponse | null): void {
  accessToken = session?.access_token ?? null
  if (session) localStorage.setItem(CSRF_KEY, session.csrf_token)
  else localStorage.removeItem(CSRF_KEY)
  onSessionChange?.(session)
}

export function getAccessToken(): string | null {
  return accessToken
}

export async function toError(resp: Response): Promise<ApiError> {
  const requestId = resp.headers.get('X-Request-ID')
  try {
    const body = (await resp.json()) as { error?: { code: string; message: string; details?: ApiError['details'] } }
    if (body.error) return new ApiError(resp.status, body.error.code, body.error.message, requestId, body.error.details ?? [])
  } catch {
    /* not JSON */
  }
  return new ApiError(resp.status, 'http_error', `Request failed (${resp.status}).`, requestId)
}

/** Restore or extend the session using the refresh cookie. Returns null when signed out. */
export function refreshSession(): Promise<TokenResponse | null> {
  const csrf = localStorage.getItem(CSRF_KEY)
  if (!csrf) return Promise.resolve(null)
  refreshing ??= fetch(`${BASE}/auth/refresh`, { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRF-Token': csrf } })
    .then(async (resp) => {
      if (!resp.ok) {
        applySession(null)
        return null
      }
      const session = (await resp.json()) as TokenResponse
      applySession(session)
      return session
    })
    .catch(() => null)
    .finally(() => {
      refreshing = null
    })
  return refreshing
}

export interface RequestOptions {
  method?: string
  body?: unknown
  form?: FormData
  query?: Record<string, string | number | boolean | string[] | null | undefined>
  headers?: Record<string, string>
  raw?: boolean
}

function buildUrl(path: string, query?: RequestOptions['query']): string {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value === undefined || value === null || value === '') continue
    if (Array.isArray(value)) value.forEach((v) => params.append(key, v))
    else params.set(key, String(value))
  }
  const qs = params.toString()
  return `${BASE}${path}${qs ? `?${qs}` : ''}`
}

async function send(path: string, opts: RequestOptions): Promise<Response> {
  const headers: Record<string, string> = { ...opts.headers }
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`
  let body: BodyInit | undefined
  if (opts.form) body = opts.form
  else if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(opts.body)
  }
  return fetch(buildUrl(path, opts.query), { method: opts.method ?? 'GET', headers, body, credentials: 'same-origin' })
}

export async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  let resp: Response
  try {
    resp = await send(path, opts)
    if (resp.status === 401 && !path.startsWith('/auth/login') && (await refreshSession())) {
      resp = await send(path, opts)
    }
  } catch {
    throw new ApiError(0, 'network_error', 'Cannot reach the server. Check your connection and try again.', null)
  }
  if (!resp.ok) throw await toError(resp)
  if (opts.raw) return resp as unknown as T
  if (resp.status === 204) return undefined as T
  const text = await resp.text() // 202 may or may not carry a body (KB uploads do)
  return (text ? JSON.parse(text) : undefined) as T
}

export const api = {
  get: <T>(path: string, query?: RequestOptions['query']) => request<T>(path, { query }),
  post: <T>(path: string, body?: unknown, headers?: Record<string, string>) => request<T>(path, { method: 'POST', body: body ?? {}, headers }),
  patch: <T>(path: string, body: unknown) => request<T>(path, { method: 'PATCH', body }),
  put: <T>(path: string, body: unknown) => request<T>(path, { method: 'PUT', body }),
  delete: <T>(path: string) => request<T>(path, { method: 'DELETE' }),
  upload: <T>(path: string, form: FormData) => request<T>(path, { method: 'POST', form }),
}

/** Download a protected file (attachments, CSV export) with the bearer token. */
export async function download(path: string, query?: RequestOptions['query'], fallbackName = 'download'): Promise<void> {
  const resp = await request<Response>(path, { query, raw: true })
  const disposition = resp.headers.get('Content-Disposition') ?? ''
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition)
  const name = match ? decodeURIComponent(match[1]) : fallbackName
  const url = URL.createObjectURL(await resp.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  URL.revokeObjectURL(url)
}
