import { screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { getSessionState } from '../api/session'
import type { Role } from '../api/types'
import { aUser } from '../test/fixtures'
import { callsTo, failure, mockApi } from '../test/mockApi'
import { renderApp } from '../test/renderApp'

const TOKENS = { access_token: 'access-1', refresh_token: 'refresh-1' }
const LISTS = {
  'GET /resumes': [],
  'GET /projects': [],
  'GET /interviews': [],
  'GET /reviewer/interviews': [],
}
const path = () => screen.getByTestId('path').textContent

describe('signing in', () => {
  it('signs in and opens the page that was asked for', async () => {
    mockApi({ ...LISTS, 'POST /auth/login': TOKENS, 'GET /auth/me': aUser() })
    const { user } = renderApp('/projects?from=mail', { signedIn: false })
    await waitFor(() => expect(path()).toBe('/login'))

    await user.type(screen.getByLabelText('Email'), 'asha@example.com')
    await user.type(screen.getByLabelText('Password'), 'correct horse')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    await waitFor(() => expect(path()).toBe('/projects?from=mail'))
  })

  it('shows why signing in failed, without trying to refresh', async () => {
    const calls = mockApi({ 'POST /auth/login': failure(401, 'Wrong email or password') })
    const { user } = renderApp('/login', { signedIn: false })
    await user.type(screen.getByLabelText('Email'), 'asha@example.com')
    await user.type(screen.getByLabelText('Password'), 'wrong')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Wrong email or password')
    expect(callsTo(calls, 'POST /auth/refresh')).toHaveLength(0)
  })

  it('checks the password length before registering, then signs the new user in', async () => {
    const calls = mockApi({
      ...LISTS,
      'POST /auth/register': aUser(),
      'POST /auth/login': TOKENS,
      'GET /auth/me': aUser(),
    })
    const { user } = renderApp('/register', { signedIn: false })
    await user.type(screen.getByLabelText('Email'), 'asha@example.com')
    await user.type(screen.getByLabelText('Password'), 'too short')
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Use at least 10 characters.')
    expect(callsTo(calls, 'POST /auth/register')).toHaveLength(0)

    await user.type(screen.getByLabelText('Password'), ' no more')
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    await waitFor(() => expect(path()).toBe('/projects'))
  })

  it('says so when the session has ended', async () => {
    mockApi({
      'GET /auth/me': failure(401, 'Not authenticated'),
      'POST /auth/refresh': failure(401, 'Invalid refresh token'),
    })
    renderApp('/projects')
    expect(await screen.findByText(/Your session has ended/)).toBeInTheDocument()
    expect(path()).toBe('/login')
  })

  it('offers a retry, not the sign-in page, when the server is down', async () => {
    mockApi({ 'GET /auth/me': failure(503, 'Database is down') })
    renderApp('/projects')
    expect(await screen.findByRole('button', { name: 'Try again' })).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Database is down')
    expect(getSessionState()).toBe('active')
  })

  it('signs out and does not send the next person to the last page', async () => {
    mockApi({
      ...LISTS,
      'GET /auth/me': aUser({ role: 'reviewer' }),
      'POST /auth/login': TOKENS,
    })
    const { user, queryClient } = renderApp('/review?mode=practice')
    await user.click(await screen.findByRole('button', { name: 'Sign out' }))
    await waitFor(() => expect(path()).toBe('/login'))
    expect(queryClient.getQueryData(['review'])).toBeUndefined()

    await user.type(screen.getByLabelText('Email'), 'next@example.com')
    await user.type(screen.getByLabelText('Password'), 'correct horse')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    await waitFor(() => expect(path()).toBe('/review'))
  })
})

describe('roles', () => {
  it.each<[Role, string, string]>([
    ['candidate', '/', '/projects'],
    ['candidate', '/review', '/projects'],
    ['reviewer', '/', '/review'],
    ['reviewer', '/projects', '/review'],
    ['reviewer', '/interviews/interview-1', '/review'],
    ['admin', '/review', '/review'],
    ['admin', '/projects', '/projects'],
  ])('a %s who opens %s lands on %s', async (role, opened, landed) => {
    const calls = mockApi({ ...LISTS, 'GET /auth/me': aUser({ role }) })
    renderApp(opened)
    await screen.findByRole('heading', { level: 1 })
    expect(path()).toBe(landed)
    if (opened === '/review' && landed !== '/review') {
      expect(callsTo(calls, 'GET /reviewer/interviews')).toHaveLength(0)
    }
  })
})

describe('demo mode', () => {
  it('is announced when the server is in demo mode', async () => {
    mockApi({ 'GET /config': { demo_mode: true, voice_enabled: false } })
    renderApp('/login', { signedIn: false })
    expect(await screen.findByText('Demo mode: canned AI answers.')).toBeInTheDocument()
  })

  it('is not mentioned otherwise', async () => {
    const calls = mockApi({})
    renderApp('/login', { signedIn: false })
    await waitFor(() => expect(callsTo(calls, 'GET /config')).toHaveLength(1))
    expect(screen.queryByText(/Demo mode/)).not.toBeInTheDocument()
  })
})
