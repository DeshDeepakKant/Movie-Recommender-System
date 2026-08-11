import { useEffect, useState } from 'react'
import { formatClock } from '../lib/format'
import type { InterviewState } from './state'

/** Seconds left right now, counted down from what the server last said. */
export function useSecondsLeft(clock: InterviewState['clock']): number | null {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!clock) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [clock])
  if (!clock) return null
  // `now` can be a moment older than a clock that has just arrived
  const elapsed = Math.max(0, now - clock.at) / 1000
  return Math.max(0, Math.ceil(clock.secondsLeft - elapsed))
}

export function Countdown({ seconds }: { seconds: number }) {
  const low = seconds <= 60
  return (
    <>
      <p
        role="timer"
        aria-label="Time left"
        className={`text-3xl leading-none font-medium tabular-nums ${low ? 'text-caution' : ''}`}
      >
        {formatClock(seconds)}
      </p>
      <p role="status" className="sr-only">
        {announcement(seconds)}
      </p>
    </>
  )
}

/** Spoken only when the text changes, so not on every tick. */
function announcement(seconds: number): string {
  if (seconds === 0) return 'Time is up.'
  if (seconds <= 60) return 'One minute left.'
  if (seconds <= 300) return 'Five minutes left.'
  return ''
}
