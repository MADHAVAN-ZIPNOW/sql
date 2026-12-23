import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation } from '@tanstack/react-query'
import { useForm } from 'react-hook-form'
import { Link } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { forgotPassword } from '@/features/auth/api'
import { AuthLayout, Field } from '@/features/auth/AuthLayout'
import { forgotSchema } from '@/features/auth/schemas'
import { ApiError } from '@/lib/api'

export default function ForgotPasswordPage() {
  const m = useMutation({ mutationFn: forgotPassword })
  const { register, handleSubmit, formState: { errors } } = useForm<{ email: string }>({ resolver: zodResolver(forgotSchema) })
  return (
    <AuthLayout title="Forgot password" subtitle="We'll email you a link to reset it.">
      {m.isSuccess ? (
        <p role="status" className="rounded-lg border p-4 text-sm">If an account exists for that email, a reset link has been sent.</p>
      ) : (
        <form onSubmit={handleSubmit((v) => m.mutate(v.email))} noValidate className="space-y-4">
          <Field label="Email" id="email" error={errors.email?.message}>
            <Input id="email" type="email" autoComplete="email" aria-invalid={!!errors.email} {...register('email')} />
          </Field>
          {m.error && <p role="alert" className="text-sm text-destructive">{m.error instanceof ApiError ? m.error.message : 'Request failed'}</p>}
          <Button type="submit" className="w-full" loading={m.isPending}>Send reset link</Button>
        </form>
      )}
      <Link to="/login" className="mt-4 block text-center text-sm text-muted-foreground hover:text-foreground">Back to sign in</Link>
    </AuthLayout>
  )
}
