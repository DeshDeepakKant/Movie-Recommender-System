import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router'
import { interviewsQuery } from '../api/queries'
import type { Interview } from '../api/types'
import { LoadError, Loading } from '../components/Feedback'
import { formatDateTime, MODE_LABELS, STATUS_LABELS } from '../lib/format'

const LINKS: Record<Interview['status'], { text: string; path: string }> = {
  created: { text: 'Begin', path: '' },
  active: { text: 'Continue', path: '' },
  scoring: { text: 'Follow progress', path: '' },
  done: { text: 'Read the report', path: '/report' },
  failed: { text: 'See what happened', path: '' },
}

export function InterviewList() {
  const interviews = useQuery(interviewsQuery)
  if (interviews.isPending) return <Loading>Loading your interviews</Loading>
  if (!interviews.data) {
    return <LoadError error={interviews.error} onRetry={() => void interviews.refetch()} />
  }
  if (interviews.data.length === 0) {
    return <p className="text-muted">None yet. Your interviews and their reports will be here.</p>
  }
  return (
    <ul className="divide-y divide-rule border-y border-rule">
      {interviews.data.map((interview) => {
        const link = LINKS[interview.status]
        const name = interview.project_names.join(', ')
        return (
          <li
            key={interview.id}
            className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 py-3"
          >
            <div className="min-w-0">
              <p className="font-medium">{name}</p>
              <p className="text-sm text-muted">
                {MODE_LABELS[interview.mode]}, {formatDateTime(interview.created_at)}.{' '}
                {STATUS_LABELS[interview.status]}.
              </p>
            </div>
            <Link
              to={`/interviews/${interview.id}${link.path}`}
              className="text-pen underline underline-offset-4 hover:text-pen-strong"
            >
              {link.text}
              <span className="sr-only">: {name}</span>
            </Link>
          </li>
        )
      })}
    </ul>
  )
}
