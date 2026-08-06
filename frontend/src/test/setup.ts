import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach, vi } from 'vitest'
import { endSession } from '../api/session'

beforeEach(() => {
  vi.stubGlobal('scrollTo', vi.fn()) // jsdom does not implement it
})

afterEach(() => {
  cleanup()
  endSession()
  localStorage.clear()
  sessionStorage.clear()
  vi.useRealTimers()
})
