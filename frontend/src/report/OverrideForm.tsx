import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useId, useState, type FormEvent } from 'react'
import { api } from '../api/client'
import { reportQuery } from '../api/queries'
import type { Score, ScoreOverride } from '../api/types'
import { Button } from '../components/Button'
import { ErrorText } from '../components/Feedback'
import { inputClass } from '../components/Field'

const CHOICES = [1, 2, 3, 4]
const MIN_REASON = 3
const MAX_REASON = 2000

interface OverrideFormProps {
  score: Score
  title: string
  reportId: string
  interviewId: string
}

export function OverrideForm({ score, title, reportId, interviewId }: OverrideFormProps) {
  const id = useId()
  const queryClient = useQueryClient()
  const [open, setOpen] = useState(false)
  const [value, setValue] = useState(score.human?.score ?? null)
  const [reason, setReason] = useState(score.human?.rationale ?? '')
  const [problem, setProblem] = useState<string | null>(null)

  const save = useMutation({
    mutationFn: (body: ScoreOverride) =>
      api('patch', '/api/v1/reports/{report_id}/scores/{score_id}', {
        params: { report_id: reportId, score_id: score.id },
        body,
      }),
    onSuccess: (updated) => {
      queryClient.setQueryData(reportQuery(interviewId).queryKey, (report) =>
        report && {
          ...report,
          scores: report.scores.map((other) => (other.id === updated.id ? updated : other)),
        },
      )
      setOpen(false)
    },
  })

  if (!open) {
    return (
      <Button onClick={() => setOpen(true)} aria-label={`${score.human ? 'Change your score' : 'Give your own score'}: ${title}`}>
        {score.human ? 'Change your score' : 'Give your own score'}
      </Button>
    )
  }

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    const rationale = reason.trim()
    if (value === null) setProblem('Choose a score from 1 to 4.')
    else if (rationale.length < MIN_REASON) setProblem('Give a reason for your score.')
    else {
      setProblem(null)
      if (!save.isPending) save.mutate({ score: value, rationale })
    }
  }

  return (
    <form onSubmit={onSubmit} className="max-w-prose space-y-4 border-l-4 border-pen pl-4">
      <fieldset>
        <legend className="font-medium">Your score for {title.toLowerCase()}</legend>
        <p className="text-sm text-muted">
          The AI gave {score.score}. Its score stays visible beside yours.
        </p>
        <div className="mt-2 flex gap-6">
          {CHOICES.map((choice) => (
            <label key={choice} className="flex items-center gap-2">
              <input
                type="radio"
                name={`${id}-score`}
                className="size-4 accent-pen"
                checked={value === choice}
                onChange={() => setValue(choice)}
              />
              {choice}
            </label>
          ))}
        </div>
      </fieldset>
      <div>
        <label htmlFor={`${id}-reason`} className="font-medium">
          Reason (required)
        </label>
        <textarea
          id={`${id}-reason`}
          rows={3}
          maxLength={MAX_REASON}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          className={`${inputClass} mt-1`}
        />
      </div>
      <ErrorText error={problem ?? save.error} />
      <div className="flex flex-wrap gap-3">
        <Button type="submit" variant="primary" busy={save.isPending}>
          Save score
        </Button>
        <Button onClick={() => setOpen(false)}>Cancel</Button>
      </div>
    </form>
  )
}
