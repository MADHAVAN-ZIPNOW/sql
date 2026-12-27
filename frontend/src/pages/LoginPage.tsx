import { zodResolver } from '@hookform/resolvers/zod'
import { useEffect, useState } from 'react'
import { useForm } from 'react-hook-form'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { AuthLayout, Field } from '@/features/auth/AuthLayout'
import { fetchSignInOptions } from '@/features/auth/api'
import { useAuth } from '@/features/auth/AuthContext'
import { loginSchema, type LoginInput } from '@/features/auth/schemas'
import { ApiError } from '@/lib/api'

export default function LoginPage() {
  const { signIn, status } = useAuth()
  const nav = useNavigate()
  const from = (useLocation().state as { from?: string } | null)?.from ?? '/'
  const [formError, setFormError] = useState<string | null>(null)
  const [needsMfa, setNeedsMfa] = useState(false)
  const [options, setOptions] = useState<{ microsoft: boolean; password: boolean } | null>(null)
  useEffect(() => { fetchSignInOptions().then(setOptions).catch(() => setOptions({ microsoft: false, password: true })) }, [])
  const ssoError = new URLSearchParams(useLocation().search).get('error')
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

  const microsoft = options?.microsoft && (
    <div className="space-y-3">
      {ssoError && <p role="alert" className="text-sm text-destructive">{ssoError === 'denied' ? 'This account is not allowed to use this app.' : 'Sign-in did not finish. Please try again.'}</p>}
      <Button asChild className="w-full"><a href="/api/v1/auth/microsoft/login">Sign in with Microsoft</a></Button>
    </div>
  )

  if (options && !options.password) {
    return <AuthLayout title="Sign in" subtitle="Use your work account to continue.">{microsoft}</AuthLayout>
  }

  return (
    <AuthLayout title="Sign in" subtitle="Welcome back. Enter your details to continue.">
      {microsoft && <div className="mb-4">{microsoft}</div>}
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
