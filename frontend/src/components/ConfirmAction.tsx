import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Button } from './Button'
import { ErrorText } from './Feedback'

interface ConfirmActionProps {
  trigger: string
  question: string
  detail?: ReactNode
  confirm: string
  cancel: string
  danger?: boolean
  /** Closes the panel when it resolves; shows the error when it rejects. */
  onConfirm: () => Promise<unknown>
}

/** A button that asks for confirmation in the page, where it was pressed. */
export function ConfirmAction({
  trigger,
  question,
  detail,
  confirm,
  cancel,
  danger,
  onConfirm,
}: ConfirmActionProps) {
  const id = useId()
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const cancelRef = useRef<HTMLButtonElement>(null)
  const wasOpen = useRef(false)

  useEffect(() => {
    if (open) cancelRef.current?.focus()
    else if (wasOpen.current) triggerRef.current?.focus()
    wasOpen.current = open
  }, [open])

  const close = () => {
    setOpen(false)
    setError(null)
  }

  const run = async () => {
    setBusy(true)
    setError(null)
    try {
      await onConfirm()
      close()
    } catch (caught) {
      setError(caught)
    } finally {
      setBusy(false)
    }
  }

  if (!open) {
    return (
      <Button ref={triggerRef} onClick={() => setOpen(true)}>
        {trigger}
      </Button>
    )
  }
  return (
    <div
      role="alertdialog"
      aria-labelledby={`${id}-question`}
      aria-describedby={detail ? `${id}-detail` : undefined}
      className={`max-w-prose border-l-4 bg-raised px-4 py-3 ${danger ? 'border-danger' : 'border-edge'}`}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && !busy) close()
      }}
    >
      <p id={`${id}-question`} className="font-medium">
        {question}
      </p>
      {detail && (
        <div id={`${id}-detail`} className="mt-1 text-sm">
          {detail}
        </div>
      )}
      <ErrorText error={error} />
      <div className="mt-3 flex flex-wrap gap-3">
        <Button variant={danger ? 'danger' : 'primary'} busy={busy} onClick={() => void run()}>
          {confirm}
        </Button>
        <Button ref={cancelRef} busy={busy} onClick={close}>
          {cancel}
        </Button>
      </div>
    </div>
  )
}
