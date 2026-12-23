import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronDown, ChevronRight, Database, Eye, RefreshCw, Search, Table2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'
import { EmptyState, ErrorState } from '@/components/shared/states'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/misc'
import { Select } from '@/components/ui/select'
import { listConnections } from '@/features/connections/api'
import { getSchema, refreshSchema } from '@/features/schema/api'
import { countTables, filterSchemas, findTable, keyOf } from '@/features/schema/helpers'
import { TableDetail } from '@/features/schema/TableDetail'
import { ApiError } from '@/lib/api'
import { cn } from '@/lib/utils'

export default function SchemaExplorerPage() {
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [query, setQuery] = useState('')
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set())
  const conns = useQuery({ queryKey: ['connections'], queryFn: listConnections })
  const connectionId = params.get('connection') ?? conns.data?.[0]?.id ?? ''
  const selectedKey = params.get('table')

  const snap = useQuery({ queryKey: ['schema', connectionId], queryFn: () => getSchema(connectionId), enabled: !!connectionId, retry: false })
  const refresh = useMutation({
    mutationFn: () => refreshSchema(connectionId),
    onSuccess: (d) => { qc.setQueryData(['schema', connectionId], d); toast.success('Schema refreshed') },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : 'Refresh failed'),
  })

  const doc = snap.data?.schema
  const visible = useMemo(() => (doc ? filterSchemas(doc, query) : []), [doc, query])
  const selected = doc ? findTable(doc, selectedKey) : null
  const set = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) (v === null ? next.delete(k) : next.set(k, v))
    setParams(next, { replace: true })
  }

  if (conns.isPending) return <Skeleton className="h-64" aria-busy="true" />
  if (conns.isError) return <ErrorState message="Could not load connections." onRetry={() => void conns.refetch()} />
  if (conns.data.length === 0)
    return (
      <div className="mx-auto max-w-3xl space-y-4"><h1 className="text-2xl font-semibold tracking-tight">Schema Explorer</h1>
        <EmptyState icon={<Database className="h-8 w-8" />} title="No connections yet" description="Add a database connection first, then explore its tables here."
          action={<Button asChild variant="outline" size="sm"><Link to="/connections">Go to connections</Link></Button>} /></div>
    )

  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="mr-auto text-2xl font-semibold tracking-tight">Schema Explorer</h1>
        <Select aria-label="Connection" className="w-56" value={connectionId} onChange={(e) => set({ connection: e.target.value, table: null })}>
          {conns.data.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select>
        <Button variant="outline" size="sm" loading={refresh.isPending} disabled={!connectionId} onClick={() => refresh.mutate()}><RefreshCw className="h-3.5 w-3.5" />Refresh</Button>
      </div>

      {snap.isPending ? <div className="grid gap-4 md:grid-cols-[18rem_1fr]" aria-busy="true"><Skeleton className="h-96" /><Skeleton className="h-96" /></div>
        : snap.isError ? <ErrorState message={snap.error instanceof ApiError ? `${snap.error.message}${snap.error.details?.error_code ? ` (${String(snap.error.details.error_code).toLowerCase().replace('_', ' ')})` : ''}` : 'Could not load the schema.'} onRetry={() => void snap.refetch()} />
        : doc && (
          <div className="grid gap-4 md:grid-cols-[18rem_1fr]">
            <aside aria-label="Tables" className="space-y-2 md:max-h-[75vh] md:overflow-y-auto">
              <div className="relative"><Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
                <Input aria-label="Search tables and columns" placeholder="Search tables or columns" className="pl-8" value={query} onChange={(e) => setQuery(e.target.value)} /></div>
              <p className="text-xs text-muted-foreground">{doc.database} · {countTables(doc)} tables · captured {new Date(snap.data.captured_at).toLocaleString()}</p>
              {doc.truncated && <p role="alert" className="text-xs text-amber-500">This database is very large; only the first tables are shown.</p>}
              {visible.length === 0 && <p className="py-6 text-center text-sm text-muted-foreground">No tables match “{query}”.</p>}
              {visible.map((s) => {
                const open = query.trim() !== '' || !collapsed.has(s.name)
                return (
                  <div key={s.name}>
                    <button className="flex w-full cursor-pointer items-center gap-1 px-1 py-1 text-xs font-medium uppercase tracking-wide text-muted-foreground"
                      aria-expanded={open} onClick={() => setCollapsed((c) => { const n = new Set(c); if (n.has(s.name)) n.delete(s.name); else n.add(s.name); return n })}>
                      {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}{s.name}<span className="ml-auto">{s.tables.length}</span>
                    </button>
                    {open && <ul>{s.tables.map((t) => {
                      const k = keyOf(s.name, t.name)
                      return (
                        <li key={k}><button onClick={() => set({ table: k })} aria-current={k === selectedKey}
                          className={cn('flex w-full cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted', k === selectedKey && 'bg-accent font-medium')}>
                          {t.type === 'view' ? <Eye className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /> : <Table2 className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
                          <span className="truncate">{t.name}</span></button></li>
                      )
                    })}</ul>}
                  </div>
                )
              })}
            </aside>
            <section aria-label="Table details" className="min-w-0">
              {selected ? <TableDetail doc={doc} schema={selected.schema} table={selected.table} onSelect={(k) => set({ table: k })} />
                : <EmptyState icon={<Table2 className="h-8 w-8" />} title="Select a table" description="Pick a table on the left to see its columns, keys, indexes and relationships." />}
            </section>
          </div>
        )}
    </div>
  )
}
