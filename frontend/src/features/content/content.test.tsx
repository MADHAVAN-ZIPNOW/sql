import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { setAccessToken } from '@/lib/api'
import { renderApp } from '@/test/render'
import { server } from '@/test/server'
import type { Dashboard, HistoryItem, SavedQuery, Widget, WidgetData } from './api'

vi.mock('@/features/query/SqlEditor', () => ({
  default: ({ value, onChange }: { value: string; onChange: (v: string) => void }) => <textarea aria-label="SQL editor" value={value} onChange={(e) => onChange(e.target.value)} />,
}))

const ME = (perms: string[], id = 'u1') => ({ id, email: 'a@example.com', full_name: 'Alice', email_verified: true, mfa_enabled: false, is_super_admin: false,
  active_organization_id: 'o1', organizations: [{ id: 'o1', name: 'Acme', slug: 'acme', role: 'analyst' }], permissions: perms })
const CONN = { id: 'c1', name: 'Shop', engine: 'postgresql', host: 'h', port: 5432, database_name: 'shop', username: 'u', ssl_mode: 'require',
  workspace_id: null, allow_writes: false, max_rows: 1000, timeout_seconds: 30, status: 'healthy', last_checked_at: null, created_at: '2026-01-01T00:00:00Z' }
const READ = ['query:execute', 'history:read', 'saved_query:read', 'saved_query:write', 'dashboard:read', 'dashboard:write', 'connection:read']
const base = (perms = READ, id = 'u1') => [
  http.post('/api/v1/auth/refresh', () => HttpResponse.json({ access_token: 'tok' })),
  http.get('/api/v1/auth/me', () => HttpResponse.json(ME(perms, id))),
  http.get('/api/v1/connections', () => HttpResponse.json([CONN])),
]
const H = (over: Partial<HistoryItem> = {}): HistoryItem => ({ id: 'h1', connection_id: 'c1', connection_name: 'Shop', user_id: 'u1', user_name: 'Alice', user_email: 'a@example.com',
  question: null, sql_text: 'select 1', source: 'manual', status: 'success', error_code: null, duration_ms: 5, row_count: 1, created_at: '2026-03-01T10:00:00Z', ...over })
const SQ = (over: Partial<SavedQuery> = {}): SavedQuery => ({ id: 's1', title: 'Monthly revenue', description: 'by month', sql: 'select 1', connection_id: 'c1', folder_id: null, tags: ['finance'],
  visibility: 'private', author_id: 'u1', author_name: 'Alice', is_owner: true, can_edit: true, created_at: '2026-03-01T10:00:00Z', updated_at: '2026-03-01T10:00:00Z', ...over })
const CFG = { x: 'region', y: ['revenue'], stacked: false }
const W = (over: Partial<Widget> = {}): Widget => ({ id: 'w1', saved_query_id: 's1', saved_query_title: 'Monthly revenue', connection_id: 'c1', title: 'Revenue', chart_type: 'bar', chart_config: CFG, position: 0, ...over })
const D = (over: Partial<Dashboard> = {}): Dashboard => ({ id: 'd1', name: 'Sales', description: 'Weekly', owner_id: 'u1', owner_name: 'Alice', is_owner: true, widget_count: 1, updated_at: '2026-03-01T10:00:00Z', widgets: [W()], ...over })
const RESULT = { connection_id: 'c1', columns: [{ name: 'region', type: 'text' }, { name: 'revenue', type: 'numeric' }], rows: [['North', '10'], ['South', '20']], row_count: 2, truncated: false, truncated_reason: null, max_rows: 1000, duration_ms: 3, warnings: [] }
const WD = (over: Partial<WidgetData> = {}): WidgetData => ({ widget_id: 'w1', status: 'ok', result: RESULT, error: null, ...over })
const err = (status: number, code: string, message: string, details: object = {}) => HttpResponse.json({ error: { code, message, details } }, { status })

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }))
afterEach(() => { server.resetHandlers(); setAccessToken(null) })
afterAll(() => server.close())

describe('History page', () => {
  it('lists runs with icon + label status, AI provenance and own-delete only', async () => {
    server.use(...base(), http.get('/api/v1/query-history', () => HttpResponse.json({ limit: 25, offset: 0, total: 3, items: [
      H(), H({ id: 'h2', status: 'blocked', error_code: 'NOT_READ_ONLY', sql_text: 'delete from t', source: 'ai', question: 'remove everything', user_id: 'u2' }), H({ id: 'h3', status: 'timeout', sql_text: 'select slow' })] })))
    renderApp('/history')
    expect(await screen.findByText('delete from t')).toBeInTheDocument()
    const table = within(screen.getByRole('table', { name: 'Query history' }))
    expect(table.getByText('Blocked')).toBeInTheDocument() // the filter <option> says it too, hence the scope
    expect(table.getByText('Timed out')).toBeInTheDocument()
    expect(screen.getByText('Code: NOT_READ_ONLY')).toBeInTheDocument()
    expect(screen.getByText('“remove everything”')).toBeInTheDocument()
    expect(screen.getByText('AI')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'Delete history entry' })).toHaveLength(2) // not for the other user's row
    expect(screen.queryByLabelText('Whose queries')).not.toBeInTheDocument() // needs history:read_all
    expect(screen.getByText('Showing 1–3 of 3')).toBeInTheDocument()
  })
  it('sends filters (debounced search resets paging) and shows an honest empty state', async () => {
    const seen: URLSearchParams[] = []
    server.use(...base([...READ, 'history:read_all']), http.get('/api/v1/query-history', ({ request }) => { seen.push(new URL(request.url).searchParams); return HttpResponse.json({ limit: 25, offset: 0, total: 0, items: [] }) }))
    renderApp('/history')
    expect(await screen.findByText('No queries yet')).toBeInTheDocument()
    await userEvent.selectOptions(screen.getByLabelText('Status'), 'blocked')
    await userEvent.selectOptions(screen.getByLabelText('Whose queries'), 'all')
    await userEvent.type(screen.getByLabelText('Search history'), 'orders')
    expect(await screen.findByText('No matching queries')).toBeInTheDocument()
    await waitFor(() => { const l = seen.at(-1)!; expect(l.get('q')).toBe('orders'); expect(l.get('status')).toBe('blocked'); expect(l.get('scope')).toBe('all') })
  })
  it('paginates', async () => {
    const offsets: string[] = []
    server.use(...base(), http.get('/api/v1/query-history', ({ request }) => {
      const o = new URL(request.url).searchParams.get('offset')!; offsets.push(o)
      return HttpResponse.json({ limit: 25, offset: Number(o), total: 30, items: [H({ id: 'x' + o, sql_text: 'select ' + o })] })
    }))
    renderApp('/history')
    expect(await screen.findByText('Showing 1–1 of 30')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('select 25')).toBeInTheDocument()
    expect(offsets).toEqual(['0', '25'])
  })
  it('opens an AI entry in the editor with its provenance, and deletes after confirmation', async () => {
    let deleted = false
    server.use(...base(), http.get('/api/v1/query-history', () => HttpResponse.json({ limit: 25, offset: 0, total: 1, items: [H({ source: 'ai', question: 'how many?', sql_text: 'select count(*) from t' })] })),
      http.delete('/api/v1/query-history/h1', () => { deleted = true; return new HttpResponse(null, { status: 204 }) }),
      http.post('/api/v1/connections/c1/query/validate', () => HttpResponse.json({ valid: true, kind: 'select', errors: [], warnings: [], tables: [] })))
    const router = renderApp('/history')
    await userEvent.click(await screen.findByRole('button', { name: /^Delete history entry/ }))
    await userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(deleted).toBe(true))
    await userEvent.click(await screen.findByRole('button', { name: /Open query from/ }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/editor'))
    expect(router.state.location.state).toMatchObject({ sql: 'select count(*) from t', source: 'ai', question: 'how many?' })
  })
  it('shows an error with retry instead of an empty page', async () => {
    server.use(...base(), http.get('/api/v1/query-history', () => err(500, 'INTERNAL', 'boom')))
    renderApp('/history')
    expect(await screen.findByText('Could not load your query history.')).toBeInTheDocument()
  })
})

describe('Saved queries page', () => {
  const lists = (items: SavedQuery[]) => [...base(), http.get('/api/v1/saved-queries/folders', () => HttpResponse.json([{ id: 'f1', name: 'Finance', parent_id: null, owner_id: 'u1' }])),
    http.get('/api/v1/saved-queries', () => HttpResponse.json(items))]
  it('shows cards with permissions-aware actions', async () => {
    server.use(...lists([SQ(), SQ({ id: 's2', title: 'Team report', is_owner: false, can_edit: false, author_name: 'Bob', visibility: 'org', tags: [] })]))
    renderApp('/saved')
    const mine = within(await screen.findByRole('article', { name: 'Monthly revenue' }))
    expect(mine.getByRole('button', { name: /Details & sharing/ })).toBeInTheDocument()
    expect(mine.getByRole('button', { name: 'Delete Monthly revenue' })).toBeInTheDocument()
    const theirs = within(screen.getByRole('article', { name: 'Team report' }))
    expect(theirs.queryByRole('button', { name: /Details/ })).not.toBeInTheDocument()
    expect(theirs.queryByRole('button', { name: /Delete/ })).not.toBeInTheDocument()
    expect(theirs.getByRole('button', { name: 'Open in editor' })).toBeInTheDocument()
    expect(await screen.findByText('Finance')).toBeInTheDocument()
  })
  it('opens a query in the editor remembering which saved query it came from', async () => {
    server.use(...lists([SQ()]), http.post('/api/v1/connections/c1/query/validate', () => HttpResponse.json({ valid: true, kind: 'select', errors: [], warnings: [], tables: [] })))
    const router = renderApp('/saved')
    await userEvent.click(await screen.findByRole('button', { name: 'Open in editor' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/editor'))
    expect(router.state.location.state).toMatchObject({ sql: 'select 1', saved: { id: 's1', title: 'Monthly revenue', canEdit: true } })
  })
  it('filters by tag and deletes after warning about widgets', async () => {
    const urls: URL[] = []; let deleted = false
    server.use(...base(), http.get('/api/v1/saved-queries/folders', () => HttpResponse.json([])),
      http.get('/api/v1/saved-queries', ({ request }) => { urls.push(new URL(request.url)); return HttpResponse.json([SQ()]) }),
      http.delete('/api/v1/saved-queries/s1', () => { deleted = true; return new HttpResponse(null, { status: 204 }) }))
    renderApp('/saved')
    await userEvent.click(await screen.findByRole('button', { name: 'Filter by tag finance' }))
    await waitFor(() => expect(urls.at(-1)!.searchParams.get('tag')).toBe('finance'))
    await userEvent.click(screen.getByRole('button', { name: 'Delete Monthly revenue' }))
    const dlg = within(await screen.findByRole('dialog'))
    expect(dlg.getByText(/dashboard widgets that use it/)).toBeInTheDocument()
    await userEvent.click(dlg.getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(deleted).toBe(true))
  })
  it('creates a folder with a JSON body', async () => {
    let ct: string | null = null, body: unknown
    server.use(...lists([]), http.post('/api/v1/saved-queries/folders', async ({ request }) => { ct = request.headers.get('content-type'); body = await request.json(); return HttpResponse.json({ id: 'f2', name: 'Ops', parent_id: null, owner_id: 'u1' }, { status: 201 }) }))
    renderApp('/saved')
    await userEvent.type(await screen.findByLabelText('New folder name'), 'Ops')
    await userEvent.click(screen.getByRole('button', { name: 'Create folder' }))
    await waitFor(() => expect(body).toEqual({ name: 'Ops', parent_id: null }))
    expect(ct).toMatch(/application\/json/)
  })
})

describe('Dashboards', () => {
  it('lists dashboards and creates one with a JSON body, then opens it', async () => {
    let ct: string | null = null, body: unknown
    server.use(...base(), http.get('/api/v1/dashboards', () => HttpResponse.json([D({ widgets: undefined as never }), D({ id: 'd2', name: 'Shared', is_owner: false, owner_name: 'Bob', widget_count: 0 })])),
      http.post('/api/v1/dashboards', async ({ request }) => { ct = request.headers.get('content-type'); body = await request.json(); return HttpResponse.json(D({ id: 'd3', name: 'Ops', widgets: [], widget_count: 0 }), { status: 201 }) }),
      http.get('/api/v1/dashboards/d3', () => HttpResponse.json(D({ id: 'd3', name: 'Ops', widgets: [], widget_count: 0 }))))
    const router = renderApp('/dashboards')
    expect(await screen.findByText('1 widget · You')).toBeInTheDocument()
    expect(screen.getByText('0 widgets · Bob')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /New dashboard/ }))
    await userEvent.type(await screen.findByLabelText('Name'), 'Ops')
    await userEvent.click(screen.getByRole('button', { name: 'Create' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/dashboards/d3'))
    expect(body).toMatchObject({ name: 'Ops' })
    expect(ct).toMatch(/application\/json/)
    expect(await screen.findByText('This dashboard is empty')).toBeInTheDocument()
  })
  it('hides creation from read-only users', async () => {
    server.use(...base(['dashboard:read']), http.get('/api/v1/dashboards', () => HttpResponse.json([])))
    renderApp('/dashboards')
    expect(await screen.findByText('No dashboards yet')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /New dashboard/ })).not.toBeInTheDocument()
  })
  it('draws each widget and isolates a failing one without blanking the dashboard', async () => {
    server.use(...base(), http.get('/api/v1/dashboards/d1', () => HttpResponse.json(D({ widgets: [W(), W({ id: 'w2', title: 'Broken', chart_type: 'table' })], widget_count: 2 }))),
      http.get('/api/v1/dashboards/d1/data', () => HttpResponse.json([WD(), WD({ widget_id: 'w2', status: 'error', result: null, error: 'column "x" does not exist' })])))
    renderApp('/dashboards/d1')
    const ok = within(await screen.findByRole('region', { name: 'Revenue' }))
    expect(await ok.findByRole('img', { name: /bar chart of revenue by region/ })).toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Broken' })).getByRole('alert')).toHaveTextContent('column "x" does not exist')
  })
  it('lets only the owner remove widgets; viewers just see them', async () => {
    let removed = false
    server.use(...base(), http.get('/api/v1/dashboards/d1', () => HttpResponse.json(D())), http.get('/api/v1/dashboards/d1/data', () => HttpResponse.json([WD()])),
      http.delete('/api/v1/dashboards/d1/widgets/w1', () => { removed = true; return new HttpResponse(null, { status: 204 }) }))
    renderApp('/dashboards/d1')
    await userEvent.click(await screen.findByRole('button', { name: 'Remove Revenue' }))
    await userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(removed).toBe(true))
  })
  it('shows read-only controls for a non-owner', async () => {
    server.use(...base(['dashboard:read', 'dashboard:write'], 'u9'), http.get('/api/v1/dashboards/d1', () => HttpResponse.json(D({ is_owner: false }))), http.get('/api/v1/dashboards/d1/data', () => HttpResponse.json([WD()])))
    renderApp('/dashboards/d1')
    expect(await screen.findByRole('region', { name: 'Revenue' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Remove Revenue' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Add widget/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Delete dashboard' })).not.toBeInTheDocument()
  })
  it('does not reveal whether a hidden dashboard exists', async () => {
    server.use(...base(), http.get('/api/v1/dashboards/nope', () => err(404, 'NOT_FOUND', 'Dashboard not found')))
    renderApp('/dashboards/nope')
    expect(await screen.findByText(/does not exist or you do not have access/)).toBeInTheDocument()
  })
  it('adds a widget: choose a saved query, preview real data, pick the chart, post JSON', async () => {
    let body: unknown, ct: string | null = null
    server.use(...base(), http.get('/api/v1/dashboards/d1', () => HttpResponse.json(D({ widgets: [], widget_count: 0 }))),
      http.get('/api/v1/saved-queries', () => HttpResponse.json([SQ({ sql: 'select region, revenue from sales' })])),
      http.post('/api/v1/connections/c1/query/execute', () => HttpResponse.json(RESULT)),
      http.post('/api/v1/dashboards/d1/widgets', async ({ request }) => { ct = request.headers.get('content-type'); body = await request.json(); return HttpResponse.json(W(), { status: 201 }) }))
    renderApp('/dashboards/d1')
    await userEvent.click(await screen.findByRole('button', { name: /Add widget/ }))
    const dlg = within(await screen.findByRole('dialog'))
    const add = dlg.getByRole('button', { name: 'Add to dashboard' })
    expect(add).toBeDisabled()
    await userEvent.selectOptions(await dlg.findByLabelText('Saved query'), 's1')
    expect(dlg.getByLabelText('Widget title')).toHaveValue('Monthly revenue')
    await userEvent.click(dlg.getByRole('button', { name: 'Preview data' }))
    expect(await dlg.findByRole('img', { name: /bar chart of revenue by region/ })).toBeInTheDocument()
    await userEvent.click(add)
    await waitFor(() => expect(body).toEqual({ saved_query_id: 's1', title: 'Monthly revenue', chart_type: 'bar', chart_config: { x: 'region', y: ['revenue'], stacked: false } }))
    expect(ct).toMatch(/application\/json/)
  })
})

describe('SQL editor: chart, save and export', () => {
  const OKV = { valid: true, kind: 'select', errors: [], warnings: [], tables: [] }
  const run = [...base(), http.post('/api/v1/connections/c1/query/validate', () => HttpResponse.json(OKV)), http.post('/api/v1/connections/c1/query/execute', () => HttpResponse.json(RESULT)),
    http.get('/api/v1/saved-queries/folders', () => HttpResponse.json([]))]
  it('charts the result and offers the table back', async () => {
    server.use(...run)
    renderApp('/editor')
    await userEvent.type(await screen.findByLabelText('SQL editor'), 'select region, revenue from sales')
    await userEvent.click(await screen.findByRole('button', { name: /^Run/ }))
    const results = within(await screen.findByRole('region', { name: 'Results' }))
    await userEvent.click(await results.findByRole('tab', { name: /chart/i }))
    expect(await results.findByRole('img', { name: /chart of revenue by region/ })).toBeInTheDocument()
    await userEvent.click(results.getByRole('tab', { name: /table/i }))
    expect(results.getByText('North')).toBeInTheDocument()
  })
  it('saves the query with the current SQL as JSON', async () => {
    let body: unknown, ct: string | null = null
    server.use(...run, http.post('/api/v1/saved-queries', async ({ request }) => { ct = request.headers.get('content-type'); body = await request.json(); return HttpResponse.json(SQ(), { status: 201 }) }))
    renderApp('/editor')
    await userEvent.type(await screen.findByLabelText('SQL editor'), 'select 1')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await userEvent.type(await screen.findByLabelText('Title'), 'Mine')
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /^Save/ }))
    await waitFor(() => expect(body).toMatchObject({ title: 'Mine', sql: 'select 1', connection_id: 'c1', visibility: 'private' }))
    expect(ct).toMatch(/application\/json/)
  })
  it('explains a rejected save instead of failing silently', async () => {
    server.use(...run, http.post('/api/v1/saved-queries', () => err(422, 'QUERY_REJECTED', 'rejected', { issues: [{ code: 'NOT_READ_ONLY', message: 'Only SELECT is allowed.' }] })))
    renderApp('/editor')
    await userEvent.type(await screen.findByLabelText('SQL editor'), 'select 1')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled())
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await userEvent.type(await screen.findByLabelText('Title'), 'Mine')
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /^Save/ }))
    expect(await screen.findByText(/Only read-only SELECT queries can be saved\. Only SELECT is allowed\./)).toBeInTheDocument()
  })
  it('hides Save without saved_query:write', async () => {
    server.use(...base(['query:execute', 'connection:read']), http.post('/api/v1/connections/c1/query/validate', () => HttpResponse.json(OKV)))
    renderApp('/editor')
    expect(await screen.findByLabelText('SQL editor')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument()
  })
  it('exports through the server (re-validated there) and posts the SQL as JSON', async () => {
    let body: unknown, ct: string | null = null
    URL.createObjectURL = vi.fn(() => 'blob:x'); URL.revokeObjectURL = vi.fn()
    server.use(...run, http.post('/api/v1/connections/c1/query/export', async ({ request }) => { ct = request.headers.get('content-type'); body = await request.json()
      return new HttpResponse('﻿id\r\n1\r\n', { headers: { 'content-type': 'text/csv', 'x-row-count': '1', 'x-truncated': 'false' } }) }))
    renderApp('/editor')
    await userEvent.type(await screen.findByLabelText('SQL editor'), 'select 1')
    await waitFor(() => expect(screen.getByRole('button', { name: /Export CSV/ })).toBeEnabled())
    await userEvent.click(screen.getByRole('button', { name: /Export CSV/ }))
    await waitFor(() => expect(body).toEqual({ sql: 'select 1' }))
    expect(ct).toMatch(/application\/json/)
    await waitFor(() => expect(URL.createObjectURL).toHaveBeenCalled())
  })
})
