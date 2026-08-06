import { describe, expect, it } from 'vitest'
import { messageFor, toApiError } from './errors'

const messageOf = async (status: number, body: BodyInit) =>
  messageFor(await toApiError(new Response(body, { status })))

describe('error messages', () => {
  it('shows a text detail as it is', async () => {
    const body = JSON.stringify({ detail: 'Email is already registered' })
    expect(await messageOf(409, body)).toBe('Email is already registered')
  })

  it('names the field of each validation error', async () => {
    const detail = [
      { loc: ['body', 'password'], msg: 'String should have at least 10 characters' },
      { loc: ['body', 'git_emails', 0], msg: 'Value error, not an email' },
    ]
    expect(await messageOf(422, JSON.stringify({ detail }))).toBe(
      'Password: String should have at least 10 characters. Git emails: not an email',
    )
  })

  it('explains replies that carry no detail', async () => {
    expect(await messageOf(502, '<html>Bad gateway</html>')).toMatch(/server had a problem \(502\)/)
    expect(await messageOf(404, '{}')).toMatch(/does not exist/)
  })

  it('does not leak unexpected errors', () => {
    expect(messageFor(new TypeError('x is undefined'))).toBe('Something went wrong. Try again.')
  })
})
