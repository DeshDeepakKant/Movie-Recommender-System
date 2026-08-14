import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useParams } from 'react-router'
import { interviewQuery } from '../api/queries'
import type { InterviewDetail } from '../api/types'
import { Button } from '../components/Button'
import { LoadError, Loading } from '../components/Feedback'
import { PageHeader } from '../components/Section'
import { InterviewRoom } from './InterviewRoom'

export function InterviewPage() {
  const { interviewId = '' } = useParams()
  const interview = useQuery(interviewQuery(interviewId))
  if (interview.isPending) return <Loading>Loading the interview</Loading>
  if (!interview.data) {
    return (
      <PageHeader title="This interview could not be opened">
        <LoadError error={interview.error} onRetry={() => void interview.refetch()} />
      </PageHeader>
    )
  }
  return <Interview key={interviewId} interview={interview.data} />
}

function Interview({ interview }: { interview: InterviewDetail }) {
  const [begun, setBegun] = useState(interview.status !== 'created')
  // Once begun it stays begun, however the stored status changes underneath
  if (begun) return <InterviewRoom interview={interview} />
  return <Ready interview={interview} onBegin={() => setBegun(true)} />
}

function Ready({ interview, onBegin }: { interview: InterviewDetail; onBegin: () => void }) {
  const minutes = Math.round(interview.time_limit_s / 60)
  const practice = interview.mode === 'practice'
  return (
    <>
      <PageHeader
        title={`${practice ? 'Practice on' : 'Interview about'} ${interview.project_names.join(', ')}`}
      />
      <div className="max-w-prose border-t border-rule pt-8">
        <ul className="list-disc space-y-3 pl-5 text-lg marker:text-muted">
          <li>You have {minutes} minutes. The clock starts when you press Begin.</li>
          <li>
            Each question names the file and lines it is about. Keep your code open and look things
            up whenever you like.
          </li>
          <li>
            “I don’t know” is a fair answer. Saying what you would check next is a better one.
          </li>
          <li>If your connection drops, this page reconnects and keeps what you typed.</li>
          <li>
            {practice
              ? 'After each answer you see what you covered and what you could add.'
              : 'The AI writes a report with a recommendation. A person reads it and decides.'}
          </li>
        </ul>
        <Button variant="primary" className="mt-8 min-h-12 px-8 text-lg" onClick={onBegin}>
          Begin
        </Button>
      </div>
    </>
  )
}
