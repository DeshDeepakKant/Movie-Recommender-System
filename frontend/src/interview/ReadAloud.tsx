import { useEffect, useRef, useState } from 'react'
import { Button } from '../components/Button'
import { ErrorText } from '../components/Feedback'
import { synthesize } from './voiceApi'

interface Playback {
  request: AbortController | null
  /** The speech for this text, fetched once and kept for replays until the text goes away. */
  url: string | null
  audio: HTMLAudioElement | null
}

/** Reads the question out when asked to. Nothing plays by itself. Give it a key per question. */
export function ReadAloud({ text }: { text: string }) {
  const [state, setState] = useState<'idle' | 'loading' | 'playing'>('idle')
  const [error, setError] = useState<unknown>(null)
  const playback = useRef<Playback>({ request: null, url: null, audio: null })

  useEffect(() => {
    const current = playback.current
    return () => {
      current.request?.abort()
      current.audio?.pause()
      if (current.url) URL.revokeObjectURL(current.url)
    }
  }, [])

  const stop = () => {
    const current = playback.current
    current.request?.abort()
    current.audio?.pause()
    current.audio = null
    setState('idle')
  }

  const play = async () => {
    const current = playback.current
    setError(null)
    if (!current.url) {
      setState('loading')
      const request = new AbortController()
      current.request = request
      try {
        current.url = URL.createObjectURL(await synthesize(text, request.signal))
      } catch (caught) {
        if (!request.signal.aborted) {
          setError(caught)
          setState('idle')
        }
        return
      } finally {
        current.request = null
      }
    }
    const audio = new Audio(current.url)
    audio.onended = () => setState('idle')
    current.audio = audio
    setState('playing')
    try {
      await audio.play()
    } catch (caught) {
      // Stop reading was pressed before the sound began
      if (caught instanceof DOMException && caught.name === 'AbortError') return
      setError('Your browser did not play the sound. Press the button again to hear it.')
      setState('idle')
    }
  }

  return (
    <div>
      <Button onClick={state === 'idle' ? () => void play() : stop}>
        {state === 'idle' ? 'Read the question aloud' : 'Stop reading'}
      </Button>
      <ErrorText error={error} />
    </div>
  )
}
