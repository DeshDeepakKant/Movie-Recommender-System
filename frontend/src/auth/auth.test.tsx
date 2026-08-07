import { screen, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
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
