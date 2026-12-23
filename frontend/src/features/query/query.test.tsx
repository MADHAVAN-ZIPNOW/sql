import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { ApiError, setAccessToken } from '@/lib/api'
import { renderApp } from '@/test/render'
import { server } from '@/test/server'
import { describeQueryError, formatCell, type QueryResult, type Validation } from './api'

// Monaco cannot run in jsdom: swap the editor for a textarea with the same contract.
vi.mock('@/features/query/SqlEditor', () => ({
  default: ({ value, onChange, onRun }: { value: string; onChange: (v: string) => void; onRun: () => void }) => (
    <textarea aria-label="SQL editor" value={value} onChange={(e) => onChange(e.target.value)}
      onKeyDown={(e) => { if (e.key === 'Enter' && e.ctrlKey) onRun() }} />
  ),
}))

const ME = (perms: string[]) => ({ id: '1', email: 'a@example.com', full_name: 'Alice', email_verified: true, mfa_enabled: false, is_super_admin: false,
  active_organization_id: 'o1', organizations: [{ id: 'o1', name: 'Acme', slug: 'acme', role: 'analyst' }], permissions: perms })
const CONN = (id: string, name: string) => ({ id, name, engine: 'postgresql', host: 'h', port: 5432, database_name: 'shop', username: 'u', ssl_mode: 'require',
  workspace_id: null, allow_writes: false, max_rows: 1000, timeout_seconds: 30, status: 'healthy', last_checked_at: null, created_at: '2026-01-01T00:00:00Z' })
const OK: Validation = { valid: true, kind: 'select', errors: [], warnings: [], tables: ['orders'] }
const RESULT = (over: Partial<QueryResult> = {}): QueryResult => ({
  connection_id: 'c1', columns: [{ name: 'id', type: 'int4' }, { name: 'note', type: 'text' }], rows: [[1, 'first'], [2, null]], row_count: 2,
  truncated: false, truncated_reason: null, max_rows: 1000, duration_ms: 12, warnings: [], ...over })
const err = (status: number, code: string, message: string, details: object = {}) => HttpResponse.json({ error: { code, message, details } }, { status })
const base = (perms = ['query:execute', 'ai:generate', 'connection:read']) => [
  http.post('/api/v1/auth/refresh', () => HttpResponse.json({ access_token: 'tok' })),
  http.get('/api/v1/auth/me', () => HttpResponse.json(ME(perms))),
  http.get('/api/v1/connections', () => HttpResponse.json([CONN('c1', 'Shop'), CONN('c2', 'Other')])),
  http.post('/api/v1/connections/:id/query/validate', () => HttpResponse.json(OK)),
]

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }))
afterEach(() => { server.resetHandlers(); setAccessToken(null) })
afterAll(() => server.close())

const type = async (sql: string) => userEvent.type(await screen.findByLabelText('SQL editor'), sql)
const runBtn = () => screen.getByRole('button', { name: /^Run/ })

describe('query api helpers', () => {
  it('formats cells without losing NULLs or objects', () => {
    expect(formatCell(null)).toBe('NULL')
    expect(formatCell('9007199254740993')).toBe('9007199254740993')
    expect(formatCell({ a: [1, null] })).toBe('{"a":[1,null]}')
    expect(formatCell(0)).toBe('0')
    expect(formatCell(false)).toBe('false')
  })
  it('classifies execution errors', () => {
    expect(describeQueryError(new ApiError(422, 'QUERY_REJECTED', 'x', { issues: [{ code: 'NOT_READ_ONLY', message: 'nope' }] }))).toMatchObject({ kind: 'rejected', issues: [{ code: 'NOT_READ_ONLY' }] })
    expect(describeQueryError(new ApiError(400, 'QUERY_FAILED', 'column "x" does not exist'))).toMatchObject({ kind: 'failed', message: 'column "x" does not exist' })
    expect(describeQueryError(new ApiError(408, 'QUERY_TIMEOUT', 'too slow'))).toMatchObject({ kind: 'timeout' })
    expect(describeQueryError(new ApiError(502, 'DB_UNAVAILABLE', 'raw'))).toMatchObject({ kind: 'other', message: expect.stringMatching(/Could not reach/) })
    expect(describeQueryError(new TypeError('boom')).message).toBe('Something went wrong. Please try again.')
  })
})

describe('SQL editor page', () => {
  it('validates as you type, runs the query and shows typed results with NULLs', async () => {
    let body: unknown, ct: string | null = null
    server.use(...base(), http.post('/api/v1/connections/c1/query/execute', async ({ request }) => { ct = request.headers.get('content-type'); body = await request.json(); return HttpResponse.json(RESULT()) }))
    renderApp('/editor')
    expect(await screen.findByRole('button', { name: /^Run/ })).toBeDisabled() // nothing to run yet
    await type('select id, note from orders')
    expect(await screen.findByText('Passes safety checks')).toBeInTheDocument()
    await userEvent.click(runBtn())
    const results = within(await screen.findByRole('region', { name: 'Results' }))
    expect(results.getByText('2 rows')).toBeInTheDocument()
    expect(results.getByRole('columnheader', { name: /id\s*int4/ })).toBeInTheDocument()
    expect(results.getByText('first')).toBeInTheDocument()
    expect(results.getByText('NULL')).toBeInTheDocument()
    expect(ct).toBe('application/json')
    expect(body).toEqual({ sql: 'select id, note from orders' })
  })

  it('runs with Ctrl+Enter from the editor', async () => {
    let calls = 0
    server.use(...base(), http.post('/api/v1/connections/c1/query/execute', () => { calls++; return HttpResponse.json(RESULT()) }))
    renderApp('/editor')
    await type('select 1')
    await screen.findByText('Passes safety checks')
    await userEvent.type(screen.getByLabelText('SQL editor'), '{Control>}{Enter}{/Control}')
    await screen.findByRole('region', { name: 'Results' })
    expect(calls).toBe(1)
  })

  it('blocks Run and explains when validation fails', async () => {
    let executed = false
    server.use(http.post('/api/v1/connections/c1/query/validate', () => HttpResponse.json({ ...OK, valid: false, errors: [{ code: 'NOT_READ_ONLY', message: 'This is not a read-only query (DELETE is not allowed).' }] })),
      ...base(), http.post('/api/v1/connections/c1/query/execute', () => { executed = true; return HttpResponse.json(RESULT()) }))
    renderApp('/editor')
    await type('delete from orders')
    expect(await screen.findByText(/not a read-only query/)).toBeInTheDocument()
    expect(runBtn()).toBeDisabled()
    expect(executed).toBe(false)
  })

  it('shows the server-side rejection even if client validation was stale', async () => {
    server.use(...base(), http.post('/api/v1/connections/c1/query/execute', () => err(422, 'QUERY_REJECTED', 'The query was rejected by validation.', { issues: [{ code: 'FORBIDDEN_FUNCTION', message: 'The function pg_sleep() is not allowed.' }] })))
    renderApp('/editor')
    await type('select 1')
    await screen.findByText('Passes safety checks')
    await userEvent.click(runBtn())
    const alert = await screen.findByText('Query blocked')
    expect(alert.closest('[role=alert]')).toHaveTextContent('pg_sleep() is not allowed')
    expect(screen.queryByRole('button', { name: /Fix with AI/ })).toBeNull() // fixing is for failed queries, not blocked ones
  })

  it('offers "Fix with AI" for a failed query and puts the suggested SQL in the editor', async () => {
    let fixBody: unknown
    server.use(...base(),
      http.post('/api/v1/connections/c1/query/execute', () => err(400, 'QUERY_FAILED', 'column "stat" does not exist')),
      http.post('/api/v1/connections/c1/ai/fix', async ({ request }) => { fixBody = await request.json(); return HttpResponse.json({ connection_id: 'c1', task: 'fix', sql: 'select status from orders', explanation: 'The column is called status.', assumptions: [], suggestions: [], tables_used: [], is_read_only: true, warnings: [], usage: { model: 'm', input_tokens: 1, output_tokens: 1 }, context: { tables_in_prompt: 1, total_tables: 1, narrowed: false } }) }))
    renderApp('/editor')
    await type('select stat from orders')
    await screen.findByText('Passes safety checks')
    await userEvent.click(runBtn())
    expect(await screen.findByText('Query failed')).toBeInTheDocument()
    expect(screen.getByText('column "stat" does not exist')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Fix with AI/ }))
    expect(await screen.findByText('The column is called status.')).toBeInTheDocument()
    expect(screen.getByLabelText('SQL editor')).toHaveValue('select status from orders')
    expect(fixBody).toEqual({ sql: 'select stat from orders', error: 'column "stat" does not exist' })
    expect(screen.queryByText('Query failed')).toBeNull() // previous error cleared; ready to re-run
  })

  it('reports a timeout clearly', async () => {
    server.use(...base(), http.post('/api/v1/connections/c1/query/execute', () => err(408, 'QUERY_TIMEOUT', 'The query took too long and was cancelled. Add filters or a LIMIT.')))
    renderApp('/editor')
    await type('select 1')
    await screen.findByText('Passes safety checks')
    await userEvent.click(runBtn())
    expect(await screen.findByText('Query timed out')).toBeInTheDocument()
  })

  it('tells the user when a result was truncated and pages large results in the browser', async () => {
    const rows = Array.from({ length: 600 }, (_, i) => [i, `n${i}`])
    server.use(...base(), http.post('/api/v1/connections/c1/query/execute', () => HttpResponse.json(RESULT({ rows, row_count: 600, truncated: true, truncated_reason: 'row_limit', max_rows: 600 }))))
    renderApp('/editor')
    await type('select * from big')
    await screen.findByText('Passes safety checks')
    await userEvent.click(runBtn())
    expect(await screen.findByRole('status')).toHaveTextContent('truncated at 600 rows')
    const results = within(screen.getByRole('region', { name: 'Results' }))
    expect(results.getAllByRole('row')).toHaveLength(501) // header + first 500
    await userEvent.click(results.getByRole('button', { name: /Show more rows \(100 remaining\)/ }))
    expect(results.getAllByRole('row')).toHaveLength(601)
  }, 30_000) // ~600 rows of role queries in jsdom: heavy by design

  it('shows an empty-result message', async () => {
    server.use(...base(), http.post('/api/v1/connections/c1/query/execute', () => HttpResponse.json(RESULT({ rows: [], row_count: 0 }))))
    renderApp('/editor')
    await type('select 1 where false')
    await screen.findByText('Passes safety checks')
    await userEvent.click(runBtn())
    expect(await screen.findByText('The query returned no rows.')).toBeInTheDocument()
  })

  it('hides the editor from roles without query:execute and handles no connections', async () => {
    server.use(...base(['connection:read']))
    renderApp('/editor')
    expect(await screen.findByText('SQL editor unavailable')).toBeInTheDocument()
  })

  it('points to connections when there are none', async () => {
    server.use(http.get('/api/v1/connections', () => HttpResponse.json([])), ...base())
    renderApp('/editor')
    expect(await screen.findByText('No connections yet')).toBeInTheDocument()
  })

  it('opens an AI-generated query in the editor with its connection', async () => {
    server.use(...base(), http.post('/api/v1/connections/c1/ai/generate', () => HttpResponse.json({ connection_id: 'c1', task: 'generate', sql: 'SELECT count(*) FROM orders', explanation: 'Counts.', assumptions: [], suggestions: [], tables_used: ['orders'], is_read_only: true, warnings: [], usage: { model: 'm', input_tokens: 1, output_tokens: 1 }, context: { tables_in_prompt: 1, total_tables: 1, narrowed: false } })))
    renderApp('/assistant')
    await userEvent.type(await screen.findByLabelText('Your question'), 'how many orders')
    await userEvent.click(screen.getByRole('button', { name: /Ask/ }))
    await userEvent.click(await screen.findByRole('button', { name: /Open in editor/ }))
    expect(await screen.findByLabelText('SQL editor')).toHaveValue('SELECT count(*) FROM orders')
    expect(await screen.findByText('Passes safety checks')).toBeInTheDocument()
  })

  it('does not offer "Open in editor" for non-read-only SQL', async () => {
    server.use(...base(), http.post('/api/v1/connections/c1/ai/generate', () => HttpResponse.json({ connection_id: 'c1', task: 'generate', sql: 'DELETE FROM orders', explanation: '', assumptions: [], suggestions: [], tables_used: [], is_read_only: false, warnings: ['This is not a read-only query (DELETE is not allowed).'], usage: { model: 'm', input_tokens: 1, output_tokens: 1 }, context: { tables_in_prompt: 1, total_tables: 1, narrowed: false } })))
    renderApp('/assistant')
    await userEvent.type(await screen.findByLabelText('Your question'), 'delete everything')
    await userEvent.click(screen.getByRole('button', { name: /Ask/ }))
    await screen.findByText('Not read-only')
    expect(screen.queryByRole('button', { name: /Open in editor/ })).toBeNull()
  })
})
