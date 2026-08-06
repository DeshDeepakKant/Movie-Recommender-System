/**
 * The signed-in session: an access token in memory and a refresh token in localStorage.
 *
 * The server accepts each refresh token once and treats a second use as theft, ending every
 * session of that user. So a token must never be sent twice: calls in this tab share one
 * refresh, and a Web Lock makes other tabs wait and then read the token that replaced it.
 */
import { ApiError, networkError, toApiError } from './errors'
import type { Tokens } from './types'

export const REFRESH_KEY = 'ai-interviewer.refresh-token'
const USER_KEY = 'ai-interviewer.user-id'
const LOCK = 'ai-interviewer.refresh'

/** `signed-out` means the user pressed Sign out here; `none` means there was never a session. */
export type SessionState = 'active' | 'expired' | 'signed-out' | 'none'

let accessToken: string | null = null
let refreshing: Promise<string> | null = null
let ended: Exclude<SessionState, 'active'> = 'none'
const listeners = new Set<() => void>()

const notify = () => listeners.forEach((listener) => listener())

export function getSessionState(): SessionState {
  return localStorage.getItem(REFRESH_KEY) ? 'active' : ended
}

/** Calls back when the user signs in or out, in this tab or another one. */
export function subscribe(listener: () => void): () => void {
  const onStorage = (event: StorageEvent) => {
    if (event.key !== REFRESH_KEY && event.key !== null) return
    if (!localStorage.getItem(REFRESH_KEY)) accessToken = null
    listener()
  }
  listeners.add(listener)
  window.addEventListener('storage', onStorage)
  return () => {
    listeners.delete(listener)
    window.removeEventListener('storage', onStorage)
  }
}

export function startSession(tokens: Tokens): void {
  accessToken = tokens.access_token
  localStorage.setItem(REFRESH_KEY, tokens.refresh_token)
  notify()
}

export function endSession(reason: 'expired' | 'signed-out' = 'signed-out'): void {
  accessToken = null
  ended = reason
  localStorage.removeItem(REFRESH_KEY)
  localStorage.removeItem(USER_KEY)
  notify()
}

/** Records who this is, so other tabs notice when someone else signs in. */
export function rememberUser(id: string): void {
  if (localStorage.getItem(USER_KEY) !== id) localStorage.setItem(USER_KEY, id)
}

/** Calls back when another tab signs in as a different user. */
export function onUserSwitched(callback: () => void): () => void {
  const onStorage = (event: StorageEvent) => {
    if (event.key !== USER_KEY || !event.newValue) return
    accessToken = null
    callback()
  }
  window.addEventListener('storage', onStorage)
  return () => window.removeEventListener('storage', onStorage)
}

/** An access token to send. Pass the one that was just rejected to get a different one. */
export async function getAccessToken(rejected?: string): Promise<string> {
  if (accessToken && accessToken !== rejected) return accessToken
  return refresh()
}

function refresh(): Promise<string> {
  refreshing ??= withLock(rotate).finally(() => {
    refreshing = null
  })
  return refreshing
}

async function withLock(task: () => Promise<string>): Promise<string> {
  // Web Locks need HTTPS or localhost. Without them only this tab is protected.
  const locks = navigator.locks as LockManager | undefined
  return locks ? await locks.request(LOCK, task) : task()
}

async function rotate(): Promise<string> {
  // Read inside the lock: another tab may have just replaced the token
  const token = localStorage.getItem(REFRESH_KEY)
  if (!token) {
    notify()
    throw new ApiError(401, 'Your session has ended. Sign in again.')
  }
  let response: Response
  try {
    response = await fetch('/api/v1/auth/refresh', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: token }),
    })
  } catch {
    throw networkError()
  }
  // Signed out, or signed in again, while the request was running: leave that alone
  const superseded = localStorage.getItem(REFRESH_KEY) !== token
  if (!response.ok) {
    const error = await toApiError(response)
    if (!superseded && (response.status === 401 || response.status === 422)) endSession('expired')
    throw error
  }
  const tokens = (await response.json()) as Tokens
  if (superseded) throw new ApiError(401, 'Your session has ended. Sign in again.')
  accessToken = tokens.access_token
  localStorage.setItem(REFRESH_KEY, tokens.refresh_token)
  return tokens.access_token
}
