import { describe, expect, it } from 'vitest'
import { githubUrl, parseCodeRef } from './codeRef'

describe('parseCodeRef', () => {
  it('reads a path and line range', () => {
    expect(parseCodeRef('a/b.py:3-9')).toEqual({ path: 'a/b.py', start_line: 3, end_line: 9 })
    expect(parseCodeRef('a/b.py:3')).toEqual({ path: 'a/b.py', start_line: 3, end_line: 3 })
  })

  it('returns null for anything else', () => {
    expect(parseCodeRef('somewhere in b.py')).toBeNull()
    expect(parseCodeRef('')).toBeNull()
  })
})

describe('githubUrl', () => {
  const lines = { path: 'src/a b#.py', start_line: 3, end_line: 9 }

  it('links to the lines at the analysed commit', () => {
    const repo = { url: 'https://github.com/asha/queue.git', commit_sha: 'abc123' }
    expect(githubUrl(repo, lines)).toBe(
      'https://github.com/asha/queue/blob/abc123/src/a%20b%23.py#L3-L9',
    )
  })

  it.each([
    'javascript:alert(1)//github.com/a/b',
    'https://github.com.evil.example/a/b',
    'https://github.com/a/b/../../c',
    'http://github.com/a/b',
  ])('gives no link for %s', (url) => {
    expect(githubUrl({ url, commit_sha: 'abc123' }, lines)).toBeNull()
  })

  it('gives no link before the code was analysed', () => {
    expect(githubUrl({ url: 'https://github.com/a/b', commit_sha: null }, lines)).toBeNull()
  })
})
