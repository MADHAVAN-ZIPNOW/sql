import { useMutation, useQuery } from '@tanstack/react-query'
import { AlertTriangle, BookmarkPlus, CheckCircle2, Database, Download, Play, Sparkles, XCircle } from 'lucide-react'
import { lazy, Suspense, useState } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'
import { EmptyState, ErrorState } from '@/components/shared/states'
import { Badge, Skeleton } from '@/components/ui/misc'
import { Button } from '@/components/ui/button'
import { Select } from '@/components/ui/select'
import { useDebounced } from '@/lib/useDebounced'
import { aiErrorMessage, fixSql } from '@/features/ai/api'
import { useAuth } from '@/features/auth/AuthContext'
import { ChartPanel, type ChartState } from '@/features/charts/ChartPanel'
import { suggestConfig, suggestType } from '@/features/charts/chartData'
import { listConnections } from '@/features/connections/api'
import { downloadBlob, exportCsv } from '@/features/content/api'
import { SaveQueryDialog, type ExistingQuery } from '@/features/content/SaveQueryDialog'
import { describeQueryError, executeSql, formatCell, validateSql, type QueryResult } from '@/features/query/api'

const SqlEditor = lazy(() => import('@/features/query/SqlEditor'))
const PAGE = 500

function Results({ r, chart, onChart }: { r: QueryResult; chart: ChartState; onChart: (s: ChartState) => void }) {
  const [shown, setShown] = useState(PAGE)
  const [view, setView] = useState<'table' | 'chart'>('table')
  const input = { columns: r.columns, rows: r.rows }
  return (
    <section aria-label="Results" className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge className="gap-1"><CheckCircle2 className="h-3 w-3" />{r.row_count} {r.row_count === 1 ? 'row' : 'rows'}</Badge>
        <span className="text-muted-foreground">{r.duration_ms} ms</span>
        <div role="tablist" aria-label="Result view" className="ml-auto flex rounded-md border p-0.5">
          {(['table', 'chart'] as const).map((v) => (
            <button key={v} role="tab" aria-selected={view === v} onClick={() => setView(v)}
              className={'rounded px-3 py-1 text-xs font-medium capitalize ' + (view === v ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted')}>{v}</button>
          ))}
        </div>
        {r.truncated && <span role="status" className="text-amber-700 dark:text-amber-400">Result truncated at {r.truncated_reason === 'size_limit' ? 'the size limit' : `${r.max_rows} rows`}. Add filters or a smaller LIMIT.</span>}
      </div>
      {view === 'chart' ? <ChartPanel input={input} state={chart} onChange={onChart} /> : (<>
      <div className="max-h-[28rem] overflow-auto rounded-md border">
        <table className="w-full text-left text-sm">
          <thead className="sticky top-0 bg-muted">
            <tr>{r.columns.map((c, i) => <th key={i} className="whitespace-nowrap px-3 py-2 font-medium">{c.name} <span className="text-xs font-normal text-muted-foreground">{c.type}</span></th>)}</tr>
          </thead>
          <tbody>
            {r.rows.slice(0, shown).map((row, i) => (
              <tr key={i} className="border-t">
                {row.map((cell, j) => {
                  const t = formatCell(cell)
                  return <td key={j} title={t.length > 60 ? t : undefined} className={'max-w-xs truncate px-3 py-1.5 font-mono text-xs' + (cell === null ? ' italic text-muted-foreground' : '')}>{t}</td>
                })}
              </tr>
            ))}
            {r.rows.length === 0 && <tr><td colSpan={Math.max(1, r.columns.length)} className="px-3 py-6 text-center text-muted-foreground">The query returned no rows.</td></tr>}
          </tbody>
        </table>
      </div>
      {shown < r.rows.length && <Button variant="outline" size="sm" onClick={() => setShown((s) => s + PAGE)}>Show more rows ({r.rows.length - shown} remaining)</Button>}
      </>)}
    </section>
  )
}

export default function EditorPage() {
  const { can } = useAuth()
  const location = useLocation()
  const [params, setParams] = useSearchParams()
  const conns = useQuery({ queryKey: ['connections'], queryFn: listConnections })
  const [sql, setSql] = useState<string>((location.state as { sql?: string } | null)?.sql ?? '')
  const [note, setNote] = useState<string | null>(null)
  const origin = (location.state as { sql?: string; source?: 'ai' | 'manual'; question?: string | null; saved?: ExistingQuery } | null) ?? {}
  const [chart, setChart] = useState<ChartState>({ type: 'bar', config: { x: null, y: [], stacked: false } })
  const [saveOpen, setSaveOpen] = useState(false)
  const connectionId = params.get('connection') ?? conns.data?.[0]?.id ?? ''
  const engine = conns.data?.find((c) => c.id === connectionId)?.engine as 'postgresql' | 'mysql' | 'mssql' | undefined
  const debounced = useDebounced(sql, 500)

  const check = useQuery({
    queryKey: ['validate', connectionId, debounced], queryFn: () => validateSql(connectionId, debounced),
    enabled: !!connectionId && debounced.trim().length > 0, retry: false, staleTime: 30_000,
  })
  const fromAi = origin.source === 'ai' && sql === origin.sql  // editing the text turns it into a manual query
  const run = useMutation({
    mutationFn: () => executeSql(connectionId, sql, { source: fromAi ? 'ai' : 'manual', question: fromAi ? origin.question : null }),
    onSuccess: (r) => { const input = { columns: r.columns, rows: r.rows }; const config = suggestConfig(input); setChart({ type: suggestType(input, config), config }) },
  })
  const exp = useMutation({
    mutationFn: () => exportCsv(connectionId, sql),
    onSuccess: ({ blob, truncated, rows }) => { downloadBlob(blob, 'query-results.csv'); toast.success(`Exported ${rows} rows${truncated ? ' (truncated at the row limit)' : ''}`) },
    onError: (e) => toast.error(describeQueryError(e).message),
  })
  const fix = useMutation({
    mutationFn: (error: string) => fixSql(connectionId, sql, error),
    onSuccess: (r) => { if (r.sql) setSql(r.sql); setNote(r.explanation || 'Suggested a fix. Review it before running.'); run.reset() },
  })
  const problem = run.error ? describeQueryError(run.error) : null
  const stale = check.isFetching || debounced !== sql  // validation result belongs to older text
  const blocked = !stale && check.data?.valid === false
  const canRun = sql.trim().length > 0 && !!connectionId && !run.isPending && !blocked

  const doRun = () => { if (canRun) { setNote(null); run.mutate() } }

  if (conns.isPending) return <Skeleton className="h-64" aria-busy="true" />
  if (conns.isError) return <ErrorState message="Could not load connections." onRetry={() => void conns.refetch()} />
  if (!can('query:execute'))
    return <div className="mx-auto max-w-3xl"><EmptyState icon={<Database className="h-8 w-8" />} title="SQL editor unavailable" description="Your role does not include permission to run queries." /></div>
  if (conns.data.length === 0)
    return (
      <div className="mx-auto max-w-3xl"><EmptyState icon={<Database className="h-8 w-8" />} title="No connections yet" description="Add a database connection first, then run read-only queries here."
        action={<Button asChild variant="outline" size="sm"><Link to="/connections">Go to connections</Link></Button>} /></div>
    )

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="mr-auto text-2xl font-semibold tracking-tight">SQL Editor</h1>
        <Select aria-label="Connection" className="w-56" value={connectionId} onChange={(e) => { const n = new URLSearchParams(params); n.set('connection', e.target.value); setParams(n, { replace: true }); run.reset() }}>
          {conns.data.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select>
        {can('saved_query:write') && <Button variant="outline" onClick={() => setSaveOpen(true)} disabled={!canRun}><BookmarkPlus className="h-4 w-4" />Save</Button>}
        <Button variant="outline" onClick={() => exp.mutate()} disabled={!canRun} loading={exp.isPending}><Download className="h-4 w-4" />Export CSV</Button>
        <Button onClick={doRun} disabled={!canRun} loading={run.isPending}><Play className="h-4 w-4" />Run<span className="sr-only"> (Ctrl+Enter)</span></Button>
      </div>
      <p className="text-sm text-muted-foreground">Only read-only <code>SELECT</code> queries run here, in a read-only session with a row and time limit. Press Ctrl+Enter to run.</p>

      <div className="overflow-hidden rounded-md border" data-testid="editor-frame">
        <Suspense fallback={<Skeleton className="h-[260px]" aria-busy="true" />}>
          <SqlEditor value={sql} onChange={(v) => { setSql(v); setNote(null) }} onRun={doRun} engine={engine} />
        </Suspense>
      </div>

      {sql.trim() && !stale && check.data && (
        <div aria-label="Validation" className="space-y-1 text-sm">
          {check.data.errors.length === 0
            ? <p className="flex items-center gap-1.5 text-green-700 dark:text-green-400"><CheckCircle2 className="h-4 w-4" />Passes safety checks</p>
            : check.data.errors.map((e) => <p key={e.code + e.message} role="alert" className="flex items-start gap-1.5 text-destructive"><XCircle className="mt-0.5 h-4 w-4 shrink-0" /><span>{e.message}</span></p>)}
          {check.data.warnings.map((w) => <p key={w} className="flex items-start gap-1.5 text-amber-700 dark:text-amber-400"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /><span>{w}</span></p>)}
        </div>
      )}

      {problem && (
        <div role="alert" className="space-y-2 rounded-lg border border-destructive/40 p-3 text-sm">
          <p className="font-medium">{problem.kind === 'timeout' ? 'Query timed out' : problem.kind === 'rejected' ? 'Query blocked' : problem.kind === 'failed' ? 'Query failed' : problem.kind === 'quota' ? 'Plan limit reached' : 'Error'}</p>
          <p className="font-mono text-xs whitespace-pre-wrap">{problem.message}</p>
          {problem.issues.length > 0 && <ul className="list-disc pl-5">{problem.issues.map((i) => <li key={i.code + i.message}>{i.message}</li>)}</ul>}
          {problem.kind === 'quota' && <Link to="/subscription" className="font-medium underline">View your plan</Link>}
          {problem.kind === 'failed' && can('ai:generate') && (
            <Button variant="outline" size="sm" loading={fix.isPending} onClick={() => fix.mutate(problem.message)}><Sparkles className="h-3.5 w-3.5" />Fix with AI</Button>
          )}
        </div>
      )}
      {fix.isError && <p role="alert" className="text-sm text-destructive">{aiErrorMessage(fix.error)}</p>}
      {note && <p role="status" className="rounded-md border bg-muted/40 p-3 text-sm"><Sparkles className="mr-1.5 inline h-4 w-4" />{note}</p>}

      {run.data && <Results key={run.submittedAt} r={run.data} chart={chart} onChart={setChart} />}
      <SaveQueryDialog open={saveOpen} onOpenChange={setSaveOpen} sql={sql} connectionId={connectionId} existing={origin.saved ?? null} />
    </div>
  )
}
