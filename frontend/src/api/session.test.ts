import { beforeEach, describe, expect, it, vi } from 'vitest'
import { callsTo, failure, mockApi } from '../test/mockApi'
import { aUser } from '../test/fixtures'
import { REFRESH_KEY } from './session'

const ME = 'GET /auth/me'
const REFRESH = 'POST /auth/refresh'

/** A fresh copy of the modules: what one browser tab has in memory. */
async function openTab() {
  vi.resetModules()
  const [{ api }, session] = await Promise.all([import('./client'), import('./session')])
  return { me: () => api('get', '/api/v1/auth/me'), ...session }
}

/** A server that rotates refresh tokens and, like the real one, punishes reuse. */
function rotatingServer() {
  let serial = 1
  let valid: string | null = 'refresh-1'
  const accepted = new Set<string>()
  const calls = mockApi({
    [REFRESH]: async ({ body }: { body: { refresh_token: string } }) => {
      await new Promise((resolve) => setTimeout(resolve, 5))
      if (body.refresh_token !== valid) {
        valid = null
        return failure(401, 'Invalid refresh token')
      }
      serial += 1
      valid = `refresh-${serial}`
      accepted.add(`access-${serial}`)
      return { access_token: `access-${serial}`, refresh_token: valid }
    },
    [ME]: ({ token }: { token: string | null }) =>
      token && accepted.has(token) ? aUser() : failure(401, 'Not authenticated'),
  })
  return { calls, revokeAccess: () => accepted.clear() }
}

/** The part of the Web Locks API we use: one holder at a time, shared by every "tab". */
function installLocks() {
  let queue: Promise<unknown> = Promise.resolve()
  vi.stubGlobal(
    'navigator',
    Object.create(navigator, {
      locks: {
        value: {
          request: (_name: string, task: () => Promise<unknown>) => {
            const result = queue.then(task)
            queue = result.catch(() => undefined)
            return result
          },
        },
      },
    }),
  )
}

beforeEach(() => localStorage.setItem(REFRESH_KEY, 'refresh-1'))

describe('refreshing the session', () => {
  it('uses one refresh for many requests rejected at the same time', async () => {
    const { calls, revokeAccess } = rotatingServer()
    const tab = await openTab()
    await tab.me()
    revokeAccess()

    const users = await Promise.all([tab.me(), tab.me(), tab.me(), tab.me()])

    expect(users).toHaveLength(4)
    expect(callsTo(calls, REFRESH)).toHaveLength(2) // one on load, one for all four
    expect(localStorage.getItem(REFRESH_KEY)).toBe('refresh-3')
  })

  it('does not refresh again when a request sent with the old token fails late', async () => {
    const tab = await openTab()
    let rejectSlowRequest = () => {}
    const calls = mockApi({
      [REFRESH]: { access_token: 'new', refresh_token: 'refresh-2' },
      [ME]: async ({ token }: { token: string }) => {
        if (token === 'new') return aUser()
        if (callsTo(calls, ME).length === 1) {
          await new Promise<void>((resolve) => (rejectSlowRequest = resolve))
        }
        return failure(401, 'Not authenticated')
      },
    })
    tab.startSession({ access_token: 'old', refresh_token: 'refresh-1' })

    const slow = tab.me()
    await tab.me()
    rejectSlowRequest()
    await slow

    expect(callsTo(calls, REFRESH)).toHaveLength(1)
  })

  it('never sends the same refresh token from two tabs', async () => {
    installLocks()
    const { calls } = rotatingServer()
    const first = await openTab()
    const second = await openTab()

    await Promise.all([first.me(), second.me()])

    expect(callsTo(calls, REFRESH).map(({ body }) => body)).toEqual([
      { refresh_token: 'refresh-1' },
      { refresh_token: 'refresh-2' },
    ])
    expect(first.getSessionState()).toBe('active')
  })

  it('ends the session when the refresh token is rejected', async () => {
    mockApi({ [REFRESH]: failure(401, 'Invalid refresh token') })
    const tab = await openTab()
    const onChange = vi.fn()
    const unsubscribe = tab.subscribe(onChange)

    await expect(tab.me()).rejects.toMatchObject({ status: 401 })

    expect(tab.getSessionState()).toBe('expired')
    expect(onChange).toHaveBeenCalled()
    unsubscribe()
  })

  it('keeps the session when the server cannot be reached or is broken', async () => {
    const tab = await openTab()
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('Failed to fetch')))
    await expect(tab.me()).rejects.toMatchObject({ status: 0 })
    expect(tab.getSessionState()).toBe('active')

    mockApi({ [REFRESH]: failure(503, 'Down') })
    await expect(tab.me()).rejects.toMatchObject({ status: 503 })
    expect(tab.getSessionState()).toBe('active')
  })

  it('stays signed out when the user signs out during a refresh', async () => {
    rotatingServer()
    const tab = await openTab()
    const request = tab.me()
    tab.endSession()

    await expect(request).rejects.toMatchObject({ status: 401 })
    expect(localStorage.getItem(REFRESH_KEY)).toBeNull()
  })

  it('forgets the access token when another tab signs out', async () => {
    rotatingServer()
    const tab = await openTab()
    await tab.me()
    const unsubscribe = tab.subscribe(() => {})

    localStorage.removeItem(REFRESH_KEY)
    window.dispatchEvent(new StorageEvent('storage', { key: REFRESH_KEY }))

    await expect(tab.me()).rejects.toMatchObject({ status: 401 })
    unsubscribe()
  })
})
