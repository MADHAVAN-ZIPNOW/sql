import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { Skeleton } from '@/components/ui/misc'
import { useAuth } from '@/features/auth/AuthContext'

export function ProtectedRoute() {
  const { status } = useAuth()
  const loc = useLocation()
  if (status === 'loading')
    return <div className="space-y-3 p-8" aria-busy="true" aria-label="Loading"><Skeleton className="h-8 w-64" /><Skeleton className="h-32 w-full" /></div>
  if (status === 'anonymous') return <Navigate to="/login" replace state={{ from: loc.pathname }} />
  return <Outlet />
}
