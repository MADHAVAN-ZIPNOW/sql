import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { AlertTriangle, Info, ShieldAlert } from 'lucide-react'
import { useState } from 'react'
import { EmptyState, ErrorState } from '@/components/shared/states'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/misc'
import { Select } from '@/components/ui/select'
import { Tabs } from '@/components/ui/tabs'
import { listAudit, listAuditActions, listSecurity, listSecurityTypes, type AuditItem, type SecurityItem } from '@/features/admin/api'

const startOfDay = (d: string) => (d ? `${d}T00:00:00Z` : undefined)
const dayAfter = (d: string) => (d ? new Date(Date.parse(`${d}T00:00:00Z`) + 86_400_000).toISOString() : undefined) // `until` is exclusive

function Details({ data }: { data: Record<string, unknown> }) {
  const keys = Object.keys(data)
  if (keys.length === 0) return <span className="text-muted-foreground">—</span>
  return <details><summary className="cursor-pointer text-xs underline">{keys.length} field{keys.length === 1 ? '' : 's'}</summary><pre className="mt-1 max-w-md overflow-x-auto whitespace-pre-wrap break-all rounded bg-muted p-2 text-xs">{JSON.stringify(data, null, 2)}</pre></details>
}

function DateRange({ since, until, setSince, setUntil }: { since: string; until: string; setSince: (v: string) => void; setUntil: (v: string) => void }) {
  return (<>
    <label className="flex items-center gap-1.5 text-sm">From<Input type="date" aria-label="From date" className="w-40" value={since} max={until || undefined} onChange={(e) => setSince(e.target.value)} /></label>
    <label className="flex items-center gap-1.5 text-sm">To<Input type="date" aria-label="To date" className="w-40" value={until} min={since || undefined} onChange={(e) => setUntil(e.target.value)} /></label>
  </>)
}

function AuditLog() {
  const [action, setAction] = useState('')
  const [since, setSince] = useState('')
  const [until, setUntil] = useState('')
  const actions = useQuery({ queryKey: ['audit-actions'], queryFn: listAuditActions })
  const params = { action, since: startOfDay(since), until: dayAfter(until), limit: 50 }
  const feed = useInfiniteQuery({
    queryKey: ['audit', params], initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) => listAudit({ ...params, cursor: pageParam }), getNextPageParam: (l) => l.next_cursor ?? undefined,
  })
  const rows: AuditItem[] = feed.data?.pages.flatMap((p) => p.items) ?? []
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Select aria-label="Action" className="w-56" value={action} onChange={(e) => setAction(e.target.value)}>
          <option value="">All actions</option>{actions.data?.map((a) => <option key={a} value={a}>{a}</option>)}
        </Select>
        <DateRange since={since} until={until} setSince={setSince} setUntil={setUntil} />
      </div>
      {feed.isPending ? <Skeleton className="h-64" aria-busy="true" /> : feed.isError ? <ErrorState message="Could not load the audit log." onRetry={() => void feed.refetch()} />
        : rows.length === 0 ? <EmptyState icon={<Info className="h-8 w-8" />} title="No audit entries" description="Nothing matches these filters." /> : (
          <>
            <div className="overflow-x-auto rounded-md border"><table className="w-full text-left text-sm">
              <caption className="sr-only">Audit log</caption>
              <thead className="bg-muted text-xs"><tr>{['When', 'Who', 'Action', 'Resource', 'IP', 'Details'].map((h) => <th key={h} scope="col" className="whitespace-nowrap px-3 py-2 font-medium">{h}</th>)}</tr></thead>
              <tbody>{rows.map((r) => (
                <tr key={r.id} className="border-t align-top">
                  <td className="whitespace-nowrap px-3 py-2 text-xs text-muted-foreground">{new Date(r.created_at).toLocaleString()}</td>
                  <td className="px-3 py-2 text-xs">{r.actor_name ?? (r.actor_id ? 'Deleted user' : 'System')}</td>
                  <td className="whitespace-nowrap px-3 py-2"><code className="text-xs">{r.action}</code></td>
                  <td className="px-3 py-2 text-xs">{r.resource_type ?? '—'}{r.resource_id ? <span className="block max-w-[10rem] truncate text-muted-foreground" title={r.resource_id}>{r.resource_id}</span> : null}</td>
                  <td className="whitespace-nowrap px-3 py-2 text-xs">{r.ip ?? '—'}</td>
                  <td className="px-3 py-2"><Details data={r.metadata} /></td>
                </tr>))}</tbody>
            </table></div>
            <div className="flex items-center gap-3 text-sm"><span className="text-muted-foreground">{rows.length} entries loaded</span>
              {feed.hasNextPage && <Button variant="outline" size="sm" loading={feed.isFetchingNextPage} onClick={() => void feed.fetchNextPage()}>Load more</Button>}</div>
          </>
        )}
    </div>
  )
}

const SEVERITY = {
  info: { label: 'Info', icon: Info, cls: 'text-muted-foreground' },
  warning: { label: 'Warning', icon: AlertTriangle, cls: 'text-amber-700 dark:text-amber-400' },
  critical: { label: 'Critical', icon: ShieldAlert, cls: 'text-destructive' },
} as const

function SecurityEvents() {
  const [type, setType] = useState('')
  const [severity, setSeverity] = useState('')
  const [since, setSince] = useState('')
  const [until, setUntil] = useState('')
  const types = useQuery({ queryKey: ['security-types'], queryFn: listSecurityTypes })
  const params = { type, severity, since: startOfDay(since), until: dayAfter(until), limit: 50 }
  const feed = useInfiniteQuery({
    queryKey: ['security', params], initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) => listSecurity({ ...params, cursor: pageParam }), getNextPageParam: (l) => l.next_cursor ?? undefined,
  })
  const rows: SecurityItem[] = feed.data?.pages.flatMap((p) => p.items) ?? []
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Select aria-label="Event type" className="w-56" value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">All event types</option>{types.data?.map((t) => <option key={t} value={t}>{t}</option>)}
        </Select>
        <Select aria-label="Severity" className="w-40" value={severity} onChange={(e) => setSeverity(e.target.value)}>
          <option value="">All severities</option><option value="info">Info</option><option value="warning">Warning</option><option value="critical">Critical</option>
        </Select>
        <DateRange since={since} until={until} setSince={setSince} setUntil={setUntil} />
      </div>
      {feed.isPending ? <Skeleton className="h-64" aria-busy="true" /> : feed.isError ? <ErrorState message="Could not load security events." onRetry={() => void feed.refetch()} />
        : rows.length === 0 ? <EmptyState icon={<ShieldAlert className="h-8 w-8" />} title="No security events" description="Blocked queries and other suspicious activity are listed here." /> : (
          <>
            <div className="overflow-x-auto rounded-md border"><table className="w-full text-left text-sm">
              <caption className="sr-only">Security events</caption>
              <thead className="bg-muted text-xs"><tr>{['When', 'Severity', 'Event', 'Who', 'Details'].map((h) => <th key={h} scope="col" className="whitespace-nowrap px-3 py-2 font-medium">{h}</th>)}</tr></thead>
              <tbody>{rows.map((r) => { const s = SEVERITY[r.severity] ?? SEVERITY.info; return (
                <tr key={r.id} className="border-t align-top">
                  <td className="whitespace-nowrap px-3 py-2 text-xs text-muted-foreground">{new Date(r.created_at).toLocaleString()}</td>
                  <td className={'whitespace-nowrap px-3 py-2 ' + s.cls}><span className="flex items-center gap-1"><s.icon className="h-3.5 w-3.5" aria-hidden />{s.label}</span></td>
                  <td className="whitespace-nowrap px-3 py-2"><code className="text-xs">{r.type}</code></td>
                  <td className="px-3 py-2 text-xs">{r.user_name ?? '—'}</td>
                  <td className="px-3 py-2"><Details data={r.details} /></td>
                </tr>) })}</tbody>
            </table></div>
            <div className="flex items-center gap-3 text-sm"><span className="text-muted-foreground">{rows.length} events loaded</span>
              {feed.hasNextPage && <Button variant="outline" size="sm" loading={feed.isFetchingNextPage} onClick={() => void feed.fetchNextPage()}>Load more</Button>}</div>
          </>
        )}
    </div>
  )
}

export default function AuditPage() {
  const [tab, setTab] = useState<'audit' | 'security'>('audit')
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <h1 className="text-2xl font-semibold tracking-tight">Audit &amp; Security</h1>
      <p className="text-sm text-muted-foreground">The audit log is append-only. It records who did what, never passwords, query results or the text of your SQL (only a hash).</p>
      <Tabs label="Audit views" value={tab} onChange={setTab} tabs={[{ value: 'audit', label: 'Audit log' }, { value: 'security', label: 'Security events' }]} />
      {tab === 'audit' ? <AuditLog /> : <SecurityEvents />}
    </div>
  )
}
