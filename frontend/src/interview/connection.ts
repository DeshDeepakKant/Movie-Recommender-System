import { ApiError } from '../api/errors'
import { isOver } from '../api/queries'
import type { InterviewDetail } from '../api/types'
import { parseServerMessage, type AnswerMessage, type ClientMessage } from '../api/ws'
import type { InterviewEvent } from './state'

const FIRST_DELAY_MS = 1000
const MAX_DELAY_MS = 15_000
/** A connection that lasted this long was healthy, so the next retry starts from the beginning. */
const HEALTHY_MS = 10_000

interface Dependencies {
  url: string
  /** Loads the interview over REST. */
  load: () => Promise<InterviewDetail>
  getToken: () => Promise<string>
  dispatch: (event: InterviewEvent) => void
}

/**
 * Keeps a WebSocket open for one interview.
 *
 * Each attempt first loads the interview over REST. That refreshes an expired access token,
 * brings back turns saved while we were away, and tells us if there is nothing left to join.
 */
export class InterviewConnection {
  private readonly deps: Dependencies
  private socket: WebSocket | null = null
  private retryTimer: ReturnType<typeof setTimeout> | null = null
  private failures = 0
  private stopped = false
  /** The last answer, until the server moves on from its question. */
  private unconfirmed: AnswerMessage | null = null

  constructor(deps: Dependencies) {
    this.deps = deps
  }

  start(): void {
    window.addEventListener('online', this.retryNow)
    void this.connect()
  }

  stop(): void {
    this.stopped = true
    window.removeEventListener('online', this.retryNow)
    if (this.retryTimer) clearTimeout(this.retryTimer)
    this.retryTimer = null
    const socket = this.socket
    this.socket = null
    socket?.close()
  }

  /** Skips the wait before the next attempt. Does nothing while connected. */
  readonly retryNow = (): void => {
    if (!this.retryTimer) return
    clearTimeout(this.retryTimer)
    this.retryTimer = null
    void this.connect()
  }

  /** Returns false if there is no open connection; the answer is then not sent. */
  answer(message: Omit<AnswerMessage, 'type'>): boolean {
    const answer: AnswerMessage = { type: 'answer', ...message }
    if (!this.send(answer)) return false
    this.unconfirmed = answer
    return true
  }

  /** Sends the last answer again. Returns false if this page did not send it or is offline. */
  resend(): boolean {
    return this.unconfirmed !== null && this.send(this.unconfirmed)
  }

  private send(message: ClientMessage): boolean {
    if (this.socket?.readyState !== WebSocket.OPEN) return false
    this.socket.send(JSON.stringify(message))
    return true
  }

  private async connect(): Promise<void> {
    this.deps.dispatch({ type: 'connecting' })
    try {
      const interview = await this.deps.load()
      if (this.stopped) return
      this.deps.dispatch({ type: 'loaded', interview, at: Date.now() })
      if (isOver(interview.status)) return
      const token = await this.deps.getToken()
      if (this.stopped) return
      this.open(token)
    } catch (error) {
      if (this.stopped) return
      if (error instanceof ApiError && [401, 403, 404].includes(error.status)) {
        this.deps.dispatch({ type: 'connection-refused', message: error.message })
      } else {
        this.retryLater()
      }
    }
  }

  private open(token: string): void {
    const socket = new WebSocket(this.deps.url)
    const openedAt = Date.now()
    this.socket = socket
    socket.onopen = () => {
      if (this.socket !== socket) return
      this.send({ type: 'auth', token })
      this.deps.dispatch({ type: 'connected' })
    }
    socket.onmessage = (event: MessageEvent<unknown>) => {
      if (this.socket === socket) this.receive(event.data)
    }
    socket.onclose = () => {
      if (this.socket !== socket) return // closed by stop()
      this.socket = null
      if (Date.now() - openedAt > HEALTHY_MS) this.failures = 0
      this.retryLater()
    }
  }

  private receive(data: unknown): void {
    const message = parseServerMessage(data)
    if (!message) return
    this.deps.dispatch({ type: 'received', message, at: Date.now() })
    if (message.type === 'question' && this.unconfirmed) {
      // Asked again after we answered: the connection dropped before the answer was handled.
      // The server ignores duplicates, so sending it again is safe.
      if (message.turn_id === this.unconfirmed.turn_id) this.send(this.unconfirmed)
      else this.unconfirmed = null
    }
    if (message.type === 'error') this.unconfirmed = null
    if (message.type === 'ended') this.stop()
  }

  private retryLater(): void {
    const delay = Math.min(MAX_DELAY_MS, FIRST_DELAY_MS * 2 ** this.failures)
    this.failures += 1
    this.deps.dispatch({ type: 'connection-lost' })
    // Up to 20% extra, so that clients dropped together do not all come back together
    this.retryTimer = setTimeout(this.retryNow, delay * (1 + Math.random() * 0.2))
  }
}
