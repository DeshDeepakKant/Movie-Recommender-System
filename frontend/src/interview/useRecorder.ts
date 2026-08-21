import { useCallback, useEffect, useRef, useState } from 'react'

/** The server takes recordings up to 5 minutes long. */
export const MAX_RECORDING_MS = 5 * 60 * 1000

// Formats the server accepts, best first. Browsers differ: Safari records only MP4.
const TYPES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4']

// Plenty for speech, and keeps 5 minutes far below the server's 10 MB
const BITS_PER_SECOND = 64_000

/** Why recording did not start, in words for the candidate. */
export class RecorderError extends Error {}

export type RecorderPhase = 'idle' | 'starting' | 'recording'

interface Recording {
  recorder: MediaRecorder
  stream: MediaStream
  limit: ReturnType<typeof setTimeout>
}

/** Records from the microphone, holding it only while recording. */
export function useRecorder() {
  const [phase, setPhase] = useState<RecorderPhase>('idle')
  const [startedAt, setStartedAt] = useState<number | null>(null)
  const seconds = useSecondsSince(phase === 'recording' ? startedAt : null)
  // One object for the life of the component, so the cleanup below sees what is current
  const live = useRef<{ mounted: boolean; recording: Recording | null }>({
    mounted: false,
    recording: null,
  })

  useEffect(() => {
    const current = live.current
    current.mounted = true
    return () => {
      current.mounted = false
      // Leaving mid-recording: let go of the microphone and drop the audio
      const { recording } = current
      if (!recording) return
      current.recording = null
      clearTimeout(recording.limit)
      recording.recorder.onstop = null
      if (recording.recorder.state !== 'inactive') recording.recorder.stop()
      stopTracks(recording.stream)
    }
  }, [])

  /** Records until `stop` or the time limit, then resolves with the audio. */
  const record = useCallback(async (): Promise<Blob> => {
    const mimeType = supportedType()
    setPhase('starting')
    let stream: MediaStream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    } catch (error) {
      setPhase('idle')
      throw new RecorderError(microphoneProblem(error))
    }
    if (!live.current.mounted) {
      stopTracks(stream)
      throw new RecorderError('The page closed before recording started.')
    }

    return new Promise<Blob>((resolve, reject) => {
      const chunks: Blob[] = []
      let recorder: MediaRecorder
      try {
        recorder = new MediaRecorder(stream, { mimeType, audioBitsPerSecond: BITS_PER_SECOND })
        recorder.start()
      } catch {
        stopTracks(stream)
        setPhase('idle')
        reject(new RecorderError('Recording could not start. Type your answer instead.'))
        return
      }
      const limit = setTimeout(() => recorder.stop(), MAX_RECORDING_MS)
      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) chunks.push(event.data)
      }
      recorder.onstop = () => {
        clearTimeout(limit)
        stopTracks(stream)
        live.current.recording = null
        setPhase('idle')
        resolve(new Blob(chunks, { type: mimeType }))
      }
      live.current.recording = { recorder, stream, limit }
      setStartedAt(Date.now())
      setPhase('recording')
    })
  }, [])

  const stop = useCallback(() => {
    const recorder = live.current.recording?.recorder
    if (recorder && recorder.state !== 'inactive') recorder.stop()
  }, [])

  return { phase, seconds, record, stop }
}

function supportedType(): string {
  const canRecord = typeof MediaRecorder !== 'undefined' && 'mediaDevices' in navigator
  const type = canRecord ? TYPES.find((each) => MediaRecorder.isTypeSupported(each)) : undefined
  if (!type) {
    throw new RecorderError('This browser cannot record audio on this page. Type your answer instead.')
  }
  return type
}

function microphoneProblem(error: unknown): string {
  const name = error instanceof DOMException ? error.name : ''
  if (name === 'NotAllowedError' || name === 'SecurityError') {
    return 'Microphone access was refused. To record, allow the microphone for this site in your browser’s settings. You can type your answer instead.'
  }
  if (name === 'NotFoundError' || name === 'OverconstrainedError') {
    return 'No microphone was found. Type your answer instead.'
  }
  if (name === 'NotReadableError') {
    return 'The microphone is in use by another app, or could not be started. Type your answer instead.'
  }
  return 'The microphone could not be started. Type your answer instead.'
}

// Stopping every track is what turns off the browser's recording indicator
function stopTracks(stream: MediaStream): void {
  for (const track of stream.getTracks()) track.stop()
}

function useSecondsSince(start: number | null): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (start === null) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [start])
  // `now` is older than a start that has just happened
  return start === null ? 0 : Math.max(0, Math.floor((now - start) / 1000))
}
