import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Trash2, UserPlus } from 'lucide-react'
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { toast } from 'sonner'
import { z } from 'zod'
import { ErrorState } from '@/components/shared/states'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Card, Skeleton } from '@/components/ui/misc'
import { Select } from '@/components/ui/select'
import { useAuth } from '@/features/auth/AuthContext'
import { changeRole, invite, listInvitations, listMembers, removeMember, revokeInvitation, ROLES, type Member, type Role } from '@/features/organizations/api'
import { ApiError } from '@/lib/api'

const inviteSchema = z.object({ email: z.string().min(1, 'Email is required').email('Enter a valid email'), role: z.enum(ROLES) })
const label = (r: string) => r.replace('_', ' ')
const errMsg = (e: unknown) => (e instanceof ApiError ? e.message : 'Something went wrong')

export default function TeamPage() {
  const { me, can } = useAuth()
  const org = me?.active_organization_id ?? ''
  const qc = useQueryClient()
  const [removing, setRemoving] = useState<Member | null>(null)
  const members = useQuery({ queryKey: ['members', org], queryFn: () => listMembers(org), enabled: !!org })
  const invites = useQuery({ queryKey: ['invitations', org], queryFn: () => listInvitations(org), enabled: !!org && can('member:invite') })
  const inv = () => qc.invalidateQueries({ queryKey: ['invitations', org] })
  const mem = () => qc.invalidateQueries({ queryKey: ['members', org] })

  const { register, handleSubmit, reset, formState: { errors } } = useForm<z.infer<typeof inviteSchema>>({ resolver: zodResolver(inviteSchema), defaultValues: { role: 'viewer' } })
  const send = useMutation({ mutationFn: (v: z.infer<typeof inviteSchema>) => invite(org, v.email, v.role), onSuccess: () => { toast.success('Invitation sent'); reset(); void inv() }, onError: (e) => toast.error(errMsg(e)) })
  const role = useMutation({ mutationFn: (a: { m: Member; r: Role }) => changeRole(org, a.m.user_id, a.r), onSuccess: () => { toast.success('Role updated'); void mem() }, onError: (e) => { toast.error(errMsg(e)); void mem() } })
  const remove = useMutation({ mutationFn: (m: Member) => removeMember(org, m.user_id), onSuccess: () => { setRemoving(null); toast.success('Member removed'); void mem() }, onError: (e) => toast.error(errMsg(e)) })
  const revoke = useMutation({ mutationFn: (id: string) => revokeInvitation(org, id), onSuccess: () => void inv(), onError: (e) => toast.error(errMsg(e)) })

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <h1 className="text-2xl font-semibold tracking-tight">Team Management</h1>
      {can('member:invite') && (
        <Card className="p-4">
          <form onSubmit={handleSubmit((v) => send.mutate(v))} noValidate className="flex flex-wrap items-start gap-2">
            <div className="min-w-56 flex-1"><Input aria-label="Invitee email" placeholder="colleague@company.com" {...register('email')} aria-invalid={!!errors.email} />
              {errors.email && <p role="alert" className="mt-1 text-xs text-destructive">{errors.email.message}</p>}</div>
            <Select aria-label="Role" className="w-40" {...register('role')}>{ROLES.map((r) => <option key={r} value={r}>{label(r)}</option>)}</Select>
            <Button type="submit" loading={send.isPending}><UserPlus className="h-4 w-4" />Invite</Button>
          </form>
        </Card>
      )}
      <section aria-label="Members" className="space-y-2">
        <h2 className="text-sm font-medium text-muted-foreground">Members</h2>
        {members.isPending ? <Skeleton className="h-24" /> : members.isError ? <ErrorState message="Could not load members." onRetry={() => void members.refetch()} />
          : members.data.map((m) => (
            <Card key={m.user_id} className="flex items-center gap-3 p-3">
              <div className="min-w-0 flex-1"><div className="truncate font-medium">{m.full_name}</div><div className="truncate text-xs text-muted-foreground">{m.email}</div></div>
              {can('member:manage') ? (
                <Select aria-label={`Role for ${m.email}`} className="w-40" value={m.role} onChange={(e) => role.mutate({ m, r: e.target.value as Role })}>
                  {ROLES.map((r) => <option key={r} value={r}>{label(r)}</option>)}</Select>
              ) : <span className="text-sm capitalize">{label(m.role)}</span>}
              {can('member:manage') && m.user_id !== me?.id && <Button variant="ghost" size="icon" aria-label={`Remove ${m.email}`} onClick={() => setRemoving(m)}><Trash2 className="h-4 w-4" /></Button>}
            </Card>
          ))}
      </section>
      {can('member:invite') && invites.data && invites.data.length > 0 && (
        <section aria-label="Pending invitations" className="space-y-2">
          <h2 className="text-sm font-medium text-muted-foreground">Pending invitations</h2>
          {invites.data.map((i) => (
            <Card key={i.id} className="flex items-center gap-3 p-3">
              <div className="flex-1 truncate text-sm">{i.email} <span className="text-muted-foreground">· {label(i.role)}</span></div>
              <Button variant="outline" size="sm" onClick={() => revoke.mutate(i.id)}>Revoke</Button>
            </Card>
          ))}
        </section>
      )}
      <ConfirmDialog open={!!removing} onOpenChange={(o) => !o && setRemoving(null)} title={`Remove ${removing?.full_name ?? ''}?`}
        description="They will lose access to this organization immediately." confirmLabel="Remove" loading={remove.isPending}
        onConfirm={() => removing && remove.mutate(removing)} />
    </div>
  )
}
