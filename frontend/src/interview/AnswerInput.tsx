import { useEffect, useId, useRef, type FormEvent, type KeyboardEvent } from 'react'
import { MAX_ANSWER_LENGTH } from '../api/ws'
import { Button } from '../components/Button'
import type { SpokenAnswer } from './useInterview'

/** What any way of answering must support. A voice input can take the place of the text box. */
export interface AnswerInputProps {
  onSubmit: (answer: SpokenAnswer) => void
  /** The text so far, owned by the page so that it survives a lost connection. */
  draft: string
  onDraftChange: (text: string) => void
  /** Why an answer cannot be sent right now, or null if it can. */
  blocked: string | null
}

export function AnswerInput({ onSubmit, draft, onDraftChange, blocked }: AnswerInputProps) {
  const id = useId()
  const box = useRef<HTMLTextAreaElement>(null)
  const text = draft.trim()
  const remaining = MAX_ANSWER_LENGTH - draft.length

  // The Begin button, which had the focus, is gone by now
  useEffect(() => box.current?.focus(), [])

  const send = () => {
    if (text && !blocked) onSubmit({ text, spoken: false, stt_confidence: null })
  }
  const onFormSubmit = (event: FormEvent) => {
    event.preventDefault()
    send()
  }
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
      event.preventDefault()
      send()
    }
  }

  return (
    <form onSubmit={onFormSubmit}>
      <label htmlFor={id} className="font-medium">
        Your answer
      </label>
      <textarea
        ref={box}
        id={id}
        rows={7}
        maxLength={MAX_ANSWER_LENGTH}
        value={draft}
        aria-describedby={`${id}-hint`}
        onChange={(event) => onDraftChange(event.target.value)}
        onKeyDown={onKeyDown}
        className="mt-2 block field-sizing-content max-h-[60vh] min-h-44 w-full resize-y rounded-sm border border-edge border-l-4 border-l-pen bg-paper px-4 py-3 text-lg leading-relaxed"
      />
      <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2">
        <Button type="submit" variant="primary" busy={!text || blocked !== null}>
          Send answer
        </Button>
        <p id={`${id}-hint`} className="text-sm text-muted">
          {blocked ?? 'Ctrl or ⌘ + Enter also sends.'}
          {remaining <= 500 && ` ${remaining} characters left.`}
        </p>
      </div>
    </form>
  )
}
