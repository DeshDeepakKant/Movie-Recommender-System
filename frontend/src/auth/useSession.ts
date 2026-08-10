import { useQuery } from '@tanstack/react-query'
import { useEffect, useSyncExternalStore } from 'react'
import { meQuery } from '../api/queries'
import { getSessionState, rememberUser, subscribe } from '../api/session'
import type { User } from '../api/types'

export type Session =
  | { status: 'none' | 'signed-out' | 'expired' }
  | { status: 'loading' }
  | { status: 'error'; error: Error; retry: () => void }
  | { status: 'signed-in'; user: User }

export function useSession(): Session {
  const state = useSyncExternalStore(subscribe, getSessionState)
  const me = useQuery({ ...meQuery, enabled: state === 'active' })
  const userId = me.data?.id

  useEffect(() => {
    if (state === 'active' && userId) rememberUser(userId)
  }, [state, userId])

  if (state !== 'active') return { status: state }
  if (me.data) return { status: 'signed-in', user: me.data }
  if (me.error) return { status: 'error', error: me.error, retry: () => void me.refetch() }
  return { status: 'loading' }
}

/** Reviewers and admins work from the review list, candidates from their own projects. */
export const isReviewer = (user: User) => user.role === 'reviewer' || user.role === 'admin'
export const isCandidate = (user: User) => user.role === 'candidate' || user.role === 'admin'
export const homeFor = (user: User) => (isReviewer(user) ? '/review' : '/projects')
