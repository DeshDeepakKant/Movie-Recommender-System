import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useId, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router'
import { api } from '../api/client'
import { interviewsQuery, projectsQuery } from '../api/queries'
import type { InterviewCreate, InterviewMode } from '../api/types'
import { Button } from '../components/Button'
import { ErrorText } from '../components/Feedback'
import { inputClass } from '../components/Field'

const MAX_PROJECTS = 5
const TIME_LIMITS_MIN = [10, 15, 20, 30, 45, 60]

const MODES: { value: InterviewMode; title: string; text: string }[] = [
  {
    value: 'interview',
    title: 'Interview',
    text: 'For real. A reviewer reads the report and makes the decision.',
  },
  {
    value: 'practice',
    title: 'Practice',
    text: 'After each answer you see what you covered and what you missed.',
  },
]

export function StartInterview() {
  const id = useId()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const projects = useQuery(projectsQuery)
  const [choice, setChoice] = useState<string[] | null>(null)
  const [mode, setMode] = useState<InterviewMode>('interview')
  const [minutes, setMinutes] = useState(30)
  const [problem, setProblem] = useState<string | null>(null)

  const start = useMutation({
    mutationFn: (body: InterviewCreate) => api('post', '/api/v1/interviews', { body }),
    onSuccess: (interview) => {
      void queryClient.invalidateQueries({ queryKey: interviewsQuery.queryKey, exact: true })
      void navigate(`/interviews/${interview.id}`)
    },
  })

  const analysed = projects.data?.filter(({ repo }) => repo?.status === 'done') ?? []
  const ready = analysed.filter(({ confirmed }) => confirmed)
  // A single project needs no choosing
  const chosen = choice ?? (ready.length === 1 ? ready.map((project) => project.id) : [])

  if (analysed.length === 0) {
    return (
      <p className="max-w-prose text-muted">
        An interview needs at least one project whose code has been analysed. Start an analysis
        above; this form appears when it finishes.
      </p>
    )
  }

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    // A project chosen earlier may have been removed or re-linked since
    const project_ids = chosen.filter((projectId) => ready.some((p) => p.id === projectId))
    const found =
      project_ids.length === 0
        ? 'Choose at least one project.'
        : project_ids.length > MAX_PROJECTS
          ? `Choose at most ${MAX_PROJECTS} projects.`
          : null
    setProblem(found)
    if (!found && !start.isPending) start.mutate({ project_ids, mode, time_limit_s: minutes * 60 })
  }

  return (
    <form onSubmit={onSubmit} className="max-w-prose space-y-7">
      <fieldset>
        <legend className="font-medium">Projects to talk about</legend>
        <div className="mt-2 divide-y divide-rule border-y border-rule">
          {analysed.map((project) => (
            <label key={project.id} className="flex items-baseline gap-3 py-2.5">
              <input
                type="checkbox"
                className="size-4 shrink-0 translate-y-0.5 accent-pen"
                disabled={!project.confirmed}
                checked={project.confirmed && chosen.includes(project.id)}
                onChange={(event) =>
                  setChoice(
                    event.target.checked
                      ? [...chosen, project.id]
                      : chosen.filter((other) => other !== project.id),
                  )
                }
              />
              <span className="min-w-0">
                {project.name}
                {!project.confirmed && (
                  <span className="block text-sm text-muted">
                    Confirm this is your project first.
                  </span>
                )}
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      <fieldset>
        <legend className="font-medium">Kind</legend>
        <div className="mt-2 grid gap-3 sm:grid-cols-2">
          {MODES.map(({ value, title, text }) => (
            <label key={value} className="flex items-baseline gap-3">
              <input
                type="radio"
                name="mode"
                className="size-4 shrink-0 translate-y-0.5 accent-pen"
                value={value}
                checked={mode === value}
                onChange={() => setMode(value)}
              />
              <span>
                {title}
                <span className="block text-sm text-muted">{text}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      <div>
        <label htmlFor={id} className="font-medium">
          Time limit
        </label>
        <select
          id={id}
          className={`${inputClass} mt-1 max-w-44`}
          value={minutes}
          onChange={(event) => setMinutes(Number(event.target.value))}
        >
          {TIME_LIMITS_MIN.map((option) => (
            <option key={option} value={option}>
              {option} minutes
            </option>
          ))}
        </select>
      </div>

      <div>
        <Button type="submit" variant="primary" busy={start.isPending}>
          Set up interview
        </Button>
        <p className="mt-2 text-sm text-muted">The clock starts on the next page, when you say so.</p>
        <ErrorText error={problem ?? start.error} />
      </div>
    </form>
  )
}
