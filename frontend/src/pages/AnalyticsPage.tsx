import { useQuery } from '@tanstack/react-query'
import { BarChart3 } from 'lucide-react'
import { ErrorState, EmptyState } from '@/components/shared/states'
import { Select } from '@/components/ui/select'
import { Card, Skeleton } from '@/components/ui/misc'
import { useState } from 'react'
import { useAuth } from '@/features/auth/AuthContext'
import { getAnalytics, getMonitor, getUsage, type MonitorItem } from '@/features/admin/api'
import { formatNumber } from '@/features/charts/chartData'
import { ResultChart } from '@/features/charts/ResultChart'

const col = (name: string, type = 'int8') => ({ name, type })

function Tile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <Card className="p-4">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="mt-1 text-2xl font-semibold tracking-tight">{value}</div>
      {hint && <div className="mt-0.5 text-xs text-muted-foreground">{hint}</div>}
    </Card>
  )
}

function Panel({ title, children }: { title: string; children: React.ReactNode }) {
  return <section aria-label={title} className="space-y-2 rounded-lg border bg-card p-4"><h2 className="font-medium">{title}</h2>{children}</section>
}

function MonitorTable({ title, items }: { title: string; items: MonitorItem[] }) {
  return (
    <Panel title={title}>
      {items.length === 0 ? <p className="text-sm text-muted-foreground">Nothing in this period.</p> : (
        <div className="overflow-x-auto"><table className="w-full text-left text-sm">
          <caption className="sr-only">{title}</caption>
          <thead className="text-xs text-muted-foreground"><tr>{['When', 'User', 'Connection', 'Result', 'Time', 'Query'].map((h) => <th key={h} scope="col" className="whitespace-nowrap px-2 py-1 font-medium">{h}</th>)}</tr></thead>
          <tbody>{items.map((i) => (
            <tr key={i.id} className="border-t align-top">
              <td className="whitespace-nowrap px-2 py-1.5 text-xs">{new Date(i.created_at).toLocaleString()}</td>
              <td className="px-2 py-1.5 text-xs">{i.user_name}</td><td className="px-2 py-1.5 text-xs">{i.connection_name}</td>
              <td className="whitespace-nowrap px-2 py-1.5 text-xs">{i.status}{i.error_code ? ` (${i.error_code})` : ''}</td>
              <td className="whitespace-nowrap px-2 py-1.5 text-xs">{i.duration_ms === null ? '—' : `${i.duration_ms} ms`}</td>
              <td className="max-w-sm px-2 py-1.5"><code className="line-clamp-2 break-all text-xs" title={i.sql_text}>{i.sql_text}</code></td>
            </tr>))}</tbody>
        </table></div>
      )}
    </Panel>
  )
}

export default function AnalyticsPage() {
  const { can } = useAuth()
  const [days, setDays] = useState(30)
  const a = useQuery({ queryKey: ['analytics', days], queryFn: () => getAnalytics(days) })
  const usage = useQuery({ queryKey: ['usage'], queryFn: getUsage })
  const monitorOk = can('history:read_all')
  const monitor = useQuery({ queryKey: ['monitor', days], queryFn: () => getMonitor(days), enabled: monitorOk })

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div className="flex items-center gap-3">
        <h1 className="mr-auto text-2xl font-semibold tracking-tight">Analytics</h1>
        <Select aria-label="Period" className="w-40" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          <option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option>
        </Select>
      </div>
      {a.isPending ? <Skeleton className="h-64" aria-busy="true" />
        : a.isError ? <ErrorState message="Could not load analytics." onRetry={() => void a.refetch()} />
        : a.data.totals.queries === 0 ? <EmptyState icon={<BarChart3 className="h-8 w-8" />} title="No queries in this period" description="Run queries in the SQL editor or AI assistant and their activity shows up here." />
        : (() => {
          const d = a.data, t = d.totals
          const daily = { columns: [col('day', 'date'), col('Succeeded'), col('Failed'), col('Blocked')], rows: d.daily.map((p) => [p.day, p.success, p.error + p.timeout, p.blocked]) }
          const source = { columns: [col('source', 'text'), col('queries')], rows: d.by_source.map((s) => [s.name === 'ai' ? 'AI assistant' : 'Typed', s.count]) }
          const conns = { columns: [col('connection', 'text'), col('queries')], rows: d.by_connection.map((c) => [c.name, c.count]) }
          return (
            <>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                <Tile label="Queries" value={formatNumber(t.queries)} hint={`${t.blocked} blocked by safety checks`} />
                <Tile label="Success rate" value={t.success_rate === null ? '—' : `${(t.success_rate * 100).toFixed(1)}%`} hint={`${t.failed} failed or timed out`} />
                <Tile label="Average duration" value={t.avg_duration_ms === null ? '—' : `${t.avg_duration_ms} ms`} hint="successful queries" />
                <Tile label="From the AI assistant" value={formatNumber(t.ai_generated)} />
              </div>
              <Panel title="Queries per day"><ResultChart input={daily} type="bar" config={{ x: 'day', y: ['Succeeded', 'Failed', 'Blocked'], stacked: true }} height={240} title="Queries per day" /></Panel>
              <div className="grid gap-4 lg:grid-cols-2">
                <Panel title="Where queries come from"><ResultChart input={source} type="pie" config={{ x: 'source', y: ['queries'], stacked: false }} height={200} title="Query source" /></Panel>
                <Panel title="Queries by connection"><ResultChart input={conns} type="bar" config={{ x: 'connection', y: ['queries'], stacked: false }} height={200} title="Queries by connection" /></Panel>
              </div>
              {d.top_users && (
                <Panel title="Most active people">
                  <table className="w-full text-left text-sm"><caption className="sr-only">Most active people</caption><thead className="text-xs text-muted-foreground"><tr><th scope="col" className="py-1 font-medium">Person</th><th scope="col" className="py-1 text-right font-medium">Queries</th></tr></thead>
                    <tbody>{d.top_users.map((u) => <tr key={u.name} className="border-t"><td className="py-1.5">{u.name}</td><td className="py-1.5 text-right">{u.count}</td></tr>)}</tbody></table>
                </Panel>
              )}
            </>
          )
        })()}
      <Panel title="Plan usage">
        {usage.isPending ? <Skeleton className="h-16" /> : usage.isError ? <p className="text-sm text-destructive">Could not load usage.</p> : (
          <table className="w-full text-left text-sm"><caption className="sr-only">Plan usage by month</caption>
            <thead className="text-xs text-muted-foreground"><tr><th scope="col" className="py-1 font-medium">Metric</th><th scope="col" className="py-1 text-right font-medium">This month</th><th scope="col" className="py-1 text-right font-medium">Last month</th></tr></thead>
            <tbody>{usage.data.metrics.map((m) => <tr key={m.metric} className="border-t"><td className="py-1.5">{m.label}</td><td className="py-1.5 text-right">{formatNumber(m.this_month)}</td><td className="py-1.5 text-right">{formatNumber(m.last_month)}</td></tr>)}</tbody></table>
        )}
      </Panel>
      {monitorOk && (monitor.isPending ? <Skeleton className="h-32" aria-busy="true" /> : monitor.isError ? <ErrorState message="Could not load the query monitor." onRetry={() => void monitor.refetch()} />
        : <><MonitorTable title="Slowest queries" items={monitor.data.slowest} /><MonitorTable title="Recent failures and blocked queries" items={monitor.data.failing} /></>)}
    </div>
  )
}
