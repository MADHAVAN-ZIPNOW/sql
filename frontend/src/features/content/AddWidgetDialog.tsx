import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/misc'
import { Select } from '@/components/ui/select'
import { ChartPanel, type ChartState } from '@/features/charts/ChartPanel'
import { problem, suggestConfig, suggestType } from '@/features/charts/chartData'
import { describeQueryError, executeSql, type QueryResult } from '@/features/query/api'
import { ApiError } from '@/lib/api'
import { addWidget, listSaved } from './api'

export function AddWidgetDialog({ dashboardId, onClose }: { dashboardId: string; onClose: () => void }) {
  const qc = useQueryClient()
  const saved = useQuery({ queryKey: ['saved', { scope: 'all' }], queryFn: () => listSaved({ scope: 'all' }) })
  const [queryId, setQueryId] = useState('')
  const [title, setTitle] = useState('')
  const [result, setResult] = useState<QueryResult | null>(null)
  const [chart, setChart] = useState<ChartState | null>(null)
  const sq = saved.data?.find((s) => s.id === queryId)

  const preview = useMutation({
    mutationFn: () => executeSql(sq!.connection_id, sq!.sql),
    onSuccess: (r) => { const input = { columns: r.columns, rows: r.rows }; const config = suggestConfig(input); setResult(r); setChart({ type: suggestType(input, config), config }) },
  })
  const add = useMutation({
    mutationFn: () => addWidget(dashboardId, { saved_query_id: queryId, title: title.trim(), chart_type: chart!.type, chart_config: chart!.config }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['dashboard', dashboardId] }); void qc.invalidateQueries({ queryKey: ['dashboard-data', dashboardId] }); toast.success('Widget added'); onClose() },
  })
  const pick = (id: string) => { setQueryId(id); setResult(null); setChart(null); setTitle(saved.data?.find((s) => s.id === id)?.title ?? '') }
  const invalid = chart && result ? problem(chart.type, { columns: result.columns, rows: result.rows }, chart.config) : null
  const err = preview.error ? describeQueryError(preview.error).message : add.error instanceof ApiError ? add.error.message : null

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title="Add widget" description="Choose a saved query, preview it and pick how to draw it.">
      <div className="space-y-3">
        <div className="space-y-1"><Label htmlFor="w-query">Saved query</Label>
          <Select id="w-query" value={queryId} onChange={(e) => pick(e.target.value)}>
            <option value="">Select a query…</option>{saved.data?.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
          </Select>
          {saved.data?.length === 0 && <p className="text-xs text-muted-foreground">You have no saved queries yet. Save one from the SQL editor first.</p>}
        </div>
        {sq && <div className="space-y-1"><Label htmlFor="w-title">Widget title</Label><Input id="w-title" value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} /></div>}
        {sq && !result && <Button variant="outline" loading={preview.isPending} onClick={() => preview.mutate()}>Preview data</Button>}
        {result && chart && <ChartPanel input={{ columns: result.columns, rows: result.rows }} state={chart} onChange={setChart} height={220} />}
        {err && <p role="alert" className="text-sm text-destructive">{err}</p>}
        <div className="flex justify-end gap-2 pt-2">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button loading={add.isPending} disabled={!result || !chart || !title.trim() || !!invalid} onClick={() => add.mutate()}>Add to dashboard</Button>
        </div>
      </div>
    </Dialog>
  )
}
