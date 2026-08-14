import { useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router'
import { reviewQuery } from '../api/queries'
import type { ReviewerInterview } from '../api/types'
import { Button } from '../components/Button'
import { LoadError, Loading } from '../components/Feedback'
import { inputClass } from '../components/Field'
import { PageHeader } from '../components/Section'
import { formatDateTime, STATUS_LABELS } from '../lib/format'
import { decisionLabel, DECISIONS, RECOMMENDATION_LABELS } from '../report/rubric'

interface Filter {
  key: string
  label: string
  options: [value: string, label: string][]
  matches: (interview: ReviewerInterview, value: string) => boolean
}

const FILTERS: Filter[] = [
  {
    key: 'decision',
    label: 'Decision',
    options: [
      ['none', 'Needs a decision'],
      ...DECISIONS.map(({ value, done }): [string, string] => [value, done]),
    ],
    matches: ({ decision, status }, value) =>
      value === 'none' ? decision === null && status === 'done' : decision === value,
  },
  {
    key: 'recommendation',
    label: 'AI recommendation',
    options: Object.entries(RECOMMENDATION_LABELS),
    matches: ({ recommendation }, value) => recommendation === value,
  },
]

export function ReviewPage() {
  const interviews = useQuery(reviewQuery)
  // Filters live in the URL, so Back from a report returns to the same list
  const [params, setParams] = useSearchParams()
  const search = params.get('q') ?? ''

  const setParam = (key: string, value: string) =>
    setParams(
      (previous) => {
        if (value) previous.set(key, value)
        else previous.delete(key)
        return previous
      },
      { replace: true },
    )

  const shown = interviews.data
    ?.filter((interview) =>
      FILTERS.every(({ key, matches }) => {
        const value = params.get(key)
        return !value || matches(interview, value)
      }),
    )
    .filter(({ candidate_email, project_names }) =>
      [candidate_email, ...project_names].join(' ').toLowerCase().includes(search.toLowerCase()),
    )
    .toSorted((a, b) => b.created_at.localeCompare(a.created_at))

  return (
    <>
      <PageHeader title="Reviews">
        <p className="mt-3 max-w-prose text-lg text-muted">
          The AI scores and recommends. Nothing happens to a candidate until you decide.
        </p>
      </PageHeader>

      <form
        role="search"
        aria-label="Filter interviews"
        onSubmit={(event) => event.preventDefault()}
        className="grid grid-cols-2 gap-x-5 gap-y-3 border-t border-rule py-5 md:grid-cols-3"
      >
        <label className="col-span-2 md:col-span-1">
          <span className="text-sm text-muted">Candidate or project</span>
          <input
            type="search"
            className={`${inputClass} mt-1`}
            value={search}
            onChange={(event) => setParam('q', event.target.value)}
          />
        </label>
        {FILTERS.map(({ key, label, options }) => (
          <label key={key}>
            <span className="text-sm text-muted">{label}</span>
            <select
              className={`${inputClass} mt-1`}
              value={params.get(key) ?? ''}
              onChange={(event) => setParam(key, event.target.value)}
            >
              <option value="">All</option>
              {options.map(([value, text]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
            </select>
          </label>
        ))}
      </form>

      {interviews.isPending && <Loading>Loading interviews</Loading>}
      {interviews.error && !interviews.data && (
        <LoadError error={interviews.error} onRetry={() => void interviews.refetch()} />
      )}
      {interviews.data && shown && (
        <>
          <p role="status" className="py-2 text-sm text-muted">
            {shown.length} of {interviews.data.length} interviews
          </p>
          {interviews.data.length === 0 && (
            <p className="text-muted">
              No interviews yet. They appear here as soon as a candidate starts one.
            </p>
          )}
          {interviews.data.length > 0 && shown.length === 0 && (
            <>
              <p className="mb-3 text-muted">No interviews match these filters.</p>
              <Button onClick={() => setParams({}, { replace: true })}>Clear filters</Button>
            </>
          )}
          {shown.length > 0 && <InterviewTable interviews={shown} />}
        </>
      )}
    </>
  )
}

/** A table on wide screens; on narrow ones each row stacks and shows its own labels. */
function InterviewTable({ interviews }: { interviews: ReviewerInterview[] }) {
  return (
    <table role="table" className="block w-full text-left md:table">
      <thead role="rowgroup" className="sr-only md:not-sr-only md:table-header-group">
        <tr role="row" className="border-b border-ink text-sm text-muted">
          {['Candidate', 'AI recommendation', 'Decision'].map((heading) => (
            <th key={heading} role="columnheader" scope="col" className="py-2 pr-6 font-normal">
              {heading}
            </th>
          ))}
        </tr>
      </thead>
      <tbody role="rowgroup" className="block md:table-row-group">
        {interviews.map((interview) => (
          <InterviewRow key={interview.id} interview={interview} />
        ))}
      </tbody>
    </table>
  )
}

function InterviewRow({ interview }: { interview: ReviewerInterview }) {
  const { recommendation, decision, status } = interview
  const cell = 'block md:table-cell md:py-4 md:pr-6 md:align-top'
  const inlineLabel = 'text-sm text-muted md:hidden'
  return (
    <tr role="row" className="block border-b border-rule py-4 md:table-row md:py-0">
      <td role="cell" className={cell}>
        {status === 'done' ? (
          <Link
            to={`/interviews/${interview.id}/report`}
            className="font-medium text-pen underline underline-offset-4 hover:text-pen-strong"
          >
            {interview.candidate_email}
          </Link>
        ) : (
          <span className="font-medium">{interview.candidate_email}</span>
        )}
        <p>{interview.project_names.join(', ')}</p>
        <p className="text-sm text-muted">{formatDateTime(interview.created_at)}</p>
      </td>
      <td role="cell" className={cell}>
        <span className={inlineLabel}>AI recommendation: </span>
        {recommendation ? (
          RECOMMENDATION_LABELS[recommendation]
        ) : (
          <span className="text-muted">{STATUS_LABELS[status]}</span>
        )}
      </td>
      <td role="cell" className={cell}>
        <span className={inlineLabel}>Decision: </span>
        {decision ? (
          <span className="text-pen">{decisionLabel(decision)}</span>
        ) : (
          <span className="text-muted">{status === 'done' ? 'Yours to make' : 'Not yet'}</span>
        )}
      </td>
    </tr>
  )
}
