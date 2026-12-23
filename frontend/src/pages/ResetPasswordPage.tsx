import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation } from '@tanstack/react-query'
import { useForm } from 'react-hook-form'
import { Link, useSearchParams } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { resetPassword } from '@/features/auth/api'
import { AuthLayout, Field } from '@/features/auth/AuthLayout'
import { resetSchema } from '@/features/auth/schemas'
import { ApiError } from '@/lib/api'

export default function ResetPasswordPage() {
  const token = useSearchParams()[0].get('token') ?? ''
  const m = useMutation({ mutationFn: (pw: string) => resetPassword(token, pw) })
  const { register, handleSubmit, formState: { errors } } = useForm<{ password: string }>({ resolver: zodResolver(resetSchema) })
  if (!token) return <AuthLayout title="Invalid link" subtitle="This reset link is missing its token."><Link to="/forgot-password" className="text-sm underline">Request a new link</Link></AuthLayout>
  return (
    <AuthLayout title="Choose a new password">
      {m.isSuccess ? (
        <><p role="status" className="rounded-lg border p-4 text-sm">Password updated. You can now sign in.</p>
          <Button asChild className="mt-4 w-full"><Link to="/login">Sign in</Link></Button></>
      ) : (
        <form onSubmit={handleSubmit((v) => m.mutate(v.password))} noValidate className="space-y-4">
          <Field label="New password" id="password" error={errors.password?.message}>
            <Input id="password" type="password" autoComplete="new-password" aria-invalid={!!errors.password} {...register('password')} />
          </Field>
          {m.error && <p role="alert" className="text-sm text-destructive">{m.error instanceof ApiError ? m.error.message : 'Reset failed'}</p>}
          <Button type="submit" className="w-full" loading={m.isPending}>Update password</Button>
        </form>
      )}
    </AuthLayout>
  )
}
