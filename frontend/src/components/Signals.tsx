import type { Signal } from '../api/types'

export function SignalList({ signals }: { signals: Signal[] }) {
  return (
    <ul className="space-y-4">
      {signals.map((signal, index) => (
        <li key={`${signal.kind}-${index}`}>
          <p className="font-medium">{signal.title}</p>
          <p className="max-w-prose text-muted">{signal.explanation}</p>
        </li>
      ))}
    </ul>
  )
}
