import { useMutation } from '@tanstack/react-query'
import { useEffect } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/features/auth/AuthContext'
import { AuthLayout } from '@/features/auth/AuthLayout'
import { acceptInvite } from '@/features/organizations/api'
import { ApiError } from '@/lib/api'

export default function AcceptInvitePage() {
  const token = useSearchParams()[0].get('token') ?? ''
  const { reload } = useAuth()
  const { mutate, isIdle, isError, isSuccess, error, data } = useMutation({ mutationFn: () => acceptInvite(token), onSuccess: () => reload() })
  // Invitation tokens are single-use: accept exactly once (isIdle guards against StrictMode double-invocation).
  useEffect(() => { if (token && isIdle) mutate() }, [token, isIdle, mutate])
  return (
    <AuthLayout title="Organization invitation">
      {!token ? <p role="alert" className="text-sm text-destructive">This invitation link is invalid.</p>
        : isError ? <p role="alert" className="text-sm text-destructive">{error instanceof ApiError ? error.message : 'Could not accept invitation'}. Make sure you are signed in with the invited email address.</p>
        : isSuccess ? <p role="status" className="text-sm">You joined {data.name}.</p>
        : <p className="text-sm text-muted-foreground">Accepting invitation…</p>}
      <Button asChild className="mt-4 w-full"><Link to="/">Go to dashboard</Link></Button>
    </AuthLayout>
  )
}
