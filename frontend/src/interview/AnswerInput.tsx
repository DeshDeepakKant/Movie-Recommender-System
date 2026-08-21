import { useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { MAX_ANSWER_LENGTH } from '../api/ws'
import { Button } from '../components/Button'
import type { SpokenAnswer } from './useInterview'
import { RecordButton, useVoiceAnswer, VoiceStatus } from './VoiceAnswer'

/** What any way of answering must support. Speaking only ever adds text to the box. */
export interface AnswerInputProps {
  onSubmit: (answer: SpokenAnswer) => void
  /** The text so far, owned by the page so that it survives a lost connection. */
  draft: string
  onDraftChange: (text: string) => void
  /** Adds to the end of the text as it is when called, which may be after more typing. */
  onDraftAppend: (text: string) => void
  /** Why an answer cannot be sent right now, or null if it can. */
  blocked: string | null
  /** The question being answered. A transcript counts as spoken for its own question only. */
  turnId: string | null
  /** Offer to speak the answer as well as type it. */
  voice?: boolean
}

/** The answer in the box came from speech, and how sure the speech service was of the words. */
interface Spoken {
  turnId: string | null
  confidence: number | null
}

export function AnswerInput({
  onSubmit,
  draft,
  onDraftChange,
  onDraftAppend,
  blocked,
  turnId,
  voice = false,
}: AnswerInputProps) {
  const id = useId()
  const box = useRef<HTMLTextAreaElement>(null)
  const [spoken, setSpoken] = useState<Spoken | null>(null)
  const spokenNow = spoken !== null && spoken.turnId === turnId ? spoken : null
  const recorder = useVoiceAnswer((heard, confidence) => {
    onDraftAppend(heard)
    setSpoken((previous) => ({
      turnId,
      confidence:
        previous?.turnId === turnId ? lowest(previous.confidence, confidence) : confidence,
    }))
    box.current?.focus()
  })
  const text = draft.trim()
  const remaining = MAX_ANSWER_LENGTH - draft.length
  const busy = recorder.step !== 'idle'
  const canSend = text !== '' && blocked === null && !busy && remaining >= 0

  // The Begin button, which had the focus, is gone by now
  useEffect(() => box.current?.focus(), [])

  const send = () => {
    if (!canSend) return
    onSubmit({
      text,
      spoken: spokenNow !== null,
      stt_confidence: spokenNow?.confidence ?? null,
    })
    setSpoken(null)
    recorder.clear()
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
        onChange={(event) => {
          onDraftChange(event.target.value)
          // An emptied box holds nothing that was spoken
          if (!event.target.value.trim()) setSpoken(null)
        }}
        onKeyDown={onKeyDown}
        className="mt-2 block field-sizing-content max-h-[60vh] min-h-44 w-full resize-y rounded-sm border border-edge border-l-4 border-l-pen bg-paper px-4 py-3 text-lg leading-relaxed"
      />
      <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2">
        <Button type="submit" variant="primary" busy={!canSend}>
          Send answer
        </Button>
        {voice && <RecordButton voice={recorder} disabled={blocked !== null} />}
        <p id={`${id}-hint`} className="text-sm text-muted">
          {blocked ??
            (busy ? 'You can send once the transcript is in the box.' : 'Ctrl or ⌘ + Enter also sends.')}
          {remaining < 0
            ? ` ${-remaining} characters over the limit. Shorten it to send.`
            : remaining <= 500 && ` ${remaining} characters left.`}
        </p>
      </div>
      {voice && <VoiceStatus voice={recorder} spoken={spokenNow !== null} />}
    </form>
  )
}

/** The lower of two confidences, where null means the service did not say. */
function lowest(a: number | null, b: number | null): number | null {
  if (a === null) return b
  if (b === null) return a
  return Math.min(a, b)
}
