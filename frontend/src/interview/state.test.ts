import { describe, expect, it } from 'vitest'
import type { ServerMessage } from '../api/ws'
import { anInterviewDetail, aQuestion, aTurn } from '../test/fixtures'
import { appendText, currentExchange, initialState, reduce, type InterviewEvent } from './state'

const run = (...events: InterviewEvent[]) => events.reduce(reduce, initialState)
const received = (message: ServerMessage): InterviewEvent => ({ type: 'received', message, at: 0 })
const answered = (turnId: string, text: string): InterviewEvent => ({
  type: 'answered',
  turnId,
  text,
})
const loaded = (overrides: Parameters<typeof anInterviewDetail>[0] = {}): InterviewEvent => ({
  type: 'loaded',
  interview: anInterviewDetail(overrides),
  at: 0,
})

describe('interview state', () => {
  it('shows a question once, however often the server sends it', () => {
    const state = run(received(aQuestion()), received(aQuestion()))
    expect(state.exchanges).toHaveLength(1)
  })

  it('does not reopen a question that was answered when the server repeats it', () => {
    const state = run(received(aQuestion()), answered('turn-1', 'To survive'), received(aQuestion()))
    expect(currentExchange(state)).toBeNull()
    expect(state.exchanges[0]?.answer).toBe('To survive')
  })

  it('joins saved turns with what only this page knows', () => {
    const state = run(
      received(aQuestion()),
      answered('turn-1', 'To survive'),
      received({
        type: 'feedback',
        turn_id: 'turn-1',
        covered_points: ['Retries'],
        missing_points: [],
      }),
      received(aQuestion({ turn_id: 'turn-3', text: 'And then?' })),
      loaded({
        turns: [aTurn(), aTurn({ id: 'turn-2', idx: 1, role: 'candidate', text: 'To survive' })],
      }),
    )
    expect(state.exchanges.map(({ turnId }) => turnId)).toEqual(['turn-1', 'turn-3'])
    expect(state.exchanges[0]?.feedback?.covered_points).toEqual(['Retries'])
    expect(currentExchange(state)?.question).toBe('And then?')
  })

  it('attaches feedback that names the answer instead of the question', () => {
    const state = run(
      received(aQuestion()),
      answered('turn-1', 'To survive'),
      received({
        type: 'feedback',
        turn_id: 'turn-2',
        covered_points: [],
        missing_points: ['Jitter'],
      }),
    )
    expect(state.exchanges[0]?.feedback?.missing_points).toEqual(['Jitter'])
  })

  it('puts an answer back in the box when the server reports an error', () => {
    const state = run(
      received(aQuestion()),
      answered('turn-1', 'To survive'),
      received({ type: 'error', code: 'llm_failed', message: 'Please send that again.' }),
    )
    expect(state.draft).toBe('To survive')
    expect(currentExchange(state)?.turnId).toBe('turn-1')
    expect(state.error).toBe('Please send that again.')
  })

  it('adds a transcript after what is in the box, never in place of it', () => {
    const state = run(
      { type: 'draft-changed', text: 'It retries' },
      { type: 'draft-appended', text: ' with a backoff ' },
    )
    expect(state.draft).toBe('It retries with a backoff')
  })

  it.each([
    ['', 'Heard', 'Heard'],
    ['Typed', '', 'Typed'],
    ['Typed', '   ', 'Typed'],
    ['Typed', 'heard', 'Typed heard'],
    ['Typed\n', 'heard', 'Typed\nheard'],
    ['Typed ', 'heard', 'Typed heard'],
  ])('appends %j and %j as %j', (draft, text, expected) => {
    expect(appendText(draft, text)).toBe(expected)
  })

  it.each(['scoring', 'done', 'failed'] as const)('is over when the status is %s', (status) => {
    expect(run(loaded({ status })).ended).toBe(true)
  })
})
