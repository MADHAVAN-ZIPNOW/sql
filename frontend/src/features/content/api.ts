import { api, apiBlob } from '@/lib/api'
import type { QueryResult } from '@/features/query/api'

// ---------- history ----------
export type HistoryStatus = 'success' | 'error' | 'blocked' | 'timeout'
export interface HistoryItem {
  id: string; connection_id: string; connection_name: string; user_id: string; user_name: string; user_email: string
  question: string | null; sql_text: string; source: 'ai' | 'manual'; status: HistoryStatus; error_code: string | null
  duration_ms: number | null; row_count: number | null; created_at: string
}
export interface HistoryPage { items: HistoryItem[]; total: number; limit: number; offset: number }
export interface HistoryParams { scope: 'mine' | 'all'; connection_id?: string; status?: string; source?: string; q?: string; limit: number; offset: number }

function qs(p: object): string {
  const u = new URLSearchParams()
  for (const [k, v] of Object.entries(p)) if (v !== undefined && v !== '' && v !== null && v !== false) u.set(k, String(v))
  const s = u.toString()
  return s ? `?${s}` : ''
}
export const listHistory = (p: HistoryParams) => api<HistoryPage>(`/query-history${qs(p)}`)
export const deleteHistory = (id: string) => api<void>(`/query-history/${id}`, { method: 'DELETE' })

// ---------- saved queries ----------
export type Visibility = 'private' | 'shared' | 'org'
export interface SavedQuery {
  id: string; title: string; description: string; sql: string; connection_id: string; folder_id: string | null; tags: string[]
  visibility: Visibility; author_id: string; author_name: string; is_owner: boolean; can_edit: boolean; created_at: string; updated_at: string
}
export interface SavedQueryInput { title: string; description?: string; sql: string; connection_id: string; folder_id?: string | null; tags?: string[]; visibility?: Visibility }
export interface SavedQueryPatch { title?: string; description?: string; sql?: string; folder_id?: string | null; move_to_root?: boolean; tags?: string[]; visibility?: Visibility }
export interface Folder { id: string; name: string; parent_id: string | null; owner_id: string }
export interface Share { user_id: string; user_name: string; user_email: string; can_edit: boolean }
export interface SavedFilters { scope?: 'all' | 'mine'; q?: string; folder_id?: string; root_only?: boolean; tag?: string }

export const listSaved = (f: SavedFilters = {}) => api<SavedQuery[]>(`/saved-queries${qs(f)}`)
export const createSaved = (b: SavedQueryInput) => api<SavedQuery>('/saved-queries', { method: 'POST', json: b })
export const updateSaved = (id: string, b: SavedQueryPatch) => api<SavedQuery>(`/saved-queries/${id}`, { method: 'PATCH', json: b })
export const deleteSaved = (id: string) => api<void>(`/saved-queries/${id}`, { method: 'DELETE' })
export const listFolders = () => api<Folder[]>('/saved-queries/folders')
export const createFolder = (name: string, parent_id: string | null = null) => api<Folder>('/saved-queries/folders', { method: 'POST', json: { name, parent_id } })
export const deleteFolder = (id: string) => api<void>(`/saved-queries/folders/${id}`, { method: 'DELETE' })
export const getShares = (id: string) => api<Share[]>(`/saved-queries/${id}/shares`)
export const putShares = (id: string, shares: { user_id: string; can_edit: boolean }[]) => api<Share[]>(`/saved-queries/${id}/shares`, { method: 'PUT', json: { shares } })

// ---------- dashboards ----------
export type ChartType = 'bar' | 'line' | 'area' | 'pie' | 'number' | 'table'
export interface ChartConfig { x: string | null; y: string[]; stacked: boolean }
export interface DashboardSummary { id: string; name: string; description: string; owner_id: string; owner_name: string; is_owner: boolean; widget_count: number; updated_at: string }
export interface Widget { id: string; saved_query_id: string; saved_query_title: string; connection_id: string; title: string; chart_type: ChartType; chart_config: ChartConfig; position: number }
export interface Dashboard extends DashboardSummary { widgets: Widget[] }
export interface WidgetData { widget_id: string; status: 'ok' | 'error'; result: QueryResult | null; error: string | null }

export const listDashboards = () => api<DashboardSummary[]>('/dashboards')
export const getDashboard = (id: string) => api<Dashboard>(`/dashboards/${id}`)
export const createDashboard = (name: string, description = '') => api<Dashboard>('/dashboards', { method: 'POST', json: { name, description } })
export const deleteDashboard = (id: string) => api<void>(`/dashboards/${id}`, { method: 'DELETE' })
export const addWidget = (id: string, b: { saved_query_id: string; title: string; chart_type: ChartType; chart_config: ChartConfig }) =>
  api<Widget>(`/dashboards/${id}/widgets`, { method: 'POST', json: b })
export const deleteWidget = (id: string, wid: string) => api<void>(`/dashboards/${id}/widgets/${wid}`, { method: 'DELETE' })
export const getDashboardData = (id: string) => api<WidgetData[]>(`/dashboards/${id}/data`)

// ---------- export ----------
export async function exportCsv(connectionId: string, sql: string): Promise<{ blob: Blob; truncated: boolean; rows: number }> {
  const { blob, headers } = await apiBlob(`/connections/${connectionId}/query/export`, { method: 'POST', json: { sql } })
  return { blob, truncated: headers.get('x-truncated') === 'true', rows: Number(headers.get('x-row-count') ?? 0) }
}

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
