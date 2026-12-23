import { zodResolver } from '@hookform/resolvers/zod'
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { AuthLayout, Field } from '@/features/auth/AuthLayout'
import { useAuth } from '@/features/auth/AuthContext'
import { loginSchema, type LoginInput } from '@/features/auth/schemas'
import { ApiError } from '@/lib/api'

export default function LoginPage() {
  const { signIn, status } = useAuth()
  const nav = useNavigate()
  const from = (useLocation().state as { from?: string } | null)?.from ?? '/'
  const [formError, setFormError] = useState<string | null>(null)
  const [needsMfa, setNeedsMfa] = useState(false)
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<LoginInput>({ resolver: zodResolver(loginSchema) })

  if (status === 'authenticated') return <Navigate to="/" replace />

  const onSubmit = handleSubmit(async (values) => {
    setFormError(null)
    try {
      await signIn(values)
      nav(from, { replace: true })
    } catch (e) {
      if (e instanceof ApiError && e.details?.mfa_required) {
        setNeedsMfa(true)
        setFormError(values.mfa_code ? 'Invalid authentication code' : null)
      } else setFormError(e instanceof ApiError ? e.message : 'Unable to sign in. Please try again.')
    }
  })

  return (
    <AuthLayout title="Sign in" subtitle="Welcome back. Enter your details to continue.">
      <form onSubmit={onSubmit} noValidate className="space-y-4">
        <Field label="Email" id="email" error={errors.email?.message}>
          <Input id="email" type="email" autoComplete="email" aria-invalid={!!errors.email} {...register('email')} />
        </Field>
        <Field label="Password" id="password" error={errors.password?.message}>
          <Input id="password" type="password" autoComplete="current-password" aria-invalid={!!errors.password} {...register('password')} />
        </Field>
        {needsMfa && (
          <Field label="Authentication code" id="mfa_code">
            <Input id="mfa_code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} autoFocus {...register('mfa_code')} />
          </Field>
        )}
        {formError && <p role="alert" className="text-sm text-destructive">{formError}</p>}
        <Button type="submit" className="w-full" loading={isSubmitting}>Sign in</Button>
        <div className="flex justify-between text-sm text-muted-foreground">
          <Link to="/forgot-password" className="hover:text-foreground">Forgot password?</Link>
          <Link to="/register" className="hover:text-foreground">Create account</Link>
        </div>
      </form>
    </AuthLayout>
  )
}
