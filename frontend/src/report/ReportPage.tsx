import { useQuery } from '@tanstack/react-query'
import { Link, useOutletContext, useParams } from 'react-router'
import { ApiError } from '../api/errors'
import { interviewQuery, reportQuery, reviewQuery } from '../api/queries'
import type { InterviewDetail, Report, User } from '../api/types'
import { isReviewer } from '../auth/useSession'
import { buttonClass } from '../components/Button'
import { CodeRefList } from '../components/CodeRef'
import { LoadError, Loading, Notice } from '../components/Feedback'
import { PageHeader, Section } from '../components/Section'
import { SignalList } from '../components/Signals'
import { formatDateTime, formatPercent, MODE_LABELS } from '../lib/format'
import { DecisionForm } from './DecisionForm'
import { decisionLabel, DIMENSIONS, RECOMMENDATION_LABELS } from './rubric'
import { ScoreEntry } from './ScoreEntry'

export function ReportPage() {
  const { interviewId = '' } = useParams()
  const user = useOutletContext<User>()
  const report = useQuery(reportQuery(interviewId))
  const reviews = useQuery({ ...reviewQuery, enabled: isReviewer(user), refetchInterval: false })
  const candidate = reviews.data?.find(({ id }) => id === interviewId)?.candidate_email
  const interview = useQuery(interviewQuery(interviewId))

  if (report.isPending) return <Loading>Loading the report</Loading>
  if (!report.data) {
    const missing = report.error instanceof ApiError && [404, 409].includes(report.error.status)
    return (
      <PageHeader title={missing ? 'There is no report here yet' : 'The report could not be loaded'}>
        <LoadError error={report.error} onRetry={() => void report.refetch()} />
        {missing && !isReviewer(user) && (
          <Link to={`/interviews/${interviewId}`} className={`mt-4 ${buttonClass()}`}>
            Go to the interview
          </Link>
        )}
      </PageHeader>
    )
  }
  return (
    <ReportView
      report={report.data}
      interview={interview.data}
      candidate={candidate}
      reviewer={isReviewer(user)}
    />
  )
}

function ReportView({
  report,
  interview,
  candidate,
  reviewer,
}: {
  report: Report
  interview: InterviewDetail | undefined
  candidate: string | undefined
  reviewer: boolean
}) {
  const { recommendation, signals } = report
  return (
    <>
      <PageHeader
        title={interview ? interview.project_names.join(', ') : 'Interview report'}
        documentTitle="Report"
      >
        <p className="mt-2 text-muted">
          {MODE_LABELS[report.mode]} report
          {interview && `, ${formatDateTime(interview.created_at)}`}
        </p>
        {candidate && <p className="mt-1 font-medium">{candidate}</p>}
      </PageHeader>

      <Notice className="mb-8 max-w-none">
        <p className="font-semibold">AI recommendation. A human makes the decision.</p>
        <p className="text-sm">
          The scores and text below were written by an AI from the interview transcript. They can be
          wrong. No one is rejected automatically.
        </p>
      </Notice>

      <Section title="Summary">
        {recommendation && (
          <p className="mb-4 text-lg">
            The AI’s recommendation:{' '}
            <strong className="font-semibold">{RECOMMENDATION_LABELS[recommendation]}</strong>
          </p>
        )}
        <p className="max-w-prose whitespace-pre-wrap">{report.summary}</p>
      </Section>

      {reviewer && (
        <Section title="Decision" note="Set by a reviewer, never by the AI.">
          <DecisionForm key={report.decision} report={report} />
        </Section>
      )}
      {!reviewer && report.decision && (
        <Section title="Decision" note="Made by a person.">
          <p className="text-lg text-pen">{decisionLabel(report.decision)}</p>
        </Section>
      )}

      <section aria-labelledby="scores" className="border-t-2 border-ink pt-6 pb-4">
        <h2 id="scores" className="font-serif text-2xl">
          Scores
        </h2>
        <p className="mt-1 mb-6 max-w-prose text-muted">
          From 1 to 4, each with the candidate’s own words and the code they were about.
          {report.stt_used &&
            ' Some answers were transcribed from speech, so wording may be slightly off. Fluency and accent are not scored.'}
        </p>
        <ol>
          {DIMENSIONS.map((dimension) => (
            <ScoreEntry
              key={dimension.key}
              dimension={dimension}
              score={report.scores.find((score) => score.dimension === dimension.key)}
              override={
                reviewer ? { reportId: report.id, interviewId: report.interview_id } : undefined
              }
            />
          ))}
        </ol>
      </section>

      {signals && (
        <Section
          title="Signals, not scores"
          note="Observations about the repository and its history. They helped choose what to ask. They did not affect any score above."
        >
          {signals.length > 0 ? (
            <SignalList signals={signals} />
          ) : (
            <p className="text-muted">Nothing was noted.</p>
          )}
        </Section>
      )}

      {interview && interview.turns.length > 0 && (
        <Section title="Transcript">
          <Transcript interview={interview} />
        </Section>
      )}

      {(report.models ?? report.prompt_versions) && (
        <Section title="How this was made" note="The models and prompt versions behind this report.">
          <dl className="grid max-w-prose gap-x-6 gap-y-1 font-mono text-sm sm:grid-cols-[max-content_1fr]">
            {Object.entries(report.models ?? {}).map(([role, model]) => (
              <ProvenanceRow key={role} name={`Model, ${role}`} value={model} />
            ))}
            {Object.entries(report.prompt_versions ?? {}).map(([prompt, version]) => (
              <ProvenanceRow key={prompt} name={`Prompt, ${prompt}`} value={`v${version}`} />
            ))}
          </dl>
        </Section>
      )}
    </>
  )
}

function ProvenanceRow({ name, value }: { name: string; value: string }) {
  return (
    <>
      <dt className="text-muted">{name}</dt>
      <dd className="mb-2 sm:mb-0">{value}</dd>
    </>
  )
}

/** The speech service may not say how sure it was; the answer was checked by the candidate anyway. */
function spokenNote(confidence: number | null): string {
  const said = 'spoken and transcribed, then checked by the candidate'
  return confidence === null ? said : `${said} (transcription confidence ${formatPercent(confidence)})`
}

function Transcript({ interview }: { interview: InterviewDetail }) {
  return (
    <ol className="space-y-6">
      {interview.turns.map((turn) => (
        <li
          key={turn.id}
          id={`turn-${turn.id}`}
          tabIndex={-1}
          className="scroll-mt-6 target:bg-listing target:outline-8 target:outline-listing"
        >
          {turn.role === 'interviewer' ? (
            <div className="space-y-3">
              <p className="max-w-prose font-serif text-lg leading-snug">{turn.text}</p>
              <CodeRefList label="Code cited" values={turn.citations} />
            </div>
          ) : (
            <div className="max-w-prose border-l-4 border-pen pl-4">
              <p className="text-sm text-pen">
                Answer{turn.spoken && `, ${spokenNote(turn.stt_confidence)}`}
              </p>
              <p className="whitespace-pre-wrap">{turn.text}</p>
            </div>
          )}
        </li>
      ))}
    </ol>
  )
}
