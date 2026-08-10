import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useOutletContext } from 'react-router'
import { api } from '../api/client'
import { meQuery } from '../api/queries'
import type { User } from '../api/types'
import { Button } from '../components/Button'
import { ErrorText } from '../components/Feedback'
import { Field } from '../components/Field'

const MAX_EMAILS = 10

export function GitEmails() {
  const { git_emails: emails } = useOutletContext<User>()
  const queryClient = useQueryClient()
  const [draft, setDraft] = useState('')

  const save = useMutation({
    mutationFn: (git_emails: string[]) =>
      api('patch', '/api/v1/auth/me', { body: { git_emails } }),
    onSuccess: (user) => queryClient.setQueryData(meQuery.queryKey, user),
  })

  const add = (event: FormEvent) => {
    event.preventDefault()
    const email = draft.trim().toLowerCase()
    if (!email || save.isPending) return
    save.mutate([...emails, email], { onSuccess: () => setDraft('') })
  }

  return (
    <div className="max-w-prose">
      {emails.length === 0 ? (
        <p className="text-muted">
          None yet. Without one, the analysis cannot tell your code from other people’s.
        </p>
      ) : (
        <ul className="divide-y divide-rule border-y border-rule" aria-label="Commit emails">
          {emails.map((email) => (
            <li key={email} className="flex items-baseline justify-between gap-4 py-2">
              <span className="min-w-0">{email}</span>
              <button
                type="button"
                className="cursor-pointer text-sm text-pen underline underline-offset-4"
                aria-label={`Remove ${email}`}
                onClick={() => save.mutate(emails.filter((other) => other !== email))}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      {emails.length < MAX_EMAILS && (
        <form onSubmit={add} className="mt-4 flex flex-wrap items-end gap-3">
          <Field
            className="min-w-0 grow"
            label="Add an email"
            hint={
              <>
                <code className="font-mono">git config user.email</code> prints the one you use. Run
                an analysis again after changing this list.
              </>
            }
            type="email"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
          />
          <Button type="submit" busy={save.isPending}>
            Add email
          </Button>
        </form>
      )}
      <ErrorText error={save.error} />
    </div>
  )
}
