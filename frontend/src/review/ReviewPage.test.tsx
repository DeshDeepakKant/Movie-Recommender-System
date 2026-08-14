import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { ReviewerInterview } from '../api/types'
import { aReviewerInterview, aUser } from '../test/fixtures'
import { failure, mockApi } from '../test/mockApi'
import { renderApp } from '../test/renderApp'

function open(interviews: ReviewerInterview[] | Response, path = '/review') {
  mockApi({
    'GET /auth/me': aUser({ role: 'reviewer' }),
    'GET /reviewer/interviews': interviews,
  })
  return renderApp(path)
}

const LIST = [
  aReviewerInterview({ id: 'a', candidate_email: 'asha@example.com' }),
  aReviewerInterview({ id: 'b', candidate_email: 'ben@example.com', decision: 'advance' }),
  aReviewerInterview({
    id: 'c',
    candidate_email: 'chen@example.com',
    status: 'scoring',
    recommendation: null,
  }),
]

const candidates = () =>
  screen
    .getAllByRole('row')
    .slice(1)
    .map((row) => /\w+(?=@)/.exec(row.textContent)?.[0])

describe('review list', () => {
  it('links finished interviews to their reports', async () => {
    open(LIST)
    expect(await screen.findByRole('link', { name: 'asha@example.com' })).toHaveAttribute(
      'href',
      '/interviews/a/report',
    )
    expect(screen.queryByRole('link', { name: 'chen@example.com' })).not.toBeInTheDocument()
    expect(screen.getByText('Being scored')).toBeInTheDocument()
  })

  it('filters by decision and by text, and keeps the filters in the address', async () => {
    const { user } = open(LIST)
    await screen.findByRole('link', { name: 'asha@example.com' })
    await user.selectOptions(screen.getByLabelText('Decision'), 'Needs a decision')
    expect(candidates()).toEqual(['asha'])
    expect(screen.getByTestId('path')).toHaveTextContent('/review?decision=none')

    await user.selectOptions(screen.getByLabelText('Decision'), 'All')
    await user.type(screen.getByLabelText('Candidate or project'), 'BEN')
    expect(candidates()).toEqual(['ben'])
  })

  it('offers to clear filters that match nothing', async () => {
    const { user } = open(LIST, '/review?decision=reject')
    await user.click(await screen.findByRole('button', { name: 'Clear filters' }))
    expect(candidates()).toHaveLength(3)
  })

  it('explains an empty list and a failed one', async () => {
    open([])
    expect(await screen.findByText(/No interviews yet/)).toBeInTheDocument()
  })

  it('shows a load error with a retry', async () => {
    open(failure(403, 'Not allowed for your role'))
    expect(await screen.findByRole('alert')).toHaveTextContent('Not allowed for your role')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })
})
