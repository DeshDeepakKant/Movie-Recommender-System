import { useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { Link, Navigate, Route, Routes, useOutletContext } from 'react-router'
import { getSessionState, onUserSwitched, subscribe } from './api/session'
import type { User } from './api/types'
import { AuthPage } from './auth/AuthPage'
import { RequireRole, RequireSession, SignedOutOnly } from './auth/guards'
import { homeFor, isCandidate, isReviewer } from './auth/useSession'
import { CandidateHome } from './candidate/CandidateHome'
import { Layout } from './components/Layout'
import { PageHeader } from './components/Section'
import { InterviewPage } from './interview/InterviewPage'
import { ReportPage } from './report/ReportPage'
import { ReviewPage } from './review/ReviewPage'

export function App() {
  useClearCacheBetweenUsers()
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route element={<SignedOutOnly />}>
          <Route path="login" element={<AuthPage mode="login" />} />
          <Route path="register" element={<AuthPage mode="register" />} />
        </Route>
        <Route element={<RequireSession />}>
          <Route index element={<Home />} />
          <Route element={<RequireRole allow={isCandidate} />}>
            <Route path="projects" element={<CandidateHome />} />
            <Route path="interviews/:interviewId" element={<InterviewPage />} />
          </Route>
          <Route path="interviews/:interviewId/report" element={<ReportPage />} />
          <Route element={<RequireRole allow={isReviewer} />}>
            <Route path="review" element={<ReviewPage />} />
          </Route>
        </Route>
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  )
}

function Home() {
  return <Navigate to={homeFor(useOutletContext<User>())} replace />
}

function NotFound() {
  return (
    <PageHeader title="There is no page here">
      <p className="mt-3 text-muted">
        Check the address, or{' '}
        <Link to="/" className="text-pen underline underline-offset-4">
          go to the start page
        </Link>
        .
      </p>
    </PageHeader>
  )
}

/** One person's data must not stay in memory for the next one on the same browser. */
function useClearCacheBetweenUsers() {
  const queryClient = useQueryClient()
  useEffect(() => {
    const stopWatchingSession = subscribe(() => {
      if (getSessionState() === 'active') return
      queryClient.removeQueries({ predicate: ({ queryKey }) => queryKey[0] !== 'config' })
    })
    const stopWatchingUser = onUserSwitched(() => void queryClient.resetQueries())
    return () => {
      stopWatchingSession()
      stopWatchingUser()
    }
  }, [queryClient])
}
