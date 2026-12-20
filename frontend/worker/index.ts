/**
 * Cloudflare Worker (static assets + API proxy): the same site as the Pages setup, for
 * Cloudflare's "Workers & Pages → Create → Worker → Import a repository" flow.
 *
 * /api/* runs this code first and is forwarded to the API on Render (functions/api/[[path]].ts
 * explains the proxy). Every other path is a file from dist/, and unknown paths get index.html
 * (single-page app). _headers in dist/ adds the security headers to those files.
 */
import { onRequest as proxyApi } from '../functions/api/[[path]]'

interface Env {
  API_ORIGIN?: string
  EDGE_SECRET?: string
  ASSETS: { fetch: (request: Request) => Promise<Response> }
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const { pathname } = new URL(request.url)
    if (pathname === '/api' || pathname.startsWith('/api/')) return proxyApi({ request, env })
    return env.ASSETS.fetch(request)
  },
}
