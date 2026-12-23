import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Plus, RefreshCw, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { toast } from 'sonner'
import { EmptyState, ErrorState } from '@/components/shared/states'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/misc'
import { ResultChart } from '@/features/charts/ResultChart'
import { useAuth } from '@/features/auth/AuthContext'
import { deleteDashboard, deleteWidget, getDashboard, getDashboardData, type Widget, type WidgetData } from '@/features/content/api'
import { AddWidgetDialog } from '@/features/content/AddWidgetDialog'
import { ApiError } from '@/lib/api'

function WidgetCard({ w, data, loading, owner, onDelete }: { w: Widget; data?: WidgetData; loading: boolean; owner: boolean; onDelete: () => void }) {
  return (
    <section aria-label={w.title} className="space-y-2 rounded-lg border bg-card p-4">
      <div className="flex items-start gap-2">
        <div className="mr-auto"><h2 className="font-medium">{w.title}</h2><p className="text-xs text-muted-foreground">{w.saved_query_title}</p></div>
        {owner && <Button variant="ghost" size="icon" aria-label={`Remove ${w.title}`} onClick={onDelete}><Trash2 className="h-4 w-4" /></Button>}
      </div>
      {loading || !data ? <Skeleton className="h-40" aria-busy="true" />
        : data.status === 'error' ? <p role="alert" className="rounded-md border border-destructive/40 p-3 text-sm">This widget could not load: {data.error}</p>
        : (
          <>
            <ResultChart input={{ columns: data.result!.columns, rows: data.result!.rows }} type={w.chart_type} config={w.chart_config} height={220} title={w.title} />
            {data.result!.truncated && <p role="status" className="text-xs text-amber-700 dark:text-amber-400">Showing the first {data.result!.row_count} rows only.</p>}
          </>
        )}
    </section>
  )
}

export default function DashboardPage() {
  const { id = '' } = useParams()
  const { can } = useAuth()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [adding, setAdding] = useState(false)
  const [removing, setRemoving] = useState<Widget | null>(null)
  const [deleting, setDeleting] = useState(false)
  const dash = useQuery({ queryKey: ['dashboard', id], queryFn: () => getDashboard(id), retry: false })
  const data = useQuery({ queryKey: ['dashboard-data', id], queryFn: () => getDashboardData(id), enabled: dash.isSuccess && dash.data.widgets.length > 0, retry: false })
  const refetchAll = () => { void qc.invalidateQueries({ queryKey: ['dashboard', id] }); void qc.invalidateQueries({ queryKey: ['dashboard-data', id] }) }
  const fail = (m: string) => (e: unknown) => toast.error(e instanceof ApiError ? e.message : m)
  const rm = useMutation({ mutationFn: (wid: string) => deleteWidget(id, wid), onSuccess: () => { setRemoving(null); refetchAll() }, onError: fail('Could not remove the widget') })
  const del = useMutation({ mutationFn: () => deleteDashboard(id), onSuccess: () => { void qc.invalidateQueries({ queryKey: ['dashboards'] }); void navigate('/dashboards') }, onError: fail('Could not delete the dashboard') })

  if (dash.isPending) return <Skeleton className="h-64" aria-busy="true" />
  if (dash.isError) {
    const missing = dash.error instanceof ApiError && dash.error.status === 404
    return <ErrorState message={missing ? 'This dashboard does not exist or you do not have access to it.' : 'Could not load the dashboard.'} onRetry={missing ? undefined : () => void dash.refetch()} />
  }
  const d = dash.data
  const owner = d.is_owner && can('dashboard:write')
  const byWidget = new Map((data.data ?? []).map((x) => [x.widget_id, x]))

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <Link to="/dashboards" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="h-3.5 w-3.5" />All dashboards</Link>
      <div className="flex flex-wrap items-center gap-3">
        <div className="mr-auto"><h1 className="text-2xl font-semibold tracking-tight">{d.name}</h1>{d.description && <p className="text-sm text-muted-foreground">{d.description}</p>}</div>
        <Button variant="outline" size="sm" onClick={refetchAll} loading={data.isFetching}><RefreshCw className="h-3.5 w-3.5" />Refresh</Button>
        {owner && <Button size="sm" onClick={() => setAdding(true)}><Plus className="h-3.5 w-3.5" />Add widget</Button>}
        {owner && <Button size="sm" variant="ghost" aria-label="Delete dashboard" onClick={() => setDeleting(true)}><Trash2 className="h-4 w-4" /></Button>}
      </div>
      {data.isError && <ErrorState message="Could not load the dashboard data." onRetry={() => void data.refetch()} />}
      {d.widgets.length === 0 ? (
        <EmptyState icon={<Plus className="h-8 w-8" />} title="This dashboard is empty" description={owner ? 'Add a widget built from one of your saved queries.' : 'The owner has not added any widgets yet.'} />
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          {d.widgets.map((w) => <WidgetCard key={w.id} w={w} data={byWidget.get(w.id)} loading={data.isPending} owner={owner} onDelete={() => setRemoving(w)} />)}
        </div>
      )}
      {adding && <AddWidgetDialog dashboardId={id} onClose={() => setAdding(false)} />}
      <ConfirmDialog open={!!removing} onOpenChange={(o) => !o && setRemoving(null)} title="Remove widget?" description={`“${removing?.title ?? ''}” will be removed from this dashboard. The saved query is kept.`} confirmLabel="Remove" loading={rm.isPending} onConfirm={() => removing && rm.mutate(removing.id)} />
      <ConfirmDialog open={deleting} onOpenChange={setDeleting} title="Delete dashboard?" description="The dashboard and its widgets are removed for everyone. Saved queries are kept." loading={del.isPending} onConfirm={() => del.mutate()} />
    </div>
  )
}
