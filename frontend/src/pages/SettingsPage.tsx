import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation } from '@tanstack/react-query'
import { useForm } from 'react-hook-form'
import { toast } from 'sonner'
import { z } from 'zod'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Card } from '@/components/ui/misc'
import { Field } from '@/features/auth/AuthLayout'
import { useAuth } from '@/features/auth/AuthContext'
import { updateOrg } from '@/features/organizations/api'
import { ApiError } from '@/lib/api'

const schema = z.object({ name: z.string().trim().min(2, 'Use at least 2 characters').max(200) })

export default function SettingsPage() {
  const { me, can, reload } = useAuth()
  const org = me?.organizations.find((o) => o.id === me.active_organization_id)
  const { register, handleSubmit, formState: { errors } } = useForm<z.infer<typeof schema>>({ resolver: zodResolver(schema), defaultValues: { name: org?.name ?? '' } })
  const m = useMutation({ mutationFn: (v: z.infer<typeof schema>) => updateOrg(org!.id, v.name),
    onSuccess: async () => { await reload(); toast.success('Organization updated') },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : 'Update failed') })
  if (!org) return null
  return (
    <div className="mx-auto max-w-xl space-y-4">
      <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
      <Card className="p-4">
        <form onSubmit={handleSubmit((v) => m.mutate(v))} noValidate className="space-y-3">
          <Field label="Organization name" id="org-name" error={errors.name?.message}>
            <Input id="org-name" disabled={!can('org:update')} {...register('name')} />
          </Field>
          {can('org:update') ? <Button type="submit" loading={m.isPending}>Save</Button> : <p className="text-xs text-muted-foreground">Only organization admins can change settings.</p>}
        </form>
      </Card>
    </div>
  )
}
