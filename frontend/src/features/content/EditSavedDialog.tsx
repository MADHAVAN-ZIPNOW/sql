import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/misc'
import { Select } from '@/components/ui/select'
import { useAuth } from '@/features/auth/AuthContext'
import { listMembers } from '@/features/organizations/api'
import { ApiError } from '@/lib/api'
import { getShares, listFolders, putShares, updateSaved, type SavedQuery, type Visibility } from './api'

export function EditSavedDialog({ query, onClose }: { query: SavedQuery; onClose: () => void }) {
  const { me } = useAuth()
  const qc = useQueryClient()
  const owner = query.is_owner
  const [title, setTitle] = useState(query.title)
  const [description, setDescription] = useState(query.description)
  const [tags, setTags] = useState(query.tags.join(', '))
  const [visibility, setVisibility] = useState<Visibility>(query.visibility)
  const [folder, setFolder] = useState(query.folder_id ?? '')
  const [picked, setPicked] = useState<Record<string, boolean> | null>(null)  // user_id -> can_edit, for people with access
  const folders = useQuery({ queryKey: ['folders'], queryFn: listFolders })
  const members = useQuery({ queryKey: ['members', me?.active_organization_id], queryFn: () => listMembers(me!.active_organization_id!), enabled: owner && !!me?.active_organization_id })
  const shares = useQuery({ queryKey: ['shares', query.id], queryFn: () => getShares(query.id), enabled: owner })
  const current = picked ?? Object.fromEntries((shares.data ?? []).map((s) => [s.user_id, s.can_edit]))
  const others = (members.data ?? []).filter((m) => m.user_id !== me?.id && m.status === 'active')

  const save = useMutation({
    mutationFn: async () => {
      await updateSaved(query.id, {
        title: title.trim(), description, tags: tags.split(',').map((t) => t.trim()).filter(Boolean),
        ...(owner ? { visibility, ...(folder ? { folder_id: folder } : { move_to_root: true }) } : {}),
      })
      if (owner && visibility === 'shared') await putShares(query.id, Object.entries(current).map(([user_id, can_edit]) => ({ user_id, can_edit })))
    },
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['saved'] }); void qc.invalidateQueries({ queryKey: ['shares', query.id] }); toast.success('Saved query updated'); onClose() },
  })
  const toggle = (uid: string) => { const n = { ...current }; if (uid in n) delete n[uid]; else n[uid] = false; setPicked(n) }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title="Query details" description={owner ? 'Change how this query is organized and who can use it.' : 'You can edit the title, description and tags of this shared query.'}>
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (title.trim()) save.mutate() }}>
        <div className="space-y-1"><Label htmlFor="ed-title">Title</Label><Input id="ed-title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} /></div>
        <div className="space-y-1"><Label htmlFor="ed-desc">Description</Label><Input id="ed-desc" value={description} maxLength={2000} onChange={(e) => setDescription(e.target.value)} /></div>
        <div className="space-y-1"><Label htmlFor="ed-tags">Tags (comma separated)</Label><Input id="ed-tags" value={tags} onChange={(e) => setTags(e.target.value)} /></div>
        {owner && (
          <>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1"><Label htmlFor="ed-vis">Who can see it</Label>
                <Select id="ed-vis" value={visibility} onChange={(e) => setVisibility(e.target.value as Visibility)}>
                  <option value="private">Only me</option><option value="shared">Specific people</option><option value="org">Everyone in the organization</option></Select></div>
              <div className="space-y-1"><Label htmlFor="ed-folder">Folder</Label>
                <Select id="ed-folder" value={folder} onChange={(e) => setFolder(e.target.value)}>
                  <option value="">(none)</option>{folders.data?.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</Select></div>
            </div>
            {visibility === 'shared' && (
              <fieldset className="space-y-1 rounded-md border p-3">
                <legend className="px-1 text-sm font-medium">Share with</legend>
                {members.isPending ? <p className="text-sm text-muted-foreground">Loading people…</p> : others.length === 0 ? <p className="text-sm text-muted-foreground">There is nobody else in this organization yet.</p> : (
                  <ul className="max-h-48 space-y-1 overflow-y-auto">
                    {others.map((m) => (
                      <li key={m.user_id} className="flex items-center gap-3 text-sm">
                        <label className="flex flex-1 items-center gap-2"><input type="checkbox" checked={m.user_id in current} onChange={() => toggle(m.user_id)} />{m.full_name} <span className="text-xs text-muted-foreground">{m.email}</span></label>
                        <label className="flex items-center gap-1.5 text-xs"><input type="checkbox" disabled={!(m.user_id in current)} checked={current[m.user_id] === true} onChange={(e) => setPicked({ ...current, [m.user_id]: e.target.checked })} aria-label={`${m.full_name} can edit`} />Can edit</label>
                      </li>
                    ))}
                  </ul>
                )}
              </fieldset>
            )}
          </>
        )}
        {save.isError && <p role="alert" className="text-sm text-destructive">{save.error instanceof ApiError ? save.error.message : 'Could not save the changes.'}</p>}
        <div className="flex justify-end gap-2 pt-2"><Button type="button" variant="outline" onClick={onClose}>Cancel</Button><Button type="submit" loading={save.isPending} disabled={!title.trim()}>Save changes</Button></div>
      </form>
    </Dialog>
  )
}
