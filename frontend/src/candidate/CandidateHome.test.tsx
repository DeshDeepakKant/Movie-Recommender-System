import { act, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { anInterview, aProject, aRepo, aResume, aUser } from '../test/fixtures'
import { callsTo, failure, mockApi, noContent } from '../test/mockApi'
import { renderApp } from '../test/renderApp'

function open(routes: Record<string, unknown> = {}) {
  const calls = mockApi({
    'GET /auth/me': aUser(),
    'GET /resumes': [],
    'GET /projects': [],
    'GET /interviews': [],
    ...routes,
  })
  return { calls, ...renderApp('/projects') }
}

const pdf = (size = 10) => new File([new Uint8Array(size)], 'asha.pdf', { type: 'application/pdf' })
const section = (name: string) => screen.findByRole('region', { name })
const pollOnce = () => act(() => vi.advanceTimersByTimeAsync(2100))

describe('resume upload', () => {
  it('uploads a PDF, follows it until it is read, then loads its projects', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let status: 'parsing' | 'parsed' | null = null
    const { user, calls } = open({
      'GET /resumes': () => (status ? [aResume({ status })] : []),
      'POST /resumes': () => {
        status = 'parsing'
        return aResume({ status })
      },
    })
    await user.upload(await screen.findByLabelText('Upload a PDF resume'), pdf())
    expect(await screen.findByText(/Reading projects and claims/)).toBeInTheDocument()
    const [upload] = callsTo(calls, 'POST /resumes')
    expect((upload?.body as FormData).get('file')).toBeInstanceOf(File)

    const before = callsTo(calls, 'GET /projects').length
    status = 'parsed'
    await pollOnce()
    expect(screen.getByText('Read. Skills mentioned: Python')).toBeInTheDocument()
    await waitFor(() => expect(callsTo(calls, 'GET /projects')).toHaveLength(before + 1))
  })

  it('rejects a file that is too large or not a PDF without uploading it', async () => {
    const { user, calls } = open()
    const input = await screen.findByLabelText('Upload a PDF resume')
    await user.upload(input, pdf(6 * 1024 * 1024))
    expect(screen.getByRole('alert')).toHaveTextContent('That file is 6.0 MB. The limit is 5 MB.')

    const anything = screen.getByLabelText('Upload a PDF resume')
    anything.removeAttribute('accept') // a file can still be dropped on the input
    await user.upload(anything, new File(['x'], 'asha.docx', { type: 'application/msword' }))
    expect(screen.getByRole('alert')).toHaveTextContent('That file is not a PDF.')
    expect(callsTo(calls, 'POST /resumes')).toHaveLength(0)
  })

  it('shows why a resume could not be read', async () => {
    open({ 'GET /resumes': [aResume({ status: 'failed', error: 'The PDF has no text.' })] })
    expect(await screen.findByRole('alert')).toHaveTextContent('The PDF has no text.')
  })
})

describe('projects', () => {
  it('adds a project from a URL alone, named after the repository', async () => {
    const { user, calls } = open({ 'POST /projects': aProject() })
    await user.type(
      await screen.findByLabelText('Add a project by GitHub URL'),
      'https://github.com/asha/queue.git',
    )
    await user.click(screen.getByRole('button', { name: 'Add project' }))
    await waitFor(() => expect(callsTo(calls, 'POST /projects')).toHaveLength(1))
    expect(callsTo(calls, 'POST /projects')[0]?.body).toEqual({
      name: 'queue',
      description: '',
      repo_url: 'https://github.com/asha/queue.git',
    })
  })

  it('shows which claims the code supports, with a link to the lines', async () => {
    const evidence = [{ path: 'worker/retry.py', start_line: 10, end_line: 24 }]
    open({
      'GET /projects': [
        aProject({
          claims: [
            { id: 'c1', text: 'Built retries', kind: 'feature', status: 'supported', evidence },
            { id: 'c2', text: 'Cut latency 40%', kind: 'metric', status: 'unverified', evidence: [] },
          ],
        }),
      ],
    })
    const supported = (await screen.findByText('Built retries')).closest('li')
    const unverified = screen.getByText('Cut latency 40%').closest('li')
    expect(supported).toHaveTextContent('Supported by code')
    expect(within(supported as HTMLElement).getByRole('link')).toHaveTextContent(
      'worker/retry.py:10-24',
    )
    expect(unverified).toHaveTextContent('Unverified')
  })

  it('starts an analysis and follows its stages to the result', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let repo = aRepo({ status: 'pending', commit_sha: null, summary: null, stats: {} })
    const { user } = open({
      'GET /projects': () => [aProject({ repo })],
      'POST /repos/repo-1/analyze': () => (repo = { ...repo, status: 'queued' }),
    })
    await user.click(await screen.findByRole('button', { name: 'Start analysis' }))
    expect(await screen.findByText(/Waiting for an analysis slot/)).toBeInTheDocument()

    repo = { ...repo, status: 'running', stage: 'Parsing code' }
    await pollOnce()
    expect(screen.getByText(/Parsing code/)).toBeInTheDocument()

    repo = aRepo()
    await pollOnce()
    expect(screen.getByText('A job queue with retries.')).toBeInTheDocument()
    expect(screen.getByText('Files parsed').nextSibling).toHaveTextContent('42')
    expect(screen.getByText('Authored share').nextSibling).toHaveTextContent('83%')
  })

  it('shows why an analysis failed and runs it again on request', async () => {
    const { user, calls } = open({
      'GET /projects': [aProject({ repo: aRepo({ status: 'failed', error: 'Repo is private.' }) })],
      'POST /repos/repo-1/analyze': aRepo({ status: 'queued' }),
    })
    expect(await screen.findByRole('alert')).toHaveTextContent('Repo is private.')
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(callsTo(calls, 'POST /repos/repo-1/analyze')).toHaveLength(1)
  })

  it('links a repository and confirms a project that came from a resume', async () => {
    let project = aProject({ repo: null, confirmed: false })
    const { user, calls } = open({
      'GET /projects': () => [project],
      'POST /projects/project-1/repo': () => {
        project = { ...project, repo: aRepo({ status: 'pending' }) }
        return project.repo
      },
      'PATCH /projects/project-1': () => (project = { ...project, confirmed: true }),
    })
    await user.type(
      await screen.findByLabelText('Repository for Job queue'),
      'https://github.com/asha/queue',
    )
    await user.click(screen.getByRole('button', { name: 'Link repository' }))
    expect(await screen.findByRole('button', { name: 'Change repository' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Confirm this is my project' }))
    expect(await screen.findByText('Confirmed by you')).toBeInTheDocument()
    expect(callsTo(calls, 'PATCH /projects/project-1')[0]?.body).toEqual({ confirmed: true })
  })

  it('says that observations about a repository never affect a score', async () => {
    const signals = [{ kind: 'history', title: 'One large first commit', explanation: '90%.' }]
    const { user } = open({ 'GET /projects': [aProject({ repo: aRepo({ signals }) })] })
    await user.click(await screen.findByText(/Observations about this repository/))
    expect(screen.getByText('One large first commit')).toBeInTheDocument()
    expect(screen.getByText(/They never affect a score/)).toBeInTheDocument()
  })
})

describe('commit emails', () => {
  it('explains what they are for, and adds and removes them', async () => {
    const { user, calls } = open({
      'GET /auth/me': aUser({ git_emails: ['old@example.com'] }),
      'PATCH /auth/me': ({ body }: { body: { git_emails: string[] } }) => aUser(body),
    })
    const emails = await section('Your commit emails')
    expect(emails).toHaveTextContent('Used to find which code you wrote')
    expect(emails).toHaveTextContent('Never scored')

    await user.type(screen.getByLabelText('Add an email'), 'Work@Example.com')
    await user.click(screen.getByRole('button', { name: 'Add email' }))
    expect(await screen.findByText('work@example.com')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Remove old@example.com' }))
    await waitFor(() => expect(screen.queryByText('old@example.com')).not.toBeInTheDocument())
    expect(callsTo(calls, 'PATCH /auth/me').map(({ body }) => body)).toEqual([
      { git_emails: ['old@example.com', 'work@example.com'] },
      { git_emails: ['work@example.com'] },
    ])
  })
})

describe('starting an interview', () => {
  it('is offered only for analysed and confirmed projects', async () => {
    open({
      'GET /projects': [
        aProject({ id: 'p1', name: 'Ready' }),
        aProject({ id: 'p2', name: 'Not mine yet', confirmed: false }),
        aProject({ id: 'p3', name: 'Unread', repo: aRepo({ status: 'pending' }) }),
      ],
    })
    const start = within(await section('Start an interview'))
    expect(await start.findByRole('checkbox', { name: /Ready/ })).toBeEnabled()
    expect(start.getByRole('checkbox', { name: /Not mine yet/ })).toBeDisabled()
    expect(start.queryByText('Unread')).not.toBeInTheDocument()
  })

  it('picks the project already when there is only one', async () => {
    open({ 'GET /projects': [aProject()] })
    const start = within(await section('Start an interview'))
    expect(await start.findByRole('checkbox', { name: 'Job queue' })).toBeChecked()
  })

  it('creates the interview as chosen and opens it', async () => {
    const created = anInterview({ status: 'created', mode: 'practice' })
    const { user, calls } = open({
      'GET /projects': [aProject(), aProject({ id: 'project-2', name: 'Parser' })],
      'POST /interviews': created,
      'GET /interviews/interview-1': { ...created, turns: [] },
    })
    await user.click(await screen.findByRole('button', { name: 'Set up interview' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Choose at least one project.')

    await user.click(screen.getByRole('checkbox', { name: 'Job queue' }))
    await user.click(screen.getByRole('radio', { name: /Practice/ }))
    await user.selectOptions(screen.getByLabelText('Time limit'), '15 minutes')
    await user.click(screen.getByRole('button', { name: 'Set up interview' }))

    expect(await screen.findByRole('button', { name: 'Begin' })).toBeInTheDocument()
    expect(callsTo(calls, 'POST /interviews')[0]?.body).toEqual({
      project_ids: ['project-1'],
      mode: 'practice',
      time_limit_s: 900,
    })
  })
})

describe('past interviews and data', () => {
  it('links each interview to where it continues', async () => {
    open({
      'GET /interviews': [
        anInterview({ id: 'a', status: 'active' }),
        anInterview({ id: 'b', status: 'done' }),
      ],
    })
    expect(await screen.findByRole('link', { name: /Continue/ })).toHaveAttribute(
      'href',
      '/interviews/a',
    )
    expect(screen.getByRole('link', { name: /Read the report/ })).toHaveAttribute(
      'href',
      '/interviews/b/report',
    )
  })

  it('deletes data only after a confirmation in the page', async () => {
    const { user, calls } = open({ 'DELETE /me/data': noContent })
    const trigger = await screen.findByRole('button', { name: 'Delete my data' })
    await user.click(trigger)
    await user.keyboard('{Escape}')
    expect(screen.getByRole('button', { name: 'Delete my data' })).toHaveFocus()
    expect(callsTo(calls, 'DELETE /me/data')).toHaveLength(0)

    await user.click(screen.getByRole('button', { name: 'Delete my data' }))
    await user.click(screen.getByRole('button', { name: 'Delete everything' }))
    expect(await screen.findByText('Your data has been deleted.')).toBeInTheDocument()
  })

  it('keeps the confirmation open and says why when deleting fails', async () => {
    const { user } = open({ 'DELETE /me/data': failure(500, 'Could not delete') })
    await user.click(await screen.findByRole('button', { name: 'Delete my data' }))
    await user.click(screen.getByRole('button', { name: 'Delete everything' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not delete')
    expect(screen.queryByText('Your data has been deleted.')).not.toBeInTheDocument()
  })

  it('lets each list be loaded again after an error', async () => {
    let broken = true
    const { user } = open({
      'GET /projects': () => (broken ? failure(500, 'Boom') : [aProject()]),
    })
    const projects = within(await section('Projects'))
    broken = false
    await user.click(await projects.findByRole('button', { name: 'Try again' }))
    expect(await projects.findByRole('heading', { name: 'Job queue' })).toBeInTheDocument()
  })
})
