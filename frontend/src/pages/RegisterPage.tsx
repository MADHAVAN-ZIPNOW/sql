import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation } from '@tanstack/react-query'
import { MailCheck } from 'lucide-react'
import { useForm } from 'react-hook-form'
import { Link } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { register as registerApi } from '@/features/auth/api'
import { AuthLayout, Field } from '@/features/auth/AuthLayout'
import { registerSchema, type RegisterInput } from '@/features/auth/schemas'
import { ApiError } from '@/lib/api'

export default function RegisterPage() {
  const m = useMutation({ mutationFn: registerApi })
  const { register, handleSubmit, formState: { errors } } = useForm<RegisterInput>({ resolver: zodResolver(registerSchema) })

  if (m.isSuccess)
    return (
      <AuthLayout title="Check your email" subtitle="We sent you a verification link. Verify your address, then sign in.">
        <div className="flex items-center gap-3 rounded-lg border p-4 text-sm"><MailCheck className="h-5 w-5 text-success" />Account created.</div>
        <Button asChild variant="outline" className="mt-4 w-full"><Link to="/login">Back to sign in</Link></Button>
      </AuthLayout>
    )

  return (
    <AuthLayout title="Create your account" subtitle="Start asking your databases questions in plain English.">
      <form onSubmit={handleSubmit((v) => m.mutate(v))} noValidate className="space-y-4">
        <Field label="Full name" id="full_name" error={errors.full_name?.message}>
          <Input id="full_name" autoComplete="name" aria-invalid={!!errors.full_name} {...register('full_name')} />
        </Field>
        <Field label="Email" id="email" error={errors.email?.message}>
          <Input id="email" type="email" autoComplete="email" aria-invalid={!!errors.email} {...register('email')} />
        </Field>
        <Field label="Organization (optional)" id="organization_name" error={errors.organization_name?.message}>
          <Input id="organization_name" {...register('organization_name')} />
        </Field>
        <Field label="Password" id="password" error={errors.password?.message}>
          <Input id="password" type="password" autoComplete="new-password" aria-invalid={!!errors.password} {...register('password')} />
        </Field>
        {m.error && <p role="alert" className="text-sm text-destructive">{m.error instanceof ApiError ? m.error.message : 'Registration failed. Please try again.'}</p>}
        <Button type="submit" className="w-full" loading={m.isPending}>Create account</Button>
        <p className="text-center text-sm text-muted-foreground">Already registered? <Link to="/login" className="text-foreground hover:underline">Sign in</Link></p>
      </form>
    </AuthLayout>
  )
}
