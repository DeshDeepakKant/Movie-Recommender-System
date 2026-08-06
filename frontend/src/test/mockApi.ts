import { vi } from 'vitest'

export interface ApiCall {
  /** Like "PATCH /auth/me", without the /api/v1 prefix. */
  route: string
  body: unknown
  token: string | null
}

/** A reply: a JSON value, a Response, or a function of the call that returns either. */
type Reply = unknown

export const failure = (status: number, detail: unknown) => Response.json({ detail }, { status })
export const noContent = () => new Response(null, { status: 204 })

/** Replaces fetch with a table of routes, and returns the list of calls made so far. */
export function mockApi(routes: Record<string, Reply>): ApiCall[] {
  const calls: ApiCall[] = []
  const all: Record<string, Reply> = {
    'GET /config': { demo_mode: false, voice_enabled: false },
    ...routes,
  }
  vi.stubGlobal('fetch', async (url: string, init: RequestInit = {}) => {
    const route = `${init.method ?? 'GET'} ${url.replace('/api/v1', '')}`
    const authorization = new Headers(init.headers).get('Authorization')
    const body: unknown = typeof init.body === 'string' ? JSON.parse(init.body) : init.body
    const call = { route, body, token: authorization?.replace('Bearer ', '') ?? null }
    calls.push(call)
    if (!(route in all)) {
      console.error(`mockApi has no route for ${route}`)
      return failure(404, 'Not found')
    }
    const entry = all[route]
    const reply: unknown = await (typeof entry === 'function'
      ? (entry as (call: ApiCall) => unknown)(call)
      : entry)
    return reply instanceof Response ? reply : Response.json(reply)
  })
  return calls
}

export const callsTo = (calls: ApiCall[], route: string) =>
  calls.filter((call) => call.route === route)
