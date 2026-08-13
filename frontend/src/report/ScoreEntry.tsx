import type { Score } from '../api/types'
import { CodeRefText } from '../components/CodeRef'
import { formatPercent } from '../lib/format'
import { OverrideForm } from './OverrideForm'
import type { DIMENSIONS } from './rubric'

const MAX_SCORE = 4

interface ScoreEntryProps {
  dimension: (typeof DIMENSIONS)[number]
  score: Score | undefined
  /** Set for reviewers, who can put their own score beside the AI's. */
  override?: { reportId: string; interviewId: string }
}

export function ScoreEntry({ dimension, score, override }: ScoreEntryProps) {
  const id = `score-${dimension.key}`
  return (
    <li>
      <article
        aria-labelledby={id}
        className="grid gap-x-10 gap-y-4 border-t border-rule py-8 md:grid-cols-[13rem_minmax(0,1fr)]"
      >
        <div>
          <h3 id={id} className="font-serif text-xl leading-snug">
            {dimension.title}
          </h3>
          <p className="mt-1 text-sm text-muted">{dimension.asks}</p>
        </div>
        {score ? (
          <Assessed score={score} title={dimension.title} override={override} />
        ) : (
          <p className="text-muted">Not assessed in this interview</p>
        )}
      </article>
    </li>
  )
}

function Assessed({
  score,
  title,
  override,
}: {
  score: Score
  title: string
  override: ScoreEntryProps['override']
}) {
  const { human } = score
  return (
    <div className="min-w-0 space-y-5">
      <div className="flex flex-wrap gap-x-12 gap-y-4">
        <div>
          <p className="text-sm text-muted">AI score</p>
          <ScoreScale value={score.score} className="text-ink" />
          <p className="mt-1 text-sm text-muted">Confidence {formatPercent(score.confidence)}</p>
        </div>
        {human && (
          <div className="text-pen">
            <p className="text-sm">Reviewer’s score</p>
            <ScoreScale value={human.score} className="text-pen" />
            <p className="mt-1 text-sm">{human.grader_email}</p>
          </div>
        )}
      </div>

      {human && (
        <p className="max-w-prose border-l-4 border-pen pl-4 whitespace-pre-wrap text-pen">
          {human.rationale}
        </p>
      )}

      {score.flagged && (
        <div className="max-w-prose border-l-4 border-caution bg-caution-wash px-4 py-2 text-caution">
          <p className="font-semibold">Evidence not verified</p>
          <p className="text-sm">
            The quote or the code reference below could not be matched to the transcript or the
            repository. Do not rely on this score without checking it.
          </p>
        </div>
      )}

      <p className="max-w-prose">{score.rationale}</p>

      <figure className="max-w-prose">
        {score.quote ? (
          <blockquote className="font-serif text-lg whitespace-pre-wrap italic">
            “{score.quote}”
          </blockquote>
        ) : (
          <p className="text-muted">No quote was given.</p>
        )}
        <figcaption className="mt-2 flex flex-wrap items-baseline gap-x-4 gap-y-1 text-sm">
          {score.code_ref && <CodeRefText text={score.code_ref} />}
          {score.quote && score.turn_id && (
            <a href={`#turn-${score.turn_id}`} className="text-pen underline underline-offset-4">
              Find in transcript
            </a>
          )}
        </figcaption>
      </figure>

      {override && <OverrideForm key={human?.score} score={score} title={title} {...override} />}
    </div>
  )
}

function ScoreScale({ value, className }: { value: number; className: string }) {
  return (
    <div className={`flex items-center gap-3 ${className}`}>
      <p className="text-3xl leading-tight font-medium tabular-nums">
        {value} <span className="text-base font-normal">of {MAX_SCORE}</span>
      </p>
      <span aria-hidden="true" className="flex gap-1">
        {Array.from({ length: MAX_SCORE }, (_, step) => (
          <span
            key={step}
            className={`h-5 w-2 border border-current ${step < value ? 'bg-current' : ''}`}
          />
        ))}
      </span>
    </div>
  )
}
