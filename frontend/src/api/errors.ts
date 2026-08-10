/** A failed request, with a message that can be shown to the user. Status 0: never got a reply. */
export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

export const networkError = () =>
  new ApiError(0, 'Could not reach the server. Check your connection and try again.')

export async function toApiError(response: Response): Promise<ApiError> {
  let body: unknown = null
  try {
    body = await response.json()
  } catch {
    // Not JSON, such as a proxy error page
  }
  return new ApiError(response.status, describe(body) ?? fallback(response.status))
}

export function messageFor(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Something went wrong. Try again.'
}

/** FastAPI sends `{"detail": "text"}`, or a list of `{loc, msg}` for validation errors. */
function describe(body: unknown): string | null {
  if (typeof body !== 'object' || body === null || !('detail' in body)) return null
  const { detail } = body
  if (typeof detail === 'string') return detail || null
  if (!Array.isArray(detail)) return null
  const lines = detail.map(describeItem).filter((line) => line !== null)
  return lines.length > 0 ? lines.join('. ') : null
}

function describeItem(item: unknown): string | null {
  if (typeof item !== 'object' || item === null || !('msg' in item)) return null
  if (typeof item.msg !== 'string') return null
  const message = item.msg.replace(/^Value error, /, '')
  // loc is like ["body", "git_emails", 0]: name the field, not the position in it
  const loc: unknown[] = 'loc' in item && Array.isArray(item.loc) ? item.loc : []
  const field = loc.slice(1).findLast((part) => typeof part === 'string')
  return field ? `${humanise(field)}: ${message}` : message
}

function humanise(field: string): string {
  const words = field.replaceAll('_', ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

function fallback(status: number): string {
  if (status === 401) return 'Your session has ended. Sign in again.'
  if (status === 403) return 'You do not have access to this.'
  if (status === 404) return 'This does not exist, or it belongs to someone else.'
  if (status === 413) return 'That file is too large.'
  if (status === 429) return 'Too many requests. Wait a moment and try again.'
  if (status >= 500) return `The server had a problem (${status}). Try again in a moment.`
  return `The request failed (${status}).`
}
