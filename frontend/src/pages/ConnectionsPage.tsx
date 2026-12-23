import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Database, Plus, RefreshCw, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { EmptyState, ErrorState } from '@/components/shared/states'
import { Button } from '@/components/ui/button'
import { ConfirmDialog, Dialog } from '@/components/ui/dialog'
import { Badge, Card, Skeleton } from '@/components/ui/misc'
import { useAuth } from '@/features/auth/AuthContext'
import { createConnection, deleteConnection, listConnections, testSaved, type Connection } from '@/features/connections/api'
import { ConnectionForm } from '@/features/connections/ConnectionForm'
import { ApiError } from '@/lib/api'
import { cn } from '@/lib/utils'

const statusStyle: Record<string, string> = {
  healthy: 'text-success border-success/40', unhealthy: 'text-destructive border-destructive/40', unknown: 'text-muted-foreground',
}

export default function ConnectionsPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const [adding, setAdding] = useState(false)
  const [deleting, setDeleting] = useState<Connection | null>(null)
  const q = useQuery({ queryKey: ['connections'], queryFn: listConnections })
  const refresh = () => qc.invalidateQueries({ queryKey: ['connections'] })

  const create = useMutation({ mutationFn: createConnection, onSuccess: () => { setAdding(false); toast.success('Connection saved'); void refresh() } })
  const del = useMutation({ mutationFn: (c: Connection) => deleteConnection(c.id), onSuccess: () => { setDeleting(null); toast.success('Connection deleted'); void refresh() },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : 'Delete failed') })
  const test = useMutation({ mutationFn: (c: Connection) => testSaved(c.id),
    onSuccess: (r) => { if (r.ok) toast.success(`Connection healthy (${r.latency_ms} ms)`); else toast.error(r.message ?? 'Connection failed'); void refresh() },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : 'Test failed') })

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <div className="flex items-center justify-between">
        <div><h1 className="text-2xl font-semibold tracking-tight">Database Connections</h1>
          <p className="text-sm text-muted-foreground">PostgreSQL, MySQL and SQL Server databases your team can query.</p></div>
        {can('connection:create') && <Button onClick={() => { create.reset(); setAdding(true) }}><Plus className="h-4 w-4" />Add connection</Button>}
      </div>

      {q.isPending ? <div className="space-y-2" aria-busy="true"><Skeleton className="h-16" /><Skeleton className="h-16" /></div>
        : q.isError ? <ErrorState message="Could not load connections." onRetry={() => void q.refetch()} />
        : q.data.length === 0 ? <EmptyState icon={<Database className="h-8 w-8" />} title="No connections yet" description="Add a database to start exploring and querying it." />
        : (
          <ul className="space-y-2">
            {q.data.map((c) => (
              <li key={c.id}><Card className="flex flex-wrap items-center gap-3 p-4">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2"><span className="font-medium">{c.name}</span>
                    <Badge className={cn(statusStyle[c.status])}>{c.status}</Badge>
                    <Badge className="text-muted-foreground">{c.engine}</Badge></div>
                  <div className="truncate text-xs text-muted-foreground">{c.username}@{c.host}:{c.port}/{c.database_name}</div>
                </div>
                <Button variant="outline" size="sm" loading={test.isPending && test.variables?.id === c.id} onClick={() => test.mutate(c)}><RefreshCw className="h-3.5 w-3.5" />Test</Button>
                {can('connection:delete') && <Button variant="ghost" size="icon" aria-label={`Delete ${c.name}`} onClick={() => setDeleting(c)}><Trash2 className="h-4 w-4" /></Button>}
              </Card></li>
            ))}
          </ul>
        )}

      <Dialog open={adding} onOpenChange={setAdding} title="Add database connection" description="The password is encrypted at rest and never returned by the API.">
        <ConnectionForm submitting={create.isPending} error={create.error ? (create.error instanceof ApiError ? create.error.message : 'Could not save connection') : null}
          onSubmit={(v) => create.mutate(v)} />
      </Dialog>
      <ConfirmDialog open={!!deleting} onOpenChange={(o) => !o && setDeleting(null)} title={`Delete ${deleting?.name ?? ''}?`}
        description="Saved queries and history that reference this connection will no longer be able to run." loading={del.isPending}
        onConfirm={() => deleting && del.mutate(deleting)} />
    </div>
  )
}
