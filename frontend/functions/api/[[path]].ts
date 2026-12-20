/**
 * Cloudflare Pages Function: forwards /api/* to the NexOps AI API on Render.
 *
 * The browser only ever talks to the Pages address, so cookies and CSRF stay same-origin and
 * no CORS is needed. The function adds the shared EDGE_SECRET header (the API refuses requests
 * without it) and replaces X-Forwarded-For with the real client IP for rate limits and audit.
 * Set API_ORIGIN and EDGE_SECRET under Pages > Settings > Variables and Secrets.
 */
interface Env {
  API_ORIGIN?: string
  EDGE_SECRET?: string
}

interface PagesContext {
  request: Request
  env: Env
}

const HOP_BY_HOP = ['connection', 'keep-alive', 'transfer-encoding', 'upgrade', 'host', 'x-edge-secret', 'x-forwarded-for', 'x-real-ip']

function notConfigured(): Response {
  const body = { error: { code: 'edge_not_configured', message: 'The API address is not configured on this site yet.' } }
  return new Response(JSON.stringify(body), { status: 503, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' } })
}

export async function onRequest({ request, env }: PagesContext): Promise<Response> {
  if (!env.API_ORIGIN || !env.EDGE_SECRET) return notConfigured()
  const incoming = new URL(request.url)
  const target = new URL(incoming.pathname + incoming.search, env.API_ORIGIN)

  const headers = new Headers()
  request.headers.forEach((value, name) => {
    if (!HOP_BY_HOP.includes(name.toLowerCase())) headers.set(name, value)
  })
  headers.set('X-Edge-Secret', env.EDGE_SECRET)
  const ip = request.headers.get('CF-Connecting-IP')
  if (ip) headers.set('X-Forwarded-For', ip)
  headers.set('X-Forwarded-Proto', 'https')

  const hasBody = !['GET', 'HEAD'].includes(request.method)
  // Request bodies are small (JSON, uploads up to MAX_UPLOAD_MB) and are buffered; responses
  // stream straight through, so live updates (server-sent events) keep working.
  return fetch(target.toString(), {
    method: request.method,
    headers,
    body: hasBody ? await request.arrayBuffer() : undefined,
    redirect: 'manual',
  })
}
