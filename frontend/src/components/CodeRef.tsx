import { Fragment } from 'react'
import type { CodeRef as CodeRefType, Repo } from '../api/types'
import { formatCodeRef, githubUrl, parseCodeRef } from '../lib/codeRef'

type LinkedRepo = Pick<Repo, 'url' | 'commit_sha'> | null

/** `path:start-end`, the one way this app shows where something is in the code. */
export function CodeRef({ value, repo }: { value: CodeRefType; repo?: LinkedRepo }) {
  const folders = value.path.split('/')
  const file = folders.pop()
  const content = (
    <>
      {folders.map((folder, index) => (
        // A long path may break after a slash, never inside a name if it can be helped
        <Fragment key={index}>
          {folder}/<wbr />
        </Fragment>
      ))}
      {file}
      <span className="code-ref-lines">
        :{value.start_line}-{value.end_line}
      </span>
    </>
  )
  const href = githubUrl(repo, value)
  if (!href) return <code className="code-ref">{content}</code>
  return (
    <a className="code-ref" href={href} target="_blank" rel="noreferrer">
      {content}
      <span className="sr-only"> (opens GitHub in a new tab)</span>
    </a>
  )
}

/** A reference stored as text. Anything that does not parse is shown as it came. */
export function CodeRefText({ text }: { text: string }) {
  const value = parseCodeRef(text)
  return value ? <CodeRef value={value} /> : <code className="code-ref">{text}</code>
}

export function CodeRefList({
  values,
  repo,
  label,
}: {
  values: CodeRefType[]
  repo?: LinkedRepo
  label: string
}) {
  if (values.length === 0) return null
  return (
    <ul aria-label={label} className="listing">
      {values.map((value) => (
        <li key={formatCodeRef(value)}>
          <CodeRef value={value} repo={repo} />
        </li>
      ))}
    </ul>
  )
}
