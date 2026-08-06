import { ApiError, networkError, toApiError } from './errors'
import type { paths } from './schema'
import { endSession, getAccessToken } from './session'

/* The types below read each request and response out of the generated OpenAPI types, so a call
 * with the wrong path, parameters or body does not compile. */

type Method = 'get' | 'post' | 'patch' | 'delete'

type PathFor<M extends Method> = {
  [P in keyof paths]: [NonNullable<paths[P][M]>] extends [never] ? never : P
}[keyof paths]

type Operation<M extends Method, P extends keyof paths> = NonNullable<paths[P][M]>

type ParamsOf<O> = O extends { parameters: { path: infer P extends object } }
  ? { params: P }
  : { params?: undefined }

type BodyOf<O> = O extends { requestBody: { content: infer C } }
  ? C extends { 'application/json': infer B }
    ? { body: B }
    : { body: FormData }
  : { body?: undefined }

type Options<O> = ParamsOf<O> & BodyOf<O> & { signal?: AbortSignal }

type Success = 200 | 201 | 202 | 204

type Result<O> = O extends { responses: infer R }
  ? {
      [S in keyof R & Success]: R[S] extends { content: { 'application/json': infer J } }
        ? J
        : undefined
    }[keyof R & Success]
  : never

type Arguments<O> =
  Record<never, never> extends Options<O> ? [options?: Options<O>] : [options: Options<O>]

/** Calls the API as the signed-in user, refreshing the access token once if it was rejected. */
export async function api<M extends Method, P extends PathFor<M>>(
  method: M,
  path: P,
  ...[options]: Arguments<Operation<M, P>>
): Promise<Result<Operation<M, P>>> {
  const call = prepare(method, path, options)
  const token = await getAccessToken()
  let response = await send(call, token)
  if (response.status === 401) {
    response = await send(call, await getAccessToken(token))
    if (response.status === 401) endSession('expired')
  }
  return read(response)
}

/** Calls an endpoint that needs no sign-in. A 401 from these means wrong credentials. */
export async function publicApi<M extends Method, P extends PathFor<M>>(
  method: M,
  path: P,
  ...[options]: Arguments<Operation<M, P>>
): Promise<Result<Operation<M, P>>> {
  return read(await send(prepare(method, path, options)))
}

interface Call {
  url: string
  init: RequestInit & { headers: Record<string, string> }
}

interface LooseOptions {
  params?: object
  body?: unknown
  signal?: AbortSignal
}

function prepare(method: Method, path: string, options: LooseOptions = {}): Call {
  const params = new Map<string, unknown>(Object.entries(options.params ?? {}))
  const url = path.replace(/\{(\w+)\}/g, (_, name: string) =>
    encodeURIComponent(String(params.get(name))),
  )
  const init: Call['init'] = {
    method: method.toUpperCase(),
    headers: {},
    signal: options.signal,
  }
  if (options.body instanceof FormData) {
    init.body = options.body // the browser sets the multipart boundary itself
  } else if (options.body !== undefined) {
    init.headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(options.body)
  }
  return { url, init }
}

async function send({ url, init }: Call, token?: string): Promise<Response> {
  const headers = token ? { ...init.headers, Authorization: `Bearer ${token}` } : init.headers
  try {
    return await fetch(url, { ...init, headers })
  } catch (error) {
    if (init.signal?.aborted) throw error
    throw networkError()
  }
}

async function read<T>(response: Response): Promise<T> {
  if (!response.ok) throw await toApiError(response)
  if (response.status === 204) return undefined as T
  try {
    return (await response.json()) as T
  } catch {
    throw new ApiError(response.status, 'The server sent a reply this page could not read.')
  }
}
