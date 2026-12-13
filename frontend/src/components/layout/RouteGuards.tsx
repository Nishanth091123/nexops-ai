import type { ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router'
import { useAuth } from '../../lib/auth'
import { homeFor } from '../../lib/routes'
import { Spinner } from '../ui/States'

function FullPageSpinner() {
  return (
    <div className="flex min-h-screen items-center justify-center">
      <Spinner className="size-6" />
    </div>
  )
}

/** Waits for the session restore, then sends signed-out visitors to /login and remembers where they were going. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { user, ready } = useAuth()
  const location = useLocation()
  if (!ready) return <FullPageSpinner />
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  return children
}

/** The API enforces permissions too; this only keeps people away from screens they cannot use. */
export function RequirePermission({ permission, children }: { permission: string; children: ReactNode }) {
  const { user, can } = useAuth()
  if (!user) return null
  if (!can(permission)) return <Navigate to={homeFor(user.permissions)} replace />
  return children
}

export function PublicOnly({ children }: { children: ReactNode }) {
  const { ready } = useAuth()
  return ready ? children : <FullPageSpinner />
}

export function Home() {
  const { user } = useAuth()
  return <Navigate to={user ? homeFor(user.permissions) : '/login'} replace />
}
