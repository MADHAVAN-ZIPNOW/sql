import { useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { verifyEmail } from '@/features/auth/api'
import { AuthLayout } from '@/features/auth/AuthLayout'
import { ApiError } from '@/lib/api'

export default function VerifyEmailPage() {
  const token = useSearchParams()[0].get('token') ?? ''
  // Verification tokens are single-use: never retry or refetch automatically.
  const q = useQuery({ queryKey: ['verify-email', token], queryFn: () => verifyEmail(token), enabled: !!token, retry: false, staleTime: Infinity, refetchOnWindowFocus: false })
  return (
    <AuthLayout title="Email verification">
      {!token || q.isError ? (
        <p role="alert" className="text-sm text-destructive">{q.error instanceof ApiError ? q.error.message : 'This verification link is invalid.'}</p>
      ) : q.isSuccess ? (
        <p role="status" className="text-sm">Your email is verified.</p>
      ) : <p className="text-sm text-muted-foreground">Verifying…</p>}
      <Button asChild className="mt-4 w-full"><Link to="/login">Go to sign in</Link></Button>
    </AuthLayout>
  )
}
