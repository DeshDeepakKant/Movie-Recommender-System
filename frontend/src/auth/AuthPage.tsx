import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useLocation } from 'react-router'
import { publicApi } from '../api/client'
import { startSession } from '../api/session'
import { Button } from '../components/Button'
import { CodeRefList } from '../components/CodeRef'
import { ErrorText, Notice } from '../components/Feedback'
import { Field } from '../components/Field'
import type { LoginState } from './guards'

const MIN_PASSWORD = 10
const MAX_PASSWORD = 128

const COPY = {
  login: {
    title: 'Sign in',
    submit: 'Sign in',
    other: 'New here?',
    otherLink: 'Create an account',
    otherPath: '/register',
  },
  register: {
    title: 'Create an account',
    submit: 'Create account',
    other: 'Already have an account?',
    otherLink: 'Sign in',
    otherPath: '/login',
  },
}

export function AuthPage({ mode }: { mode: keyof typeof COPY }) {
  const copy = COPY[mode]
  const { expired, from } = (useLocation().state ?? {}) as LoginState
  return (
    <div className="grid gap-x-16 gap-y-12 pt-10 md:grid-cols-[minmax(0,7fr)_minmax(0,5fr)] md:pt-16">
      <title>{`${copy.title} · AI Interviewer`}</title>
      <section className="order-2 md:order-1" aria-labelledby="pitch">
        <h2 id="pitch" className="font-serif text-3xl leading-tight md:text-5xl md:leading-[1.1]">
          An interview about the code you wrote.
        </h2>
        <p className="mt-5 max-w-prose text-lg text-muted">
          It reads your repositories, asks about specific lines, and writes a report with the
          evidence for every score. The AI recommends. A person decides.
        </p>
        <figure className="mt-10 max-w-prose border-t border-rule pt-5">
          <figcaption className="text-sm text-muted">What a question looks like</figcaption>
          <p className="mt-2 mb-4 font-serif text-xl leading-snug">
            This worker marks a job done before it deletes the checkout. What happens if the
            process dies between the two?
          </p>
          <CodeRefList
            label="Code this example question is about"
            values={[
              { path: 'worker/jobs/analyse.py', start_line: 88, end_line: 121 },
              { path: 'worker/cleanup.py', start_line: 14, end_line: 30 },
            ]}
          />
        </figure>
      </section>

      <section className="order-1 md:order-2" aria-labelledby="auth-title">
        <h1 id="auth-title" className="font-serif text-2xl">
          {copy.title}
        </h1>
        {expired && (
          <Notice className="mt-4">
            <p role="status">Your session has ended. Sign in to carry on where you left off.</p>
          </Notice>
        )}
        <AuthForm key={mode} mode={mode} />
        <p className="mt-6 text-muted">
          {copy.other}{' '}
          <Link
            to={copy.otherPath}
            state={{ from }}
            className="text-pen underline underline-offset-4 hover:text-pen-strong"
          >
            {copy.otherLink}
          </Link>
        </p>
      </section>
    </div>
  )
}

function AuthForm({ mode }: { mode: keyof typeof COPY }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [passwordError, setPasswordError] = useState<string | null>(null)
  const registering = mode === 'register'

  // On success the session becomes active and the SignedOutOnly guard moves on from this page
  const submit = useMutation({
    mutationFn: async () => {
      const body = { email: email.trim(), password }
      if (registering) await publicApi('post', '/api/v1/auth/register', { body })
      startSession(await publicApi('post', '/api/v1/auth/login', { body }))
    },
  })

  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    const tooShort = registering && password.length < MIN_PASSWORD
    setPasswordError(tooShort ? `Use at least ${MIN_PASSWORD} characters.` : null)
    if (!tooShort) submit.mutate()
  }

  return (
    <form onSubmit={onSubmit} className="mt-5 space-y-4">
      <Field
        label="Email"
        type="email"
        name="email"
        autoComplete="email"
        required
        value={email}
        onChange={(event) => setEmail(event.target.value)}
      />
      <Field
        label="Password"
        type="password"
        name="password"
        autoComplete={registering ? 'new-password' : 'current-password'}
        required
        maxLength={MAX_PASSWORD}
        hint={registering ? `${MIN_PASSWORD} to ${MAX_PASSWORD} characters` : undefined}
        error={passwordError}
        value={password}
        onChange={(event) => setPassword(event.target.value)}
      />
      <ErrorText error={submit.error} />
      <Button type="submit" variant="primary" className="w-full" busy={submit.isPending}>
        {COPY[mode].submit}
      </Button>
    </form>
  )
}
