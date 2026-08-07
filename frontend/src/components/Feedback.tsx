import type { ReactNode } from 'react'
import { messageFor } from '../api/errors'
import { Button } from './Button'

export function Loading({ children }: { children: ReactNode }) {
  return (
    <p role="status" className="py-6 text-muted">
      <span className="working">{children}…</span>
    </p>
  )
}

export function ErrorText({ error }: { error: unknown }) {
  if (!error) return null
  return (
    <p role="alert" className="mt-3 border-l-4 border-danger bg-danger-wash px-3 py-2 text-danger">
      {typeof error === 'string' ? error : messageFor(error)}
    </p>
  )
}

export function LoadError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return (
    <div className="py-2">
      <ErrorText error={error} />
      <Button className="mt-3" onClick={onRetry}>
        Try again
      </Button>
    </div>
  )
}

const TONES = {
  plain: 'border-edge bg-raised text-ink',
  caution: 'border-caution bg-caution-wash text-caution',
}

export function Notice({
  tone = 'plain',
  className = '',
  children,
}: {
  tone?: keyof typeof TONES
  className?: string
  children: ReactNode
}) {
  return <div className={`border-l-4 px-4 py-3 ${TONES[tone]} ${className}`}>{children}</div>
}
