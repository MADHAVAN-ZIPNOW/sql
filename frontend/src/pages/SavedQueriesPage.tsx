import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { BookMarked, Building2, FolderPlus, Folder as FolderIcon, Lock, Pencil, Play, Trash2, Users } from 'lucide-react'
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
import { createFolder, deleteFolder, deleteSaved, listFolders, listSaved, type SavedQuery, type Visibility } from '@/features/content/api'
import { EditSavedDialog } from '@/features/content/EditSavedDialog'
import { ApiError } from '@/lib/api'
import { useDebounced } from '@/lib/useDebounced'

const VIS: Record<Visibility, { label: string; icon: typeof Lock }> = {
  private: { label: 'Only me', icon: Lock }, shared: { label: 'Shared', icon: Users }, org: { label: 'Organization', icon: Building2 },
}
type FolderSel = 'all' | 'root' | string

export default function SavedQueriesPage() {
  const { can, me } = useAuth()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [sel, setSel] = useState<FolderSel>('all')
  const [search, setSearch] = useState('')
  const [tag, setTag] = useState('')
  const [scope, setScope] = useState<'all' | 'mine'>('all')
  const [newFolder, setNewFolder] = useState('')
  const [editing, setEditing] = useState<SavedQuery | null>(null)
  const [deleting, setDeleting] = useState<SavedQuery | null>(null)
  const [deletingFolder, setDeletingFolder] = useState(false)
  const q = useDebounced(search.trim(), 400)
  const write = can('saved_query:write')
  const filters = { scope, q, tag, ...(sel === 'root' ? { root_only: true } : sel !== 'all' ? { folder_id: sel } : {}) }
  const list = useQuery({ queryKey: ['saved', filters], queryFn: () => listSaved(filters) })
  const folders = useQuery({ queryKey: ['folders'], queryFn: listFolders })
  const folder = folders.data?.find((f) => f.id === sel)
  const refresh = () => { void qc.invalidateQueries({ queryKey: ['saved'] }); void qc.invalidateQueries({ queryKey: ['folders'] }) }
  const fail = (m: string) => (e: unknown) => toast.error(e instanceof ApiError ? e.message : m)

  const addFolder = useMutation({ mutationFn: () => createFolder(newFolder.trim()), onSuccess: (f) => { setNewFolder(''); setSel(f.id); refresh() }, onError: fail('Could not create the folder') })
  const delFolder = useMutation({ mutationFn: () => deleteFolder(sel), onSuccess: () => { setDeletingFolder(false); setSel('all'); refresh(); toast.success('Folder deleted; its queries were kept') }, onError: (e) => { setDeletingFolder(false); fail('Could not delete the folder')(e) } })
  const delQuery = useMutation({ mutationFn: (id: string) => deleteSaved(id), onSuccess: () => { setDeleting(null); refresh(); toast.success('Saved query deleted') }, onError: fail('Could not delete the query') })

  const open = (s: SavedQuery) => void navigate(`/editor?connection=${s.connection_id}`, { state: { sql: s.sql, saved: { id: s.id, title: s.title, canEdit: s.can_edit } } })
  const item = (id: FolderSel, label: string, icon = <FolderIcon className="h-4 w-4" aria-hidden />) => (
    <li key={id}><button onClick={() => setSel(id)} aria-current={sel === id ? 'true' : undefined}
      className={'flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-sm ' + (sel === id ? 'bg-accent font-medium' : 'hover:bg-muted')}>{icon}<span className="truncate">{label}</span></button></li>
  )

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <h1 className="text-2xl font-semibold tracking-tight">Saved Queries</h1>
      <div className="grid gap-4 md:grid-cols-[14rem_1fr]">
        <aside aria-label="Folders" className="space-y-2">
          <ul className="space-y-0.5">{item('all', 'All queries', <BookMarked className="h-4 w-4" aria-hidden />)}{item('root', 'Unfiled')}{folders.data?.map((f) => item(f.id, f.name))}</ul>
          {write && (
            <form className="flex gap-1" onSubmit={(e) => { e.preventDefault(); if (newFolder.trim()) addFolder.mutate() }}>
              <Input aria-label="New folder name" placeholder="New folder" value={newFolder} maxLength={120} onChange={(e) => setNewFolder(e.target.value)} />
              <Button type="submit" variant="outline" size="icon" aria-label="Create folder" loading={addFolder.isPending} disabled={!newFolder.trim()}><FolderPlus className="h-4 w-4" /></Button>
            </form>
          )}
          {folder && folder.owner_id === me?.id && <Button variant="ghost" size="sm" className="w-full justify-start text-destructive" onClick={() => setDeletingFolder(true)}><Trash2 className="h-3.5 w-3.5" />Delete this folder</Button>}
        </aside>

        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <Input aria-label="Search saved queries" className="w-64" placeholder="Search title, description or SQL…" value={search} onChange={(e) => setSearch(e.target.value)} />
            <Input aria-label="Filter by tag" className="w-36" placeholder="Tag" value={tag} onChange={(e) => setTag(e.target.value)} />
            <Select aria-label="Whose queries" className="w-44" value={scope} onChange={(e) => setScope(e.target.value as 'all' | 'mine')}><option value="all">Everything I can see</option><option value="mine">Created by me</option></Select>
          </div>
          {list.isPending ? <Skeleton className="h-40" aria-busy="true" />
            : list.isError ? <ErrorState message="Could not load saved queries." onRetry={() => void list.refetch()} />
            : list.data.length === 0 ? <EmptyState icon={<BookMarked className="h-8 w-8" />} title={q || tag || sel !== 'all' ? 'No matching queries' : 'No saved queries yet'} description={write ? 'Run a query in the SQL editor and press Save to keep it here.' : 'Queries shared with you will appear here.'} />
            : (
              <ul className="space-y-3">
                {list.data.map((s) => {
                  const V = VIS[s.visibility]
                  return (
                    <li key={s.id} className="rounded-lg border p-4">
                      <article aria-label={s.title} className="space-y-2">
                        <div className="flex flex-wrap items-start gap-2">
                          <div className="mr-auto"><h2 className="font-medium">{s.title}</h2>{s.description && <p className="text-sm text-muted-foreground">{s.description}</p>}</div>
                          <Badge className="gap-1"><V.icon className="h-3 w-3" aria-hidden />{V.label}</Badge>
                        </div>
                        <pre className="line-clamp-3 overflow-hidden whitespace-pre-wrap rounded-md bg-muted/50 p-2 font-mono text-xs">{s.sql}</pre>
                        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                          {s.tags.map((t) => <button key={t} className="rounded-full border px-2 py-0.5 hover:bg-muted" onClick={() => setTag(t)} aria-label={`Filter by tag ${t}`}>#{t}</button>)}
                          <span className="ml-auto">{s.is_owner ? 'You' : s.author_name} · {new Date(s.updated_at).toLocaleDateString()}</span>
                        </div>
                        <div className="flex gap-2">
                          {can('query:execute') && <Button size="sm" onClick={() => open(s)}><Play className="h-3.5 w-3.5" />Open in editor</Button>}
                          {write && s.can_edit && <Button size="sm" variant="outline" onClick={() => setEditing(s)}><Pencil className="h-3.5 w-3.5" />Details{s.is_owner ? ' & sharing' : ''}</Button>}
                          {write && s.is_owner && <Button size="sm" variant="ghost" aria-label={`Delete ${s.title}`} onClick={() => setDeleting(s)}><Trash2 className="h-4 w-4" /></Button>}
                        </div>
                      </article>
                    </li>
                  )
                })}
              </ul>
            )}
        </div>
      </div>
      {editing && <EditSavedDialog query={editing} onClose={() => setEditing(null)} />}
      <ConfirmDialog open={!!deleting} onOpenChange={(o) => !o && setDeleting(null)} title="Delete saved query?" description={`“${deleting?.title ?? ''}” will be removed for everyone, along with any dashboard widgets that use it.`} loading={delQuery.isPending} onConfirm={() => deleting && delQuery.mutate(deleting.id)} />
      <ConfirmDialog open={deletingFolder} onOpenChange={setDeletingFolder} title="Delete folder?" description="Queries in this folder are kept and move to Unfiled." loading={delFolder.isPending} onConfirm={() => delFolder.mutate()} />
    </div>
  )
}
