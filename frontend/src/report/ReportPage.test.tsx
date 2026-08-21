import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Report, Role } from '../api/types'
import {
  anInterviewDetail,
  aReport,
  aReviewerInterview,
  asCandidateSees,
  aScore,
  aTurn,
  aUser,
} from '../test/fixtures'
import { callsTo, failure, mockApi } from '../test/mockApi'
import { renderApp } from '../test/renderApp'

function open(report: Report, role: Role = 'reviewer', routes: Record<string, unknown> = {}) {
  const calls = mockApi({
    'GET /auth/me': aUser({ role, email: `${role}@example.com` }),
    'GET /interviews/interview-1/report': report,
    'GET /interviews/interview-1': anInterviewDetail({
      status: 'done',
      turns: [
        aTurn(),
        aTurn({ id: 'turn-2', idx: 1, role: 'candidate', text: 'Well, it backs off exponentially' }),
      ],
    }),
    'GET /reviewer/interviews': [],
    ...routes,
  })
  return { calls, ...renderApp('/interviews/interview-1/report') }
}

const entry = (name: string) => screen.findByRole('article', { name })

describe('report', () => {
  it('tells a reviewer whose report it is', async () => {
    open(aReport(), 'reviewer', {
      'GET /reviewer/interviews': [aReviewerInterview({ candidate_email: 'asha@example.com' })],
    })
    expect(await screen.findByText('asha@example.com')).toBeInTheDocument()
  })

  it('always says that a human decides', async () => {
    open(asCandidateSees(aReport()), 'candidate')
    expect(
      await screen.findByText('AI recommendation. A human makes the decision.'),
    ).toBeInTheDocument()
    expect(screen.getByText(/No one is rejected automatically/)).toBeInTheDocument()
  })

  it('shows a score with its quote, code reference, rationale and confidence', async () => {
    open(aReport())
    const score = await entry('Code understanding')
    expect(score).toHaveTextContent('3 of 4')
    expect(score).toHaveTextContent('Confidence 80%')
    expect(score).toHaveTextContent('it backs off exponentially')
    expect(score).toHaveTextContent('worker/retry.py:10-24')
    expect(score).toHaveTextContent('Explained the retry loop precisely.')
    expect(score).not.toHaveTextContent('Evidence not verified')
    const link = within(score).getByRole('link', { name: 'Find in transcript' })
    const target = document.getElementById((link.getAttribute('href') ?? '').slice(1))
    expect(target).toHaveTextContent('Well, it backs off exponentially')
  })

  it('marks only the scores whose evidence was not verified', async () => {
    open(
      aReport({
        scores: [aScore(), aScore({ id: 's2', dimension: 'design_reasoning', flagged: true })],
      }),
    )
    expect(await entry('Design reasoning')).toHaveTextContent('Evidence not verified')
    expect(screen.getAllByText('Evidence not verified')).toHaveLength(1)
  })

  it('lists the dimensions the interview did not cover', async () => {
    open(aReport())
    await entry('Code understanding')
    for (const name of [
      'Design reasoning',
      'Trade-offs and limitations',
      'Debugging and testing',
      'Backing up claims',
    ]) {
      const missing = await entry(name)
      expect(missing).toHaveTextContent('Not assessed in this interview')
      expect(within(missing).queryByRole('button')).not.toBeInTheDocument()
    }
  })

  it('leaves out what a candidate does not receive, instead of showing it empty', async () => {
    const full = aReport({ scores: [aScore({ human: null })], decision: 'hold' })
    open(asCandidateSees(full), 'candidate')
    await entry('Code understanding')
    const main = screen.getByRole('main')
    expect(main).not.toHaveTextContent(/null|undefined/)
    for (const name of ['Decision', 'Signals, not scores', 'How this was made']) {
      expect(screen.queryByRole('region', { name })).not.toBeInTheDocument()
    }
    expect(main).not.toHaveTextContent('The AI’s recommendation:')
    expect(screen.queryByRole('button', { name: /your own score/ })).not.toBeInTheDocument()
  })

  it('shows candidates everything in their own practice report', async () => {
    open(aReport({ mode: 'practice' }), 'candidate')
    expect(await screen.findByText('Mixed')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Signals, not scores' })).toBeInTheDocument()
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
  })

  it('keeps signals apart from the scores and says they do not count', async () => {
    open(aReport())
    const signals = await screen.findByRole('region', { name: 'Signals, not scores' })
    expect(signals).toHaveTextContent('One large first commit')
    expect(signals).toHaveTextContent('They did not affect any score')
    expect(screen.getByRole('region', { name: 'Scores' })).not.toHaveTextContent(
      'One large first commit',
    )
  })

  it('names the models and prompt versions', async () => {
    open(aReport())
    const made = await screen.findByRole('region', { name: 'How this was made' })
    expect(made).toHaveTextContent('gemini-test')
    expect(made).toHaveTextContent('rubric_scorev2')
  })

  it('mentions speech only when answers were spoken', async () => {
    open(aReport({ stt_used: true }))
    expect(await screen.findByText(/Fluency and accent are not scored/)).toBeInTheDocument()
  })

  it('marks spoken answers in the transcript, with the confidence when it is known', async () => {
    open(aReport({ stt_used: true }), 'reviewer', {
      'GET /interviews/interview-1': anInterviewDetail({
        status: 'done',
        turns: [
          aTurn(),
          aTurn({ id: 'turn-2', idx: 1, role: 'candidate', text: 'Typed', spoken: false }),
          aTurn({ id: 'turn-3', idx: 2, role: 'candidate', text: 'Said', spoken: true }),
          aTurn({
            id: 'turn-4',
            idx: 3,
            role: 'candidate',
            text: 'Mumbled',
            spoken: true,
            stt_confidence: 0.42,
          }),
        ],
      }),
    })
    const answer = async (text: string) => (await screen.findByText(text)).parentElement
    expect(await answer('Typed')).toHaveTextContent(/^AnswerTyped$/)
    expect(await answer('Said')).toHaveTextContent(
      'spoken and transcribed, then checked by the candidate',
    )
    expect(await answer('Said')).not.toHaveTextContent('confidence')
    expect(await answer('Mumbled')).toHaveTextContent('(transcription confidence 42%)')
  })

  it('explains a report that is not ready', async () => {
    open(aReport(), 'candidate', {
      'GET /interviews/interview-1/report': failure(404, 'The report is not ready'),
    })
    expect(await screen.findByRole('alert')).toHaveTextContent('The report is not ready')
    expect(screen.getByRole('link', { name: 'Go to the interview' })).toBeInTheDocument()
  })
})

describe('reviewing', () => {
  it('needs a reason for an override, and shows both scores afterwards', async () => {
    const human = { score: 2, rationale: 'Missed the jitter.', grader_email: 'reviewer@example.com' }
    const route = 'PATCH /reports/report-1/scores/score-1'
    const { user, calls } = open(aReport(), 'reviewer', { [route]: aScore({ human }) })
    const score = within(await entry('Code understanding'))

    await user.click(score.getByRole('button', { name: /Give your own score/ }))
    await user.click(score.getByRole('radio', { name: '2' }))
    await user.click(score.getByRole('button', { name: 'Save score' }))
    expect(score.getByRole('alert')).toHaveTextContent('Give a reason for your score.')
    expect(callsTo(calls, route)).toHaveLength(0)

    await user.type(score.getByLabelText('Reason (required)'), 'Missed the jitter.')
    await user.click(score.getByRole('button', { name: 'Save score' }))

    expect(await score.findByText('Reviewer’s score')).toBeInTheDocument()
    expect(callsTo(calls, route)[0]?.body).toEqual({ score: 2, rationale: 'Missed the jitter.' })
    const article = await entry('Code understanding')
    expect(article).toHaveTextContent('AI score3 of 4')
    expect(article).toHaveTextContent('Reviewer’s score2 of 4')
    expect(article).toHaveTextContent('reviewer@example.com')
  })

  it('suggests no decision, and records the one the reviewer makes', async () => {
    const route = 'PATCH /reports/report-1/decision'
    const { user, calls } = open(aReport({ recommendation: 'weak' }), 'reviewer', {
      [route]: aReport({ decision: 'hold', decided_by: 'reviewer@example.com' }),
    })
    const decision = within(await screen.findByRole('region', { name: 'Decision' }))
    for (const radio of decision.getAllByRole('radio')) expect(radio).not.toBeChecked()
    await user.click(decision.getByRole('button', { name: 'Record decision' }))
    expect(decision.getByRole('alert')).toHaveTextContent('Choose an outcome first.')
    expect(callsTo(calls, route)).toHaveLength(0)

    await user.click(decision.getByRole('radio', { name: 'Hold' }))
    await user.click(decision.getByRole('button', { name: 'Record decision' }))
    await waitFor(() => expect(callsTo(calls, route)[0]?.body).toEqual({ decision: 'hold' }))
    expect(await screen.findByText('On hold by reviewer@example.com')).toBeInTheDocument()
  })
})
