import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { configQuery, interviewQuery, isOver, projectsQuery } from '../api/queries'
import type { InterviewDetail } from '../api/types'
import { Button, buttonClass } from '../components/Button'
import { CodeRefList } from '../components/CodeRef'
import { ConfirmAction } from '../components/ConfirmAction'
import { ErrorText, Notice } from '../components/Feedback'
import { MODE_LABELS } from '../lib/format'
import { AnswerInput } from './AnswerInput'
import { Countdown, useSecondsLeft } from './Countdown'
import { ReadAloud } from './ReadAloud'
import type { Exchange, InterviewState } from './state'
import { Feedback, Transcript } from './Transcript'
import { useInterview } from './useInterview'

const POLL_MS = 2000
const SLOW_REPLY_MS = 30_000

export function InterviewRoom({ interview: initial }: { interview: InterviewDetail }) {
  const { state, current, submit, resendLast, end, setDraft, appendToDraft, retryNow } =
    useInterview(initial.id)
  const voice = useQuery(configQuery).data?.voice_enabled ?? false
  const secondsLeft = useSecondsLeft(state.ended ? null : state.clock)
  const timeUp = secondsLeft === 0
  const interview = useInterviewUntilDone(initial, state.ended || timeUp)
  const repo = useOnlyRepo(interview)

  const ended = state.ended || isOver(interview.status)
  const answered = state.exchanges.filter(({ answer }) => answer !== null)
  const lastAnswered = answered.at(-1)

  return (
    <>
      <title>{`${MODE_LABELS[interview.mode]} · AI Interviewer`}</title>
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 pt-8 pb-6">
        <h1 className="font-serif text-xl">
          {MODE_LABELS[interview.mode]}: {interview.project_names.join(', ')}
        </h1>
        {state.topics && state.topics.total > 0 && !ended && (
          <p className="text-muted">
            {state.topics.covered} of {state.topics.total} topics covered
          </p>
        )}
      </div>

      {ended ? (
        <Outcome interview={interview} />
      ) : state.connection === 'refused' ? (
        <div className="border-t border-rule pt-6">
          <ErrorText error={state.error} />
          <Link to="/projects" className={`mt-6 ${buttonClass()}`}>
            Back to my projects
          </Link>
        </div>
      ) : (
        <div className="grid gap-x-10 gap-y-6 border-t border-rule pt-8 md:grid-cols-[13rem_minmax(0,1fr)]">
          <aside aria-label="Progress" className="flex items-end justify-between gap-4 md:block">
            {secondsLeft !== null && <Countdown seconds={secondsLeft} />}
            {current && (
              <div className="text-right text-sm text-muted md:mt-6 md:text-left">
                <p>Question {state.exchanges.length}</p>
                {current.topic && <p>{current.topic}</p>}
                {current.difficulty && <p>Difficulty {current.difficulty.slice(1)} of 4</p>}
              </div>
            )}
          </aside>

          <div className="min-w-0 space-y-6">
            <ConnectionNotice state={state} onRetry={retryNow} />
            <ErrorText error={state.error} />
            {timeUp && (
              <Notice tone="caution">
                Time is up. Send what you have, or end the interview below.
              </Notice>
            )}

            <section aria-label="Current question" className="min-h-28 space-y-5">
              {/* Always mounted, so that each change inside it is announced */}
              <div role="status" className="font-serif text-2xl leading-snug md:text-[1.75rem]">
                {current ? (
                  <p>{current.question}</p>
                ) : (
                  <p className="working text-muted">
                    {answered.length > 0 ? 'Reading your answer…' : 'Preparing the first question…'}
                  </p>
                )}
              </div>
              {voice && current && <ReadAloud key={current.turnId} text={current.question} />}
              {current ? (
                <CodeRefList
                  label="Code this question is about"
                  values={current.citations}
                  repo={repo}
                />
              ) : (
                <SlowReply
                  key={answered.length}
                  onResend={
                    answered.length > 0 && state.connection === 'open' ? resendLast : undefined
                  }
                />
              )}
            </section>

            <AnswerInput
              onSubmit={submit}
              draft={state.draft}
              onDraftChange={setDraft}
              onDraftAppend={appendToDraft}
              blocked={whyBlocked(state, current)}
              turnId={current?.turnId ?? null}
              voice={voice}
            />

            {lastAnswered?.feedback && (
              <section aria-labelledby="feedback" className="border-t border-rule pt-6">
                <h2 id="feedback" className="mb-3 font-serif text-xl">
                  Feedback on your last answer
                </h2>
                <Feedback feedback={lastAnswered.feedback} />
              </section>
            )}

            <div className="border-t border-rule pt-6">
              <ConfirmAction
                trigger="End interview"
                question="End the interview now?"
                detail="It is scored on the answers you have sent. Anything you did not get to is reported as not assessed. Text you have not sent is lost."
                confirm="End and score it"
                cancel="Keep going"
                onConfirm={end}
              />
            </div>
          </div>
        </div>
      )}

      {answered.length > 0 && (
        <section aria-labelledby="transcript" className="mt-12 border-t-2 border-ink pt-6">
          <h2 id="transcript" className="mb-6 font-serif text-xl">
            {ended ? 'Transcript' : 'Earlier questions'}
          </h2>
          <Transcript
            repo={repo}
            exchanges={
              ended
                ? answered
                : // Newest first; the latest feedback is already shown above
                  answered
                    .map((item) => (item === lastAnswered ? { ...item, feedback: null } : item))
                    .reverse()
            }
          />
        </section>
      )}
    </>
  )
}

function whyBlocked(state: InterviewState, current: Exchange | null): string | null {
  if (state.connection !== 'open') return 'You can send this once the connection is back.'
  if (!current) return 'You can send an answer when the next question is here.'
  return null
}

/** The stored interview, checked again and again once it may have ended, until it is final. */
function useInterviewUntilDone(initial: InterviewDetail, watching: boolean): InterviewDetail {
  const { data } = useQuery({
    ...interviewQuery(initial.id),
    refetchInterval: ({ state }) => {
      const status = state.data?.status
      const final = status === 'done' || status === 'failed'
      return (watching || status === 'scoring') && !final ? POLL_MS : false
    },
  })
  return data ?? initial
}

/**
 * Citations do not say which repository they are in. With one project there is only one
 * possibility, so they can link to GitHub; otherwise they stay plain text.
 */
function useOnlyRepo(interview: InterviewDetail) {
  const { data } = useQuery({ ...projectsQuery, refetchInterval: false })
  const [name, ...others] = interview.project_names
  if (!data || name === undefined || others.length > 0) return null
  const matches = data.filter((project) => project.name === name)
  return matches.length === 1 ? (matches[0]?.repo ?? null) : null
}

function ConnectionNotice({ state, onRetry }: { state: InterviewState; onRetry: () => void }) {
  const waiting = state.connection === 'waiting-to-retry'
  if (!waiting && (state.connection === 'open' || !state.joined)) return null
  return (
    <Notice tone="caution" className="flex flex-wrap items-center justify-between gap-3">
      <p role="alert">
        {state.joined
          ? 'Connection lost. Reconnecting; what you typed is kept.'
          : 'The interview is not answering. Trying again.'}
      </p>
      {waiting && <Button onClick={onRetry}>Try now</Button>}
    </Notice>
  )
}

/** Appears only when a reply takes unusually long, with a way out if it got lost. */
function SlowReply({ onResend }: { onResend?: () => void }) {
  const [slow, setSlow] = useState(false)
  useEffect(() => {
    if (slow) return
    const timer = setTimeout(() => setSlow(true), SLOW_REPLY_MS)
    return () => clearTimeout(timer)
  }, [slow])
  if (!slow) return null
  return (
    <div className="flex flex-wrap items-center gap-3 text-muted">
      <p>This is taking longer than usual.</p>
      {onResend && (
        <Button
          onClick={() => {
            onResend()
            setSlow(false)
          }}
        >
          Send my answer again
        </Button>
      )}
    </div>
  )
}

function Outcome({ interview }: { interview: InterviewDetail }) {
  return (
    <section aria-label="Result" className="max-w-prose border-t border-rule pt-8">
      <div role="status">
        {interview.status === 'done' ? (
          <p className="font-serif text-2xl">Your report is ready.</p>
        ) : interview.status === 'failed' ? (
          <p className="font-serif text-2xl">This interview could not be scored.</p>
        ) : (
          <>
            <p className="font-serif text-2xl">
              <span className="working">Scoring your answers…</span>
            </p>
            <p className="mt-2 text-muted">
              Every score needs a quote from you and a place in your code, so this can take a minute
              or two. You can leave this page; the report will be in your list of interviews.
            </p>
          </>
        )}
      </div>
      {interview.status === 'failed' && (
        <ErrorText error={interview.error ?? 'No reason was given. Your answers are kept.'} />
      )}
      <p className="mt-6">
        {interview.status === 'done' ? (
          <Link to={`/interviews/${interview.id}/report`} className={buttonClass('primary')}>
            Read the report
          </Link>
        ) : (
          <Link to="/projects" className={buttonClass()}>
            Back to my projects
          </Link>
        )}
      </p>
    </section>
  )
}
