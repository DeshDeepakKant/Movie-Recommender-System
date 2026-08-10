import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { api } from '../api/client'
import { projectsQuery } from '../api/queries'
import { Button } from '../components/Button'
import { ErrorText, LoadError, Loading } from '../components/Feedback'
import { Field } from '../components/Field'
import { ProjectEntry } from './ProjectEntry'

/** The last part of a repository URL, used as the project's name until it is changed. */
function nameFromUrl(url: string): string {
  const last = url.replace(/[?#].*$/, '').replace(/\/+$/, '').split('/').pop() ?? ''
  return last.replace(/\.git$/, '').slice(0, 200)
}

export function ProjectList() {
  const projects = useQuery(projectsQuery)
  return (
    <div>
      {projects.isPending && <Loading>Loading your projects</Loading>}
      {projects.error && !projects.data && (
        <LoadError error={projects.error} onRetry={() => void projects.refetch()} />
      )}
      {projects.data?.length === 0 && (
        <p className="text-muted">
          No projects yet. Upload a resume above, or add a repository here.
        </p>
      )}
      {projects.data && projects.data.length > 0 && (
        <ul className="mb-8 divide-y divide-rule">
          {projects.data.map((project) => (
            <ProjectEntry key={project.id} project={project} />
          ))}
        </ul>
      )}
      <AddProject />
    </div>
  )
}

function AddProject() {
  const queryClient = useQueryClient()
  const [url, setUrl] = useState('')
  const add = useMutation({
    mutationFn: (repo_url: string) =>
      api('post', '/api/v1/projects', {
        body: { name: nameFromUrl(repo_url) || repo_url, description: '', repo_url },
      }),
    onSuccess: () => {
      setUrl('')
      return queryClient.invalidateQueries({ queryKey: projectsQuery.queryKey })
    },
  })
  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    if (!add.isPending) add.mutate(url.trim())
  }
  return (
    <form onSubmit={onSubmit} className="mt-4 max-w-prose">
      <div className="flex flex-wrap items-end gap-3">
        <Field
          className="min-w-0 grow basis-64"
          label="Add a project by GitHub URL"
          hint="A public repository"
          type="url"
          required
          maxLength={300}
          placeholder="https://github.com/you/project"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
        />
        <Button type="submit" busy={add.isPending}>
          Add project
        </Button>
      </div>
      <ErrorText error={add.error} />
    </form>
  )
}
