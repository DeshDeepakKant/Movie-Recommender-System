import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { api } from '../api/client'
import { isAnalysing, projectsQuery } from '../api/queries'
import type { Claim, Project, Repo } from '../api/types'
import { Button } from '../components/Button'
import { CodeRef } from '../components/CodeRef'
import { ConfirmAction } from '../components/ConfirmAction'
import { ErrorText } from '../components/Feedback'
import { Field } from '../components/Field'
import { SignalList } from '../components/Signals'
import { formatStat, label } from '../lib/format'

/** Runs an API call that changes a project, then reloads the list. */
function useProjectAction<T>(action: (input: T) => Promise<unknown>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: action,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: projectsQuery.queryKey }),
  })
}

export function ProjectEntry({ project }: { project: Project }) {
  const { repo } = project
  const params = { project_id: project.id }
  const confirm = useProjectAction(() =>
    api('patch', '/api/v1/projects/{project_id}', { params, body: { confirmed: true } }),
  )
  const remove = useProjectAction(() =>
    api('delete', '/api/v1/projects/{project_id}', { params }),
  )
  return (
    <li className="py-8 first:pt-0">
      <article aria-labelledby={`project-${project.id}`}>
        <div className="flex flex-wrap items-baseline justify-between gap-x-4">
          <h3 id={`project-${project.id}`} className="font-serif text-2xl">
            {project.name}
          </h3>
          <span className="text-sm text-muted">
            {project.confirmed ? 'Confirmed by you' : 'Not confirmed'}
          </span>
        </div>
        {project.description && <p className="mt-1 max-w-prose">{project.description}</p>}
        {project.stack.length > 0 && (
          <p className="mt-1 text-sm text-muted">{project.stack.join(', ')}</p>
        )}

        <RepoPanel project={project} />
        <Claims claims={project.claims} repo={repo} />

        <div className="mt-5 flex flex-wrap items-start gap-3">
          {!project.confirmed && (
            <Button busy={confirm.isPending} onClick={() => confirm.mutate(undefined)}>
              Confirm this is my project
            </Button>
          )}
          <ConfirmAction
            trigger="Remove"
            question={`Remove ${project.name}?`}
            detail="This deletes the project, its claims and the analysis of its code."
            confirm="Remove project"
            cancel="Keep it"
            danger
            onConfirm={() => remove.mutateAsync(undefined)}
          />
        </div>
        <ErrorText error={confirm.error} />
      </article>
    </li>
  )
}

function RepoPanel({ project }: { project: Project }) {
  const { repo } = project
  const [editing, setEditing] = useState(false)
  const analyse = useProjectAction((repo_id: string) =>
    api('post', '/api/v1/repos/{repo_id}/analyze', { params: { repo_id } }),
  )
  if (!repo || editing) {
    return <LinkRepo project={project} onDone={repo ? () => setEditing(false) : undefined} />
  }
  const busy = isAnalysing(repo.status)
  return (
    <div className="mt-4">
      <p className="font-mono text-sm break-all">
        {repo.url}
        {repo.commit_sha && <span className="text-muted"> @ {repo.commit_sha.slice(0, 7)}</span>}
      </p>
      <div role="status">
        {repo.status === 'pending' && (
          <p className="mt-2 text-muted">Linked. The code has not been read yet.</p>
        )}
        {repo.status === 'queued' && (
          <p className="working mt-2 text-muted">Waiting for an analysis slot…</p>
        )}
        {repo.status === 'running' && (
          <p className="working mt-2 text-muted">{repo.stage ?? 'Reading the code'}…</p>
        )}
        {repo.status === 'done' && <p className="sr-only">Analysis of {project.name} finished.</p>}
      </div>
      {repo.status === 'failed' && (
        <ErrorText error={repo.error ?? 'The analysis failed. Try it again.'} />
      )}
      {repo.status === 'done' && <Analysis repo={repo} />}
      <ErrorText error={analyse.error} />
      {!busy && (
        <div className="mt-4 flex flex-wrap gap-3">
          <Button
            variant={repo.status === 'pending' ? 'primary' : 'secondary'}
            busy={analyse.isPending}
            onClick={() => analyse.mutate(repo.id)}
          >
            {ANALYSE_LABELS[repo.status]}
          </Button>
          <Button onClick={() => setEditing(true)}>Change repository</Button>
        </div>
      )}
    </div>
  )
}

const ANALYSE_LABELS: Record<Repo['status'], string> = {
  pending: 'Start analysis',
  queued: 'Start analysis',
  running: 'Start analysis',
  done: 'Analyse again',
  failed: 'Try again',
}

function LinkRepo({ project, onDone }: { project: Project; onDone?: () => void }) {
  const [url, setUrl] = useState(project.repo?.url ?? '')
  const link = useProjectAction((value: string) =>
    api('post', '/api/v1/projects/{project_id}/repo', {
      params: { project_id: project.id },
      body: { url: value },
    }),
  )
  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    if (!link.isPending) link.mutate(url.trim(), { onSuccess: onDone })
  }
  return (
    <form onSubmit={onSubmit} className="mt-4 max-w-prose">
      <Field
        label={`Repository for ${project.name}`}
        hint={
          project.repo
            ? 'Changing it discards the current analysis.'
            : 'Link the code so questions can be about it.'
        }
        type="url"
        required
        maxLength={300}
        placeholder="https://github.com/you/project"
        value={url}
        onChange={(event) => setUrl(event.target.value)}
      />
      <ErrorText error={link.error} />
      <div className="mt-3 flex flex-wrap gap-3">
        <Button type="submit" variant="primary" busy={link.isPending}>
          {project.repo ? 'Change repository' : 'Link repository'}
        </Button>
        {onDone && <Button onClick={onDone}>Cancel</Button>}
      </div>
    </form>
  )
}

function Analysis({ repo }: { repo: Repo }) {
  const stats = Object.entries(repo.stats)
  return (
    <div className="mt-4 space-y-5">
      {repo.summary && <p className="max-w-prose">{repo.summary}</p>}
      {stats.length > 0 && (
        <dl className="flex flex-wrap gap-x-8 gap-y-3">
          {stats.map(([key, value]) => (
            <div key={key}>
              <dt className="text-sm text-muted">{label(key)}</dt>
              <dd className="font-medium tabular-nums">{formatStat(key, value)}</dd>
            </div>
          ))}
        </dl>
      )}
      {repo.signals.length > 0 && (
        <details>
          <summary className="cursor-pointer text-pen underline underline-offset-4">
            Observations about this repository ({repo.signals.length})
          </summary>
          <div className="mt-3 border-l border-rule pl-4">
            <p className="mb-4 text-sm text-muted">
              These help choose what to ask about. They never affect a score.
            </p>
            <SignalList signals={repo.signals} />
          </div>
        </details>
      )}
    </div>
  )
}

function Claims({ claims, repo }: { claims: Claim[]; repo: Repo | null }) {
  if (claims.length === 0) return null
  return (
    <div className="mt-6">
      <h4 className="font-medium">Claims from your resume</h4>
      <ul className="mt-2 divide-y divide-rule border-y border-rule">
        {claims.map((claim) => (
          <li key={claim.id} className="grid gap-x-6 py-3 sm:grid-cols-[minmax(0,1fr)_14rem]">
            <p>{claim.text}</p>
            <div className="text-sm">
              {claim.status === 'supported' ? (
                <>
                  <p className="text-muted">Supported by code</p>
                  <ul className="mt-1 space-y-1">
                    {claim.evidence.map((reference, index) => (
                      <li key={index}>
                        <CodeRef value={reference} repo={repo} />
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <p className="text-caution">
                  {repo?.status === 'done'
                    ? 'Unverified. You may be asked about it.'
                    : 'Unverified until the code is read.'}
                </p>
              )}
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}
