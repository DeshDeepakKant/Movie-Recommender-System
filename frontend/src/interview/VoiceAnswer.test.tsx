import { act, cleanup, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { configQuery } from '../api/queries'
import { FakeMediaRecorder, stubMicrophone, stubPlayback } from '../test/fakeRecorder'
import { FakeSocket } from '../test/fakeSocket'
import { anInterviewDetail, aProject, aQuestion, aUser } from '../test/fixtures'
import { callsTo, failure, mockApi } from '../test/mockApi'
import { renderApp } from '../test/renderApp'

const TRANSCRIBE = 'POST /voice/transcribe'
const SYNTHESIZE = 'POST /voice/synthesize'
const HEARD = { text: 'it backs off exponentially', confidence: 0.82 }

/** Opens the interview page with voice on and the socket connected. */
async function join(routes: Record<string, unknown> = {}) {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  FakeSocket.install()
  FakeMediaRecorder.install()
  const calls = mockApi({
    'GET /config': { demo_mode: false, voice_enabled: true },
    'GET /auth/me': aUser(),
    'GET /projects': [aProject()],
    'GET /interviews/interview-1': anInterviewDetail(),
    [TRANSCRIBE]: HEARD,
    ...routes,
  })
  const { user, queryClient } = renderApp('/interviews/interview-1')
  await waitFor(() => expect(FakeSocket.all).toHaveLength(1))
  FakeSocket.latest.accept()
  return { user, calls, queryClient }
}

const answerBox = () => screen.getByRole('textbox', { name: 'Your answer' })
const sendButton = () => screen.getByRole('button', { name: 'Send answer' })
const recordButton = () => screen.findByRole('button', { name: 'Record answer' })
const uploaded = (calls: ReturnType<typeof mockApi>, index = 0) =>
  (callsTo(calls, TRANSCRIBE)[index]?.body as FormData).get('audio') as File

type User = Awaited<ReturnType<typeof join>>['user']

async function speak(user: User) {
  await user.click(await recordButton())
  await user.click(await screen.findByRole('button', { name: 'Stop recording' }))
}

beforeEach(() => vi.spyOn(Math, 'random').mockReturnValue(0))

describe('speaking an answer', () => {
  it('offers nothing new when voice is switched off', async () => {
    const { queryClient } = await join({ 'GET /config': { demo_mode: false, voice_enabled: false } })
    FakeSocket.latest.receive(aQuestion())
    await waitFor(() => expect(queryClient.getQueryData(configQuery.queryKey)).toBeDefined())

    expect(screen.queryByRole('button', { name: 'Record answer' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Read the question/ })).not.toBeInTheDocument()
  })

  it('adds the transcript after typed text, to be checked, and sends it as spoken', async () => {
    const { user, calls } = await join()
    FakeSocket.latest.receive(aQuestion())
    const mic = stubMicrophone()
    await user.type(answerBox(), 'It retries,')

    await user.click(await recordButton())
    const stop = await screen.findByRole('button', { name: 'Stop recording' })
    expect(stop).toHaveFocus()
    expect(screen.getByText('Recording…')).toBeInTheDocument()
    act(() => {
      vi.advanceTimersByTime(3000)
    })
    expect(screen.getByRole('timer', { name: 'Recording time' })).toHaveTextContent('0:03')
    expect(sendButton()).toHaveAttribute('aria-disabled', 'true')
    expect(mic.track.stop).not.toHaveBeenCalled()

    await user.click(stop)
    await waitFor(() => expect(answerBox()).toHaveValue('It retries, it backs off exponentially'))
    expect(answerBox()).toHaveFocus()
    expect(mic.track.stop).toHaveBeenCalled()
    expect(uploaded(calls).type).toBe('audio/webm;codecs=opus')
    expect(screen.getByText(/correct anything it misheard/)).toBeInTheDocument()

    await user.type(answerBox(), ' with jitter')
    await user.click(sendButton())
    expect(FakeSocket.latest.answers).toEqual([
      {
        type: 'answer',
        turn_id: 'turn-1',
        text: 'It retries, it backs off exponentially with jitter',
        spoken: true,
        stt_confidence: 0.82,
      },
    ])
    expect(screen.queryByText(/correct anything it misheard/)).not.toBeInTheDocument()

    // The next answer starts out typed
    FakeSocket.latest.receive(aQuestion({ turn_id: 'turn-3', text: 'What if Redis is down?' }))
    await user.type(answerBox(), 'It waits')
    await user.click(sendButton())
    expect(FakeSocket.latest.answers[1]).toMatchObject({ spoken: false, stt_confidence: null })
  })

  it('keeps the lowest confidence when an answer is spoken in parts', async () => {
    let next = 0
    const replies = [HEARD, { text: 'and gives up after five tries', confidence: 0.6 }]
    const { user } = await join({ [TRANSCRIBE]: () => replies[next++] })
    FakeSocket.latest.receive(aQuestion())
    stubMicrophone()

    await speak(user)
    await waitFor(() => expect(answerBox()).toHaveValue(HEARD.text))
    await speak(user)
    await waitFor(() =>
      expect(answerBox()).toHaveValue(`${HEARD.text} and gives up after five tries`),
    )
    await user.click(sendButton())
    expect(FakeSocket.latest.answers[0]).toMatchObject({ spoken: true, stt_confidence: 0.6 })
  })

  it('stops counting the answer as spoken once the box is cleared', async () => {
    const { user } = await join()
    FakeSocket.latest.receive(aQuestion())
    stubMicrophone()
    await speak(user)
    await waitFor(() => expect(answerBox()).toHaveValue(HEARD.text))

    await user.clear(answerBox())
    expect(screen.queryByText(/correct anything it misheard/)).not.toBeInTheDocument()
    await user.type(answerBox(), 'It backs off')
    await user.click(sendButton())
    expect(FakeSocket.latest.answers).toMatchObject([
      { text: 'It backs off', spoken: false, stt_confidence: null },
    ])
  })

  it('stops recording on Escape', async () => {
    const { user, calls } = await join()
    FakeSocket.latest.receive(aQuestion())
    stubMicrophone()
    await user.click(await recordButton())
    await screen.findByRole('button', { name: 'Stop recording' })

    await user.keyboard('{Escape}')
    await waitFor(() => expect(answerBox()).toHaveValue(HEARD.text))
    expect(callsTo(calls, TRANSCRIBE)).toHaveLength(1)
  })

  it('says it is transcribing, and holds Send until the words are in the box', async () => {
    let reply: (value: typeof HEARD) => void = () => undefined
    const { user } = await join({
      [TRANSCRIBE]: () => new Promise((resolve) => (reply = resolve)),
    })
    FakeSocket.latest.receive(aQuestion())
    stubMicrophone()
    await user.type(answerBox(), 'It retries')
    await speak(user)

    expect(await screen.findByText('Transcribing…')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Record answer' })).toHaveAttribute(
      'aria-disabled',
      'true',
    )
    expect(sendButton()).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByText(/You can send once the transcript is in the box/)).toBeInTheDocument()

    act(() => reply(HEARD))
    await waitFor(() => expect(answerBox()).toHaveValue(`It retries ${HEARD.text}`))
    expect(sendButton()).not.toHaveAttribute('aria-disabled')
  })

  it('says plainly when the microphone is refused, and typing still works', async () => {
    const { user } = await join()
    FakeSocket.latest.receive(aQuestion())
    stubMicrophone(new DOMException('Permission denied', 'NotAllowedError'))
    await user.type(answerBox(), 'It retries')

    await user.click(await recordButton())
    expect(await screen.findByRole('alert')).toHaveTextContent(/Microphone access was refused/)
    expect(answerBox()).toHaveValue('It retries')

    await user.type(answerBox(), ' with a backoff')
    await user.click(sendButton())
    expect(FakeSocket.latest.answers).toMatchObject([
      { text: 'It retries with a backoff', spoken: false, stt_confidence: null },
    ])
  })

  it('says so when the browser cannot record', async () => {
    const { user } = await join()
    FakeSocket.latest.receive(aQuestion())
    vi.stubGlobal('MediaRecorder', undefined)

    await user.click(await recordButton())
    expect(await screen.findByRole('alert')).toHaveTextContent(/cannot record audio/)
  })

  it('shows why a transcription failed, keeps the text, and can send the recording again', async () => {
    let attempts = 0
    const { user, calls } = await join({
      [TRANSCRIBE]: () =>
        ++attempts === 1
          ? failure(502, 'The speech service did not respond. You can type your answer instead.')
          : HEARD,
    })
    FakeSocket.latest.receive(aQuestion())
    stubMicrophone()
    await user.type(answerBox(), 'It retries')
    await speak(user)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The speech service did not respond. You can type your answer instead.',
    )
    expect(answerBox()).toHaveValue('It retries')

    await user.click(screen.getByRole('button', { name: 'Try transcribing again' }))
    await waitFor(() => expect(answerBox()).toHaveValue(`It retries ${HEARD.text}`))
    // The same recording, not a new one
    expect(FakeMediaRecorder.all).toHaveLength(1)
    expect(uploaded(calls, 1)).toMatchObject({ type: uploaded(calls, 0).type, size: 10 })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('says when no speech was heard', async () => {
    const { user } = await join({ [TRANSCRIBE]: { text: '  ', confidence: null } })
    FakeSocket.latest.receive(aQuestion())
    stubMicrophone()
    await user.type(answerBox(), 'It retries')
    await speak(user)

    expect(
      await screen.findByText('No speech was heard. Try again, or type your answer.'),
    ).toBeInTheDocument()
    expect(answerBox()).toHaveValue('It retries')
    await user.click(sendButton())
    expect(FakeSocket.latest.answers).toMatchObject([{ spoken: false }])
  })

  it('cannot record while there is no question to answer', async () => {
    const { user } = await join()
    const mic = stubMicrophone()

    const record = await recordButton()
    expect(record).toHaveAttribute('aria-disabled', 'true')
    await user.click(record)
    expect(mic.getUserMedia).not.toHaveBeenCalled()
  })

  it('records in a format the browser supports, and stops at five minutes', async () => {
    const { user, calls } = await join()
    FakeMediaRecorder.supported = new Set(['audio/mp4'])
    FakeSocket.latest.receive(aQuestion())
    stubMicrophone()

    await user.click(await recordButton())
    await screen.findByRole('button', { name: 'Stop recording' })
    expect(FakeMediaRecorder.latest.mimeType).toBe('audio/mp4')
    act(() => {
      vi.advanceTimersByTime(299_000)
    })
    expect(screen.getByRole('timer', { name: 'Recording time' })).toHaveTextContent('4:59')
    expect(callsTo(calls, TRANSCRIBE)).toHaveLength(0)

    await act(() => vi.advanceTimersByTimeAsync(1000))
    await waitFor(() => expect(answerBox()).toHaveValue(HEARD.text))
    expect(uploaded(calls).type).toBe('audio/mp4')
    expect(uploaded(calls).name).toBe('answer.mp4')
  })

  it('lets go of the microphone when the page closes mid-recording', async () => {
    const { user, calls } = await join()
    FakeSocket.latest.receive(aQuestion())
    const mic = stubMicrophone()
    await user.click(await recordButton())
    await screen.findByRole('button', { name: 'Stop recording' })

    cleanup()
    expect(mic.track.stop).toHaveBeenCalled()
    expect(FakeMediaRecorder.latest.state).toBe('inactive')
    await act(() => Promise.resolve())
    expect(callsTo(calls, TRANSCRIBE)).toHaveLength(0)
  })

  it('blocks Send when a transcript takes the answer over the length limit', async () => {
    sessionStorage.setItem('ai-interviewer.draft.interview-1', 'x'.repeat(7990))
    const { user } = await join()
    FakeSocket.latest.receive(aQuestion())
    stubMicrophone()
    await speak(user)

    expect(await screen.findByText(/characters over the limit/)).toBeInTheDocument()
    expect(sendButton()).toHaveAttribute('aria-disabled', 'true')
  })
})

describe('reading the question aloud', () => {
  const speech = () => new Response('ID3', { headers: { 'Content-Type': 'audio/mpeg' } })

  it('reads the question only when asked, and can stop', async () => {
    const playback = stubPlayback()
    const { user, calls } = await join({ [SYNTHESIZE]: speech })
    FakeSocket.latest.receive(aQuestion())

    const read = await screen.findByRole('button', { name: 'Read the question aloud' })
    expect(playback.played).toHaveLength(0)
    await user.click(read)

    const stop = await screen.findByRole('button', { name: 'Stop reading' })
    expect(callsTo(calls, SYNTHESIZE)).toMatchObject([
      { body: { text: 'Why does the worker retry?' } },
    ])
    expect(playback.played).toHaveLength(1)
    expect(playback.played[0]?.src).toBe('blob:speech')

    await user.click(stop)
    expect(playback.pause).toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Read the question aloud' })).toBeInTheDocument()
  })

  it('goes back to the start when it has finished, and replays without asking again', async () => {
    const playback = stubPlayback()
    const { user, calls } = await join({ [SYNTHESIZE]: speech })
    FakeSocket.latest.receive(aQuestion())
    await user.click(await screen.findByRole('button', { name: 'Read the question aloud' }))
    await screen.findByRole('button', { name: 'Stop reading' })

    act(() => {
      playback.played[0]?.dispatchEvent(new Event('ended'))
    })
    await user.click(screen.getByRole('button', { name: 'Read the question aloud' }))
    expect(playback.played).toHaveLength(2)
    expect(callsTo(calls, SYNTHESIZE)).toHaveLength(1)

    // The audio is let go once its question is answered
    await user.type(answerBox(), 'It backs off')
    await user.click(sendButton())
    expect(playback.revokeObjectURL).toHaveBeenCalledWith('blob:speech')
  })

  it('shows why the question could not be read', async () => {
    stubPlayback()
    const { user } = await join({
      [SYNTHESIZE]: failure(502, 'The speech service did not respond. You can type your answer instead.'),
    })
    FakeSocket.latest.receive(aQuestion())
    await user.click(await screen.findByRole('button', { name: 'Read the question aloud' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('The speech service did not respond')
    expect(screen.getByRole('button', { name: 'Read the question aloud' })).toBeInTheDocument()
  })
})
