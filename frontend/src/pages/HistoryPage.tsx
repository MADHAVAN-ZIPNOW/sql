import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Ban, CheckCircle2, Clock, History, Play, Sparkles, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { EmptyState, ErrorState } from '@/components/shared/states'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Badge, Skeleton } from '@/components/ui/misc'
import { Select } from '@/components/ui/select'
import { useAuth } from '@/features/auth/AuthContext'
import { listConnections } from '@/features/connections/api'
import { deleteHistory, listHistory, type HistoryItem, type HistoryStatus } from '@/features/content/api'
import { ApiError } from '@/lib/api'
import { useDebounced } from '@/lib/useDebounced'

const LIMIT = 25
const STATUS: Record<HistoryStatus, { label: string; icon: typeof CheckCircle2; cls: string }> = {
  success: { label: 'Success', icon: CheckCircle2, cls: 'text-green-700 dark:text-green-400' },
  error: { label: 'Error', icon: AlertTriangle, cls: 'text-destructive' },
  blocked: { label: 'Blocked', icon: Ban, cls: 'text-destructive' },
  timeout: { label: 'Timed out', icon: Clock, cls: 'text-amber-700 dark:text-amber-400' },
}

export default function HistoryPage() {
  const { can, me } = useAuth()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [scope, setScope] = useState<'mine' | 'all'>('mine')
  const [status, setStatus] = useState('')
  const [source, setSource] = useState('')
  const [connectionId, setConnectionId] = useState('')
  const [search, setSearch] = useState('')
  const [offset, setOffset] = useState(0)
  const [toDelete, setToDelete] = useState<HistoryItem | null>(null)
  const q = useDebounced(search.trim(), 400)
  const conns = useQuery({ queryKey: ['connections'], queryFn: listConnections })
  const params = { scope, connection_id: connectionId, status, source, q, limit: LIMIT, offset }
  const list = useQuery({ queryKey: ['history', params], queryFn: () => listHistory(params), placeholderData: (prev) => prev })
  const del = useMutation({
    mutationFn: (id: string) => deleteHistory(id),
    onSuccess: () => { setToDelete(null); void qc.invalidateQueries({ queryKey: ['history'] }); toast.success('Removed from history') },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : 'Could not delete the entry'),
  })
  const filter = (set: (v: string) => void) => (e: React.ChangeEvent<HTMLSelectElement>) => { set(e.target.value); setOffset(0) }

  const open = (h: HistoryItem) => void navigate(`/editor?connection=${h.connection_id}`, { state: { sql: h.sql_text, source: h.source, question: h.question } })
  const page = list.data
  const to = page ? Math.min(page.offset + page.items.length, page.total) : 0

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <h1 className="text-2xl font-semibold tracking-tight">Query History</h1>
      <div className="flex flex-wrap items-center gap-2">
        <Input aria-label="Search history" className="w-64" placeholder="Search SQL or question…" value={search} onChange={(e) => { setSearch(e.target.value); setOffset(0) }} />
        <Select aria-label="Status" className="w-36" value={status} onChange={filter(setStatus)}>
          <option value="">All statuses</option>{(Object.keys(STATUS) as HistoryStatus[]).map((s) => <option key={s} value={s}>{STATUS[s].label}</option>)}
        </Select>
        <Select aria-label="Source" className="w-36" value={source} onChange={filter(setSource)}>
          <option value="">All sources</option><option value="ai">AI assistant</option><option value="manual">Typed</option>
        </Select>
        <Select aria-label="Connection" className="w-44" value={connectionId} onChange={filter(setConnectionId)}>
          <option value="">All connections</option>{conns.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select>
        {can('history:read_all') && (
          <Select aria-label="Whose queries" className="w-44" value={scope} onChange={(e) => { setScope(e.target.value as 'mine' | 'all'); setOffset(0) }}>
            <option value="mine">My queries</option><option value="all">Everyone in the organization</option>
          </Select>
        )}
      </div>

      {list.isPending ? <Skeleton className="h-64" aria-busy="true" />
        : list.isError ? <ErrorState message="Could not load your query history." onRetry={() => void list.refetch()} />
        : page!.items.length === 0 ? (
          <EmptyState icon={<History className="h-8 w-8" />} title={q || status || source || connectionId ? 'No matching queries' : 'No queries yet'}
            description={q || status || source || connectionId ? 'Try changing or clearing the filters.' : 'Queries you run in the SQL editor appear here.'} />
        ) : (
          <>
            <div className="overflow-x-auto rounded-md border">
              <table className="w-full text-left text-sm">
                <caption className="sr-only">Query history</caption>
                <thead className="bg-muted text-xs"><tr>
                  {['When', 'Status', 'Query', 'Connection', 'Source', ...(scope === 'all' ? ['User'] : []), 'Time', 'Rows', ''].map((h) => <th key={h} scope="col" className="whitespace-nowrap px-3 py-2 font-medium">{h}</th>)}
                </tr></thead>
                <tbody>
                  {page!.items.map((h) => {
                    const st = STATUS[h.status]
                    return (
                      <tr key={h.id} className="border-t align-top">
                        <td className="whitespace-nowrap px-3 py-2 text-xs text-muted-foreground">{new Date(h.created_at).toLocaleString()}</td>
                        <td className={'whitespace-nowrap px-3 py-2 ' + st.cls}><span className="flex items-center gap-1"><st.icon className="h-3.5 w-3.5" aria-hidden />{st.label}</span></td>
                        <td className="max-w-md px-3 py-2">
                          {h.question && <p className="mb-0.5 text-xs text-muted-foreground">“{h.question}”</p>}
                          <code className="line-clamp-2 break-all text-xs" title={h.sql_text}>{h.sql_text}</code>
                          {h.error_code && h.status !== 'success' && <p className="mt-0.5 text-xs text-muted-foreground">Code: {h.error_code}</p>}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2 text-xs">{h.connection_name}</td>
                        <td className="px-3 py-2">{h.source === 'ai' ? <Badge className="gap-1"><Sparkles className="h-3 w-3" />AI</Badge> : <span className="text-xs text-muted-foreground">Typed</span>}</td>
                        {scope === 'all' && <td className="whitespace-nowrap px-3 py-2 text-xs">{h.user_name}</td>}
                        <td className="whitespace-nowrap px-3 py-2 text-xs">{h.duration_ms === null ? '—' : `${h.duration_ms} ms`}</td>
                        <td className="whitespace-nowrap px-3 py-2 text-xs">{h.row_count ?? '—'}</td>
                        <td className="whitespace-nowrap px-3 py-2 text-right">
                          {can('query:execute') && <Button variant="ghost" size="sm" aria-label={`Open query from ${new Date(h.created_at).toLocaleString()} in editor`} onClick={() => open(h)}><Play className="h-3.5 w-3.5" />Open</Button>}
                          {h.user_id === me?.id && <Button variant="ghost" size="icon" aria-label="Delete history entry" onClick={() => setToDelete(h)}><Trash2 className="h-4 w-4" /></Button>}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <div className="flex items-center gap-2 text-sm">
              <span className="mr-auto text-muted-foreground">Showing {page!.offset + 1}–{to} of {page!.total}</span>
              <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - LIMIT))}>Previous</Button>
              <Button variant="outline" size="sm" disabled={to >= page!.total} onClick={() => setOffset(offset + LIMIT)}>Next</Button>
            </div>
          </>
        )}
      <ConfirmDialog open={!!toDelete} onOpenChange={(o) => !o && setToDelete(null)} title="Delete history entry?" description="This removes the entry from your history. It does not affect any data." loading={del.isPending} onConfirm={() => toDelete && del.mutate(toDelete.id)} />
    </div>
  )
}
