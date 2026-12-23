import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { toast } from 'sonner'
import { ErrorState } from '@/components/shared/states'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/dialog'
import { Badge, Card, Skeleton } from '@/components/ui/misc'
import { useAuth } from '@/features/auth/AuthContext'
import { changePlan, getSubscription, listPlans, type Plan, type UsageLine } from '@/features/admin/api'
import { ApiError } from '@/lib/api'

const LIMIT_LABELS: Record<string, string> = {
  queries_per_month: 'queries / month', ai_requests_per_month: 'AI requests / month', max_connections: 'database connections', max_members: 'members', max_rows: 'rows per result',
}
const fmt = (n: number) => new Intl.NumberFormat('en').format(n)
const price = (p: Plan) => (p.price_cents === 0 ? (p.code === 'enterprise' ? 'Custom' : 'Free') : `$${(p.price_cents / 100).toFixed(0)} / month`)

function Meter({ u }: { u: UsageLine }) {
  const pct = u.limit ? Math.min(100, Math.round((u.used / u.limit) * 100)) : 0
  const full = u.limit !== null && u.used >= u.limit
  return (
    <li className="space-y-1">
      <div className="flex justify-between text-sm"><span>{u.label}</span><span className={full ? 'font-medium text-destructive' : 'text-muted-foreground'}>{fmt(u.used)} of {u.limit === null ? 'unlimited' : fmt(u.limit)}{full ? ' · limit reached' : ''}</span></div>
      {u.limit !== null && (
        <div role="progressbar" aria-label={u.label} aria-valuemin={0} aria-valuemax={u.limit} aria-valuenow={Math.min(u.used, u.limit)} className="h-2 overflow-hidden rounded-full bg-muted">
          <div className={full ? 'h-full bg-destructive' : 'h-full bg-primary'} style={{ width: `${pct}%` }} />
        </div>
      )}
    </li>
  )
}

export default function SubscriptionPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const [target, setTarget] = useState<Plan | null>(null)
  const sub = useQuery({ queryKey: ['subscription'], queryFn: getSubscription })
  const plans = useQuery({ queryKey: ['plans'], queryFn: listPlans })
  const change = useMutation({
    mutationFn: (code: string) => changePlan(code),
    onSuccess: (s) => { qc.setQueryData(['subscription'], s); void qc.invalidateQueries({ queryKey: ['usage'] }); setTarget(null); toast.success(`You are now on the ${s.plan.name} plan`) },
    onError: (e) => { setTarget(null); toast.error(e instanceof ApiError ? e.message : 'Could not change the plan') },
  })
  const manage = can('billing:manage')

  if (sub.isPending || plans.isPending) return <Skeleton className="h-64" aria-busy="true" />
  if (sub.isError || plans.isError) return <ErrorState message="Could not load your subscription." onRetry={() => { void sub.refetch(); void plans.refetch() }} />
  const cur = sub.data.plan

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <h1 className="text-2xl font-semibold tracking-tight">Subscription</h1>
      <Card className="space-y-3 p-4">
        <div className="flex items-center gap-2"><h2 className="font-medium">Current plan: {cur.name}</h2><Badge>{sub.data.status}</Badge></div>
        <ul className="space-y-3" aria-label="Plan usage">{sub.data.usage.map((u) => <Meter key={u.key} u={u} />)}</ul>
      </Card>
      {sub.data.payment_provider === null && (
        <p role="note" className="rounded-md border bg-muted/40 p-3 text-sm text-muted-foreground">Online payments are not set up yet, so no card is charged and there are no invoices. Plan changes take effect immediately.</p>
      )}
      <div className="grid gap-3 md:grid-cols-3">
        {plans.data.map((p) => {
          const isCurrent = p.code === cur.code
          return (
            <section key={p.code} aria-label={`${p.name} plan`} className={'space-y-3 rounded-lg border p-4 ' + (isCurrent ? 'border-primary' : '')}>
              <div><h2 className="font-medium">{p.name}</h2><p className="text-sm text-muted-foreground">{price(p)}</p></div>
              <ul className="space-y-1 text-sm">
                {Object.keys(LIMIT_LABELS).map((k) => <li key={k}>{k in p.limits ? fmt(p.limits[k]!) : 'Unlimited'} {LIMIT_LABELS[k]}</li>)}
              </ul>
              {isCurrent ? <Badge>Current plan</Badge>
                : manage ? <Button variant="outline" size="sm" onClick={() => setTarget(p)}>Switch to {p.name}</Button> : null}
            </section>
          )
        })}
      </div>
      {!manage && <p className="text-sm text-muted-foreground">Only organization admins can change the plan.</p>}
      <ConfirmDialog open={!!target} onOpenChange={(o) => !o && setTarget(null)} title={`Switch to ${target?.name ?? ''}?`}
        description="The new limits apply immediately. You cannot switch to a plan whose limits you already exceed." confirmLabel="Switch plan" loading={change.isPending} onConfirm={() => target && change.mutate(target.code)} />
    </div>
  )
}
