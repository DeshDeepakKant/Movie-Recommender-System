/**
 * Speaking an answer: record it, have it transcribed, and put the words in the answer box to be
 * read and corrected before sending. Only the words are assessed, never fluency or accent, and
 * typing always works alongside.
 */
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { ApiError } from '../api/errors'
import { Button } from '../components/Button'
import { ErrorText } from '../components/Feedback'
import { formatClock } from '../lib/format'
import { MAX_RECORDING_MS, RecorderError, useRecorder } from './useRecorder'
import { transcribe } from './voiceApi'

/** The server takes recordings up to 10 MB. */
const MAX_AUDIO_BYTES = 10 * 1024 * 1024

export function useVoiceAnswer(onHeard: (text: string, confidence: number | null) => void) {
  const recorder = useRecorder()
  const [transcribing, setTranscribing] = useState(false)
  const [heardNothing, setHeardNothing] = useState(false)
  const [problem, setProblem] = useState<unknown>(null)
  // Kept after a failure that may pass, so a long answer need not be spoken again
  const [unsent, setUnsent] = useState<Blob | null>(null)

  const clear = useCallback(() => {
    setHeardNothing(false)
    setProblem(null)
    setUnsent(null)
  }, [])

  const send = async (audio: Blob) => {
    clear()
    setTranscribing(true)
    try {
      const { text, confidence } = await transcribe(audio, audio.type)
      if (text.trim()) onHeard(text, confidence)
      else setHeardNothing(true)
    } catch (error) {
      setProblem(error)
      if (mayPass(error)) setUnsent(audio)
    } finally {
      setTranscribing(false)
    }
  }

  const record = async () => {
    clear()
    let audio: Blob
    try {
      audio = await recorder.record()
    } catch (error) {
      setProblem(error instanceof RecorderError ? error.message : error)
      return
    }
    if (audio.size === 0) setHeardNothing(true)
    else if (audio.size > MAX_AUDIO_BYTES) {
      setProblem('That recording is too large to send. Record a shorter answer, or type it.')
    } else await send(audio)
  }

  return {
    step: transcribing ? 'transcribing' : recorder.phase,
    seconds: recorder.seconds,
    heardNothing,
    problem,
    record,
    stop: recorder.stop,
    retry: unsent ? () => send(unsent) : null,
    /** Forgets messages about the last recording, once its answer is sent. */
    clear,
  }
}

type Voice = ReturnType<typeof useVoiceAnswer>

const mayPass = (error: unknown) =>
  error instanceof ApiError && (error.status === 0 || error.status === 429 || error.status >= 500)

export function RecordButton({ voice, disabled }: { voice: Voice; disabled: boolean }) {
  const { step, record, stop } = voice
  const recording = step === 'recording'

  useEffect(() => {
    if (!recording) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') stop()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [recording, stop])

  // The same button in both states, so the focus stays on it from start to stop
  return recording ? (
    <Button aria-keyshortcuts="Escape" onClick={stop}>
      Stop recording
    </Button>
  ) : (
    <Button busy={disabled || step !== 'idle'} onClick={() => void record()}>
      Record answer
    </Button>
  )
}

/** What the recording is doing, and the reminder to check a transcript. */
export function VoiceStatus({ voice, spoken }: { voice: Voice; spoken: boolean }) {
  const { step, seconds, heardNothing, problem, retry } = voice
  const recording = step === 'recording'
  return (
    <div className="mt-3">
      <div className="flex min-h-6 flex-wrap items-center gap-x-2 text-sm">
        {recording && (
          <span aria-hidden="true" className="working inline-block size-2.5 rounded-full bg-danger" />
        )}
        {/* Always mounted, so that each change inside it is announced */}
        <p role="status">{message(step, heardNothing, spoken)}</p>
        {recording && (
          <>
            {/* Outside the status, so the time is shown but not read out every second */}
            <p role="timer" aria-label="Recording time" className="font-medium tabular-nums">
              {formatClock(seconds)}
            </p>
            <p className="text-muted">
              Escape also stops it. It stops by itself at {formatClock(MAX_RECORDING_MS / 1000)}.
            </p>
          </>
        )}
      </div>
      <ErrorText error={problem} />
      {retry && (
        <Button className="mt-3" onClick={() => void retry()}>
          Try transcribing again
        </Button>
      )}
    </div>
  )
}

function message(step: Voice['step'], heardNothing: boolean, spoken: boolean): ReactNode {
  if (step === 'starting') return 'Waiting for the microphone. Allow it if your browser asks.'
  if (step === 'recording') return 'Recording…'
  if (step === 'transcribing') return <span className="working">Transcribing…</span>
  if (heardNothing) return 'No speech was heard. Try again, or type your answer.'
  if (spoken) return 'Check the transcript and correct anything it misheard before sending.'
  return null
}
