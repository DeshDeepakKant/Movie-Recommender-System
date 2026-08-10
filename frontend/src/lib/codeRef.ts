import type { CodeRef, Repo } from '../api/types'

export const formatCodeRef = ({ path, start_line, end_line }: CodeRef) =>
  `${path}:${start_line}-${end_line}`

/** Reads "path:start-end" as stored on a score. Returns null if it has another shape. */
export function parseCodeRef(text: string): CodeRef | null {
  const match = /^(.+):(\d+)(?:-(\d+))?$/.exec(text)
  if (!match?.[1] || !match[2]) return null
  const start_line = Number(match[2])
  return { path: match[1], start_line, end_line: match[3] ? Number(match[3]) : start_line }
}

/**
 * Link to these exact lines on GitHub, at the commit that was analysed. The URL came from a
 * user, so anything that is not a plain https://github.com address gives no link.
 */
export function githubUrl(
  repo: Pick<Repo, 'url' | 'commit_sha'> | null | undefined,
  { path, start_line, end_line }: CodeRef,
): string | null {
  const match = /^https:\/\/github\.com\/([\w.-]+)\/([\w.-]+?)(?:\.git)?\/?$/.exec(repo?.url ?? '')
  if (!match || !repo?.commit_sha) return null
  const file = path.split('/').map(encodeURIComponent).join('/')
  return `https://github.com/${match[1]}/${match[2]}/blob/${encodeURIComponent(repo.commit_sha)}/${file}#L${start_line}-L${end_line}`
}
