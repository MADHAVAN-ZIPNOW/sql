import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { toast } from 'sonner'
import { ErrorState } from '@/components/shared/states'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Badge, Card, Skeleton } from '@/components/ui/misc'
import { Tabs } from '@/components/ui/tabs'
import { useAuth } from '@/features/auth/AuthContext'
import { getPlatformSummary, listPlatformOrgs, listPlatformUsers, setUserActive, type PlatformUser } from '@/features/admin/api'
import { ApiError } from '@/lib/api'
import { useDebounced } from '@/lib/useDebounced'

const LIMIT = 25
const fmt = (n: number) => new Intl.NumberFormat('en').format(n)

function Pager({ offset, total, count, onChange }: { offset: number; total: number; count: number; onChange: (o: number) => void }) {
  return (
    <div className="flex items-center gap-2 text-sm">
      <span className="mr-auto text-muted-foreground">{total === 0 ? 'No results' : `Showing ${offset + 1}–${offset + count} of ${total}`}</span>
      <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - LIMIT))}>Previous</Button>
      <Button variant="outline" size="sm" disabled={offset + count >= total} onClick={() => onChange(offset + LIMIT)}>Next</Button>
    </div>
  )
}

function Overview() {
  const s = useQuery({ queryKey: ['platform-summary'], queryFn: getPlatformSummary })
  if (s.isPending) return <Skeleton className="h-32" aria-busy="true" />
  if (s.isError) return <ErrorState message="Could not load the summary." onRetry={() => void s.refetch()} />
  const d = s.data
  const tiles = [['Organizations', d.organizations], ['Users', d.users], ['Active users (30 days)', d.active_users_30d], ['Queries this month', d.queries_this_month],
    ['AI requests this month', d.ai_requests_this_month], ['AI tokens this month', d.ai_tokens_this_month]] as const
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{tiles.map(([l, v]) => <Card key={l} className="p-4"><div className="text-xs text-muted-foreground">{l}</div><div className="mt-1 text-2xl font-semibold">{fmt(v)}</div></Card>)}</div>
      <Card className="p-4"><h2 className="mb-2 font-medium">Organizations by plan</h2>
        <ul className="flex flex-wrap gap-2">{d.plans.map((p) => <li key={p.name}><Badge className="capitalize">{p.name}: {p.count}</Badge></li>)}</ul></Card>
    </div>
  )
}

function Organizations() {
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)
  const q = useDebounced(search.trim(), 400)
  const list = useQuery({ queryKey: ['platform-orgs', q, offset], queryFn: () => listPlatformOrgs({ q, limit: LIMIT, offset }), placeholderData: (p) => p })
  return (
    <div className="space-y-3">
      <Input aria-label="Search organizations" className="w-64" placeholder="Search name or slug…" value={search} onChange={(e) => { setSearch(e.target.value); setOffset(0) }} />
      {list.isPending ? <Skeleton className="h-48" aria-busy="true" /> : list.isError ? <ErrorState message="Could not load organizations." onRetry={() => void list.refetch()} /> : (
        <>
          <div className="overflow-x-auto rounded-md border"><table className="w-full text-left text-sm"><caption className="sr-only">Organizations</caption>
            <thead className="bg-muted text-xs"><tr>{['Organization', 'Owner', 'Plan', 'Members', 'Connections', 'Queries (month)', 'AI (month)', 'Created'].map((h) => <th key={h} scope="col" className="whitespace-nowrap px-3 py-2 font-medium">{h}</th>)}</tr></thead>
            <tbody>{list.data.items.map((o) => (
              <tr key={o.id} className="border-t"><td className="px-3 py-2 font-medium">{o.name}</td><td className="px-3 py-2 text-xs">{o.owner_email}</td>
                <td className="px-3 py-2"><Badge className="capitalize">{o.plan}</Badge></td><td className="px-3 py-2">{o.members}</td><td className="px-3 py-2">{o.connections}</td>
                <td className="px-3 py-2">{fmt(o.queries_this_month)}</td><td className="px-3 py-2">{fmt(o.ai_this_month)}</td><td className="whitespace-nowrap px-3 py-2 text-xs">{new Date(o.created_at).toLocaleDateString()}</td></tr>))}</tbody>
          </table></div>
          <Pager offset={offset} total={list.data.total} count={list.data.items.length} onChange={setOffset} />
        </>
      )}
    </div>
  )
}

function Users() {
  const { me } = useAuth()
  const qc = useQueryClient()
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)
  const [target, setTarget] = useState<PlatformUser | null>(null)
  const q = useDebounced(search.trim(), 400)
  const list = useQuery({ queryKey: ['platform-users', q, offset], queryFn: () => listPlatformUsers({ q, limit: LIMIT, offset }), placeholderData: (p) => p })
  const toggle = useMutation({
    mutationFn: (u: PlatformUser) => setUserActive(u.id, !u.is_active),
    onSuccess: (_, u) => { void qc.invalidateQueries({ queryKey: ['platform-users'] }); toast.success(u.is_active ? 'User suspended' : 'User reactivated'); setTarget(null) },
    onError: (e) => { toast.error(e instanceof ApiError ? e.message : 'Could not update the user'); setTarget(null) },
  })
  return (
    <div className="space-y-3">
      <Input aria-label="Search users" className="w-64" placeholder="Search name or email…" value={search} onChange={(e) => { setSearch(e.target.value); setOffset(0) }} />
      {list.isPending ? <Skeleton className="h-48" aria-busy="true" /> : list.isError ? <ErrorState message="Could not load users." onRetry={() => void list.refetch()} /> : (
        <>
          <div className="overflow-x-auto rounded-md border"><table className="w-full text-left text-sm"><caption className="sr-only">Users</caption>
            <thead className="bg-muted text-xs"><tr>{['User', 'Status', 'Verified', 'Organizations', 'Last sign-in', ''].map((h) => <th key={h} scope="col" className="whitespace-nowrap px-3 py-2 font-medium">{h}</th>)}</tr></thead>
            <tbody>{list.data.items.map((u) => (
              <tr key={u.id} className="border-t"><td className="px-3 py-2"><div className="font-medium">{u.full_name}{u.is_super_admin && <Badge className="ml-2">Platform admin</Badge>}</div><div className="text-xs text-muted-foreground">{u.email}</div></td>
                <td className="px-3 py-2">{u.is_active ? 'Active' : <span className="font-medium text-destructive">Suspended</span>}</td><td className="px-3 py-2">{u.email_verified ? 'Yes' : 'No'}</td>
                <td className="px-3 py-2">{u.organizations}</td><td className="whitespace-nowrap px-3 py-2 text-xs">{u.last_login_at ? new Date(u.last_login_at).toLocaleString() : 'Never'}</td>
                <td className="px-3 py-2 text-right">{!u.is_super_admin && u.id !== me?.id && <Button variant="outline" size="sm" aria-label={`${u.is_active ? 'Suspend' : 'Reactivate'} ${u.email}`} onClick={() => setTarget(u)}>{u.is_active ? 'Suspend' : 'Reactivate'}</Button>}</td></tr>))}</tbody>
          </table></div>
          <Pager offset={offset} total={list.data.total} count={list.data.items.length} onChange={setOffset} />
        </>
      )}
      <ConfirmDialog open={!!target} onOpenChange={(o) => !o && setTarget(null)} loading={toggle.isPending}
        title={target?.is_active ? 'Suspend this user?' : 'Reactivate this user?'} confirmLabel={target?.is_active ? 'Suspend' : 'Reactivate'}
        description={target?.is_active ? `${target.email} will be signed out everywhere and cannot sign in until reactivated. Their data is kept.` : `${target?.email ?? ''} will be able to sign in again.`}
        onConfirm={() => target && toggle.mutate(target)} />
    </div>
  )
}

export default function PlatformAdminPage() {
  const { me } = useAuth()
  const [tab, setTab] = useState<'overview' | 'orgs' | 'users'>('overview')
  if (!me?.is_super_admin) return <ErrorState message="Platform administration is only available to platform administrators." />
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <h1 className="text-2xl font-semibold tracking-tight">Platform Admin</h1>
      <p className="text-sm text-muted-foreground">Across all organizations. This view shows account and usage metadata only, never customer queries, results or credentials.</p>
      <Tabs label="Platform views" value={tab} onChange={setTab} tabs={[{ value: 'overview', label: 'Overview' }, { value: 'orgs', label: 'Organizations' }, { value: 'users', label: 'Users' }]} />
      {tab === 'overview' ? <Overview /> : tab === 'orgs' ? <Organizations /> : <Users />}
    </div>
  )
}
