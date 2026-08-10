import { Navigate, Outlet, useLocation } from 'react-router'
import type { User } from '../api/types'
import { Loading, LoadError } from '../components/Feedback'
import { homeFor, useSession } from './useSession'

/** Where to go after signing in. Kept in history state, so a link cannot set it. */
export interface LoginState {
  from?: string
  expired?: boolean
}

export function RequireSession() {
  const session = useSession()
  const location = useLocation()
  if (session.status === 'loading') return <Loading>Signing you in</Loading>
  if (session.status === 'error') return <LoadError error={session.error} onRetry={session.retry} />
  if (session.status !== 'signed-in') {
    // After a deliberate sign-out the next person should start at their own home page
    const state: LoginState =
      session.status === 'signed-out'
        ? {}
        : { from: location.pathname + location.search, expired: session.status === 'expired' }
    return <Navigate to="/login" replace state={state} />
  }
  return <Outlet context={session.user} />
}

/** Sends people whose role does not fit to their own home page. The API enforces roles too. */
export function RequireRole({ allow }: { allow: (user: User) => boolean }) {
  const session = useSession()
  if (session.status !== 'signed-in') return null // RequireSession, the parent, handles this
  if (!allow(session.user)) return <Navigate to={homeFor(session.user)} replace />
  return <Outlet context={session.user} />
}

export function SignedOutOnly() {
  const session = useSession()
  const location = useLocation()
  if (session.status === 'loading') return <Loading>Signing you in</Loading>
  if (session.status === 'signed-in') {
    const { from } = (location.state ?? {}) as LoginState
    return <Navigate to={from ?? homeFor(session.user)} replace />
  }
  return <Outlet />
}
