import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/errors'
import type { InterviewDetail } from '../api/types'
import { FakeSocket } from '../test/fakeSocket'
import { anInterviewDetail, aQuestion } from '../test/fixtures'
import { InterviewConnection } from './connection'

const ANSWER = { turn_id: 'turn-1', text: 'To survive', spoken: false, stt_confidence: null }

let connection: InterviewConnection | undefined

function connect(load: () => Promise<InterviewDetail> = () => Promise.resolve(anInterviewDetail())) {
  const dispatch = vi.fn()
  const loads = vi.fn(load)
  connection = new InterviewConnection({
    url: 'ws://test/ws',
    load: loads,
    getToken: () => Promise.resolve('access-1'),
    dispatch,
  })
  connection.start()
  return { connection, dispatch, loads }
}

const settle = () => vi.advanceTimersByTimeAsync(0)

beforeEach(() => {
  vi.useFakeTimers()
  vi.spyOn(Math, 'random').mockReturnValue(0)
  FakeSocket.install()
})

afterEach(() => connection?.stop())

describe('interview connection', () => {
  it('authenticates with its first message', async () => {
    connect()
    await settle()
    FakeSocket.latest.accept()
    expect(FakeSocket.latest.sent).toEqual([{ type: 'auth', token: 'access-1' }])
  })

  it('waits longer after each failure, and loads the interview before every attempt', async () => {
    const { loads } = connect()
    await settle()
    for (const delay of [1000, 2000, 4000, 8000, 15_000, 15_000]) {
      const opened = FakeSocket.all.length
      FakeSocket.latest.drop()
      await vi.advanceTimersByTimeAsync(delay - 1)
      expect(FakeSocket.all).toHaveLength(opened)
      await vi.advanceTimersByTimeAsync(1)
      expect(FakeSocket.all).toHaveLength(opened + 1)
    }
    expect(loads).toHaveBeenCalledTimes(FakeSocket.all.length)
  })

  it('starts from a short wait again after a connection that worked', async () => {
    connect()
    await settle()
    FakeSocket.latest.drop()
    await vi.advanceTimersByTimeAsync(1000)
    FakeSocket.latest.accept()
    await vi.advanceTimersByTimeAsync(20_000)
    FakeSocket.latest.drop()
    await vi.advanceTimersByTimeAsync(1000)
    expect(FakeSocket.all).toHaveLength(3)
  })

  it('sends an answer again only if the server repeats that question', async () => {
    const { connection } = connect()
    await settle()
    FakeSocket.latest.accept()
    FakeSocket.latest.receive(aQuestion())
    expect(connection.answer(ANSWER)).toBe(true)

    FakeSocket.latest.drop()
    await vi.advanceTimersByTimeAsync(1000)
    FakeSocket.latest.accept()
    expect(FakeSocket.latest.answers).toEqual([])
    FakeSocket.latest.receive(aQuestion())
    expect(FakeSocket.latest.answers).toEqual([{ type: 'answer', ...ANSWER }])

    FakeSocket.latest.receive(aQuestion({ turn_id: 'turn-3' }))
    FakeSocket.latest.receive(aQuestion({ turn_id: 'turn-3' }))
    expect(FakeSocket.latest.answers).toHaveLength(1)
  })

  it('refuses an answer while disconnected instead of losing it', async () => {
    const { connection } = connect()
    await settle()
    expect(connection.answer(ANSWER)).toBe(false)
  })

  it('does not reconnect after the interview has ended', async () => {
    connect()
    await settle()
    const socket = FakeSocket.latest
    socket.accept()
    socket.receive({ type: 'ended', report_url: '/whatever' })
    socket.drop()
    await vi.advanceTimersByTimeAsync(60_000)
    expect(FakeSocket.all).toHaveLength(1)
  })

  it('opens no socket for an interview that is already being scored', async () => {
    connect(() => Promise.resolve(anInterviewDetail({ status: 'scoring' })))
    await settle()
    expect(FakeSocket.all).toHaveLength(0)
  })

  it('gives up on an interview that is not there, and retries when the server is down', async () => {
    const missing = connect(() => Promise.reject(new ApiError(404, 'Not found')))
    await vi.advanceTimersByTimeAsync(60_000)
    expect(missing.loads).toHaveBeenCalledTimes(1)
    expect(missing.dispatch).toHaveBeenCalledWith({
      type: 'connection-refused',
      message: 'Not found',
    })
    missing.connection.stop()

    const down = connect(() => Promise.reject(new ApiError(503, 'Down')))
    await vi.advanceTimersByTimeAsync(3000)
    expect(down.loads).toHaveBeenCalledTimes(3)
  })

  it('reconnects at once when the browser comes back online', async () => {
    connect()
    await settle()
    FakeSocket.latest.drop()
    window.dispatchEvent(new Event('online'))
    await settle()
    expect(FakeSocket.all).toHaveLength(2)
  })

  it('ignores messages it does not understand', async () => {
    const { dispatch } = connect()
    await settle()
    FakeSocket.latest.accept()
    dispatch.mockClear()
    FakeSocket.latest.onmessage?.({ data: 'not json' })
    FakeSocket.latest.onmessage?.({ data: '{"type":"new-in-v2"}' })
    expect(dispatch).not.toHaveBeenCalled()
  })
})
