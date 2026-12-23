import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { toast } from 'sonner'
import { Dialog } from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/misc'
import { Select } from '@/components/ui/select'
import { ApiError } from '@/lib/api'
import { createSaved, listFolders, updateSaved, type SavedQuery, type Visibility } from './api'

export interface ExistingQuery { id: string; title: string; canEdit: boolean }

function message(e: unknown): string {
  if (e instanceof ApiError && e.code === 'QUERY_REJECTED') {
    const issues = (e.details.issues as { message: string }[] | undefined) ?? []
    return 'Only read-only SELECT queries can be saved. ' + issues.map((i) => i.message).join(' ')
  }
  return e instanceof ApiError ? e.message : 'Could not save the query.'
}

export function SaveQueryDialog({ open, onOpenChange, sql, connectionId, existing, onSaved }: {
  open: boolean; onOpenChange: (o: boolean) => void; sql: string; connectionId: string; existing?: ExistingQuery | null; onSaved?: (q: SavedQuery) => void
}) {
  const qc = useQueryClient()
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [tags, setTags] = useState('')
  const [visibility, setVisibility] = useState<Visibility>('private')
  const [folder, setFolder] = useState('')
  const [update, setUpdate] = useState(true)
  const [touched, setTouched] = useState(false)
  const folders = useQuery({ queryKey: ['folders'], queryFn: listFolders, enabled: open })
  const updating = !!existing?.canEdit && update

  const save = useMutation({
    mutationFn: () => updating
      ? updateSaved(existing!.id, { sql })
      : createSaved({ title: title.trim(), description, sql, connection_id: connectionId, folder_id: folder || null, visibility,
          tags: tags.split(',').map((t) => t.trim()).filter(Boolean) }),
    onSuccess: (q) => { void qc.invalidateQueries({ queryKey: ['saved'] }); toast.success(updating ? 'Saved query updated' : 'Query saved'); onSaved?.(q); onOpenChange(false) },
  })
  const titleError = !updating && touched && !title.trim() ? 'Title is required' : null
  const submit = (e: React.FormEvent) => { e.preventDefault(); setTouched(true); if (updating || title.trim()) save.mutate() }

  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={updating ? 'Update saved query' : 'Save query'}
      description={updating ? `Replace the SQL of “${existing!.title}” with the current editor text.` : 'Saved queries can be shared with your team and used on dashboards.'}>
      <form onSubmit={submit} className="space-y-3">
        {existing?.canEdit && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={update} onChange={(e) => setUpdate(e.target.checked)} />Update “{existing.title}” instead of saving a new copy</label>}
        {!updating && (<>
          <div className="space-y-1"><Label htmlFor="sq-title">Title</Label>
            <Input id="sq-title" value={title} maxLength={200} aria-invalid={!!titleError} onChange={(e) => setTitle(e.target.value)} autoFocus />
            {titleError && <p role="alert" className="text-xs text-destructive">{titleError}</p>}</div>
          <div className="space-y-1"><Label htmlFor="sq-desc">Description</Label><Input id="sq-desc" value={description} maxLength={2000} onChange={(e) => setDescription(e.target.value)} /></div>
          <div className="space-y-1"><Label htmlFor="sq-tags">Tags (comma separated)</Label><Input id="sq-tags" value={tags} onChange={(e) => setTags(e.target.value)} placeholder="finance, monthly" /></div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1"><Label htmlFor="sq-vis">Who can see it</Label>
              <Select id="sq-vis" value={visibility} onChange={(e) => setVisibility(e.target.value as Visibility)}>
                <option value="private">Only me</option><option value="org">Everyone in the organization</option></Select></div>
            <div className="space-y-1"><Label htmlFor="sq-folder">Folder</Label>
              <Select id="sq-folder" value={folder} onChange={(e) => setFolder(e.target.value)}>
                <option value="">(none)</option>{folders.data?.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</Select></div>
          </div>
        </>)}
        {save.isError && <p role="alert" className="text-sm text-destructive">{message(save.error)}</p>}
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button type="submit" loading={save.isPending}>{updating ? 'Update' : 'Save'}</Button>
        </div>
      </form>
    </Dialog>
  )
}
