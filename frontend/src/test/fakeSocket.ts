import { act } from '@testing-library/react'
import { vi } from 'vitest'
import type { ClientMessage, ServerMessage } from '../api/ws'

/** Stands in for the browser's WebSocket. The test plays the server. */
export class FakeSocket {
  static readonly CONNECTING = 0
  static readonly OPEN = 1
  static readonly CLOSING = 2
  static readonly CLOSED = 3
  static all: FakeSocket[] = []

  readyState = FakeSocket.CONNECTING
  sent: ClientMessage[] = []
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onclose: (() => void) | null = null
  readonly url: string

  constructor(url: string) {
    this.url = url
    FakeSocket.all.push(this)
  }

  static install(): void {
    FakeSocket.all = []
    vi.stubGlobal('WebSocket', FakeSocket)
  }

  static get latest(): FakeSocket {
    const socket = FakeSocket.all.at(-1)
    if (!socket) throw new Error('No WebSocket was opened')
    return socket
  }

  send(data: string): void {
    this.sent.push(JSON.parse(data) as ClientMessage)
  }

  close(): void {
    this.readyState = FakeSocket.CLOSED
  }

  accept(): void {
    act(() => {
      this.readyState = FakeSocket.OPEN
      this.onopen?.()
    })
  }

  receive(...messages: ServerMessage[]): void {
    act(() => {
      for (const message of messages) this.onmessage?.({ data: JSON.stringify(message) })
    })
  }

  drop(): void {
    act(() => {
      this.readyState = FakeSocket.CLOSED
      this.onclose?.()
    })
  }

  get answers() {
    return this.sent.filter((message) => message.type === 'answer')
  }
}
