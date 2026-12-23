import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { LayoutGrid, Plus } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { EmptyState, ErrorState } from '@/components/shared/states'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label, Skeleton } from '@/components/ui/misc'
import { useAuth } from '@/features/auth/AuthContext'
import { createDashboard, listDashboards } from '@/features/content/api'
import { ApiError } from '@/lib/api'

export default function DashboardsPage() {
  const { can } = useAuth()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const list = useQuery({ queryKey: ['dashboards'], queryFn: listDashboards })
  const create = useMutation({
    mutationFn: () => createDashboard(name.trim(), description),
    onSuccess: (d) => { void qc.invalidateQueries({ queryKey: ['dashboards'] }); setOpen(false); setName(''); setDescription(''); void navigate(`/dashboards/${d.id}`) },
  })
  const write = can('dashboard:write')

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <div className="flex items-center gap-3">
        <h1 className="mr-auto text-2xl font-semibold tracking-tight">Dashboards</h1>
        {write && <Button onClick={() => setOpen(true)}><Plus className="h-4 w-4" />New dashboard</Button>}
      </div>
      {list.isPending ? <Skeleton className="h-40" aria-busy="true" />
        : list.isError ? <ErrorState message="Could not load dashboards." onRetry={() => void list.refetch()} />
        : list.data.length === 0 ? <EmptyState icon={<LayoutGrid className="h-8 w-8" />} title="No dashboards yet" description={write ? 'Create a dashboard and add charts built from your saved queries.' : 'Dashboards created by your team will appear here.'} />
        : (
          <ul className="grid gap-3 sm:grid-cols-2">
            {list.data.map((d) => (
              <li key={d.id}>
                <Link to={`/dashboards/${d.id}`} className="block rounded-lg border p-4 hover:bg-muted/50">
                  <h2 className="font-medium">{d.name}</h2>
                  {d.description && <p className="text-sm text-muted-foreground">{d.description}</p>}
                  <p className="mt-2 text-xs text-muted-foreground">{d.widget_count} {d.widget_count === 1 ? 'widget' : 'widgets'} · {d.is_owner ? 'You' : d.owner_name}</p>
                </Link>
              </li>
            ))}
          </ul>
        )}
      <Dialog open={open} onOpenChange={setOpen} title="New dashboard" description="Everyone in your organization can view it; only you can change it.">
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (name.trim()) create.mutate() }}>
          <div className="space-y-1"><Label htmlFor="d-name">Name</Label><Input id="d-name" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} autoFocus /></div>
          <div className="space-y-1"><Label htmlFor="d-desc">Description</Label><Input id="d-desc" value={description} maxLength={500} onChange={(e) => setDescription(e.target.value)} /></div>
          {create.isError && <p role="alert" className="text-sm text-destructive">{create.error instanceof ApiError ? create.error.message : 'Could not create the dashboard.'}</p>}
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => setOpen(false)}>Cancel</Button><Button type="submit" loading={create.isPending} disabled={!name.trim()}>Create</Button></div>
        </form>
      </Dialog>
    </div>
  )
}
