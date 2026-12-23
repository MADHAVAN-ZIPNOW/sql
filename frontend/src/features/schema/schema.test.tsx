import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'
import { setAccessToken } from '@/lib/api'
import { renderApp } from '@/test/render'
import { server } from '@/test/server'
import type { SchemaDoc, Table } from './api'
import { countTables, filterSchemas, findTable, relatedTables } from './helpers'

const col = (name: string, type = 'integer', pk = false, nullable = true) => ({ name, type, nullable, default: null, comment: '', is_primary_key: pk })
const T = (name: string, columns: Table['columns'], extra: Partial<Table> = {}): Table =>
  ({ name, type: 'table', comment: '', row_estimate: null, columns, primary_key: [], foreign_keys: [], indexes: [], ...extra })
const DOC: SchemaDoc = {
  engine: 'postgresql', database: 'shop', databases: ['shop'], truncated: false,
  schemas: [
    { name: 'public', tables: [
      T('customers', [col('id', 'integer', true, false), col('email', 'text', false, false)], { comment: 'People', primary_key: ['id'],
        indexes: [{ name: 'customers_pkey', columns: ['id'], unique: true, primary: true }] }),
      T('orders', [col('id', 'bigint', true, false), col('customer_id')], { foreign_keys: [{ name: 'orders_customer_fk', columns: ['customer_id'], ref_schema: 'public', ref_table: 'customers', ref_columns: ['id'], on_update: 'NO ACTION', on_delete: 'CASCADE' }] }),
      T('big_orders', [col('id')], { type: 'view' }),
    ] },
    { name: 'audit', tables: [T('events', [col('payload', 'jsonb')])] },
  ],
  relationships: [{ name: 'orders_customer_fk', from_schema: 'public', from_table: 'orders', from_columns: ['customer_id'], to_schema: 'public', to_table: 'customers', to_columns: ['id'] }],
}

describe('schema helpers', () => {
  it('counts tables and finds by key', () => {
    expect(countTables(DOC)).toBe(4)
    expect(findTable(DOC, 'public.orders')?.table.name).toBe('orders')
    expect(findTable(DOC, 'nope.x')).toBeNull()
    expect(findTable(DOC, null)).toBeNull()
  })
  it('filters by table, schema or column name (case-insensitive) and drops empty schemas', () => {
    expect(filterSchemas(DOC, '')).toHaveLength(2)
    expect(filterSchemas(DOC, 'CUST').flatMap((s) => s.tables.map((t) => t.name))).toEqual(['customers', 'orders']) // orders matches via customer_id
    expect(filterSchemas(DOC, 'payload').map((s) => s.name)).toEqual(['audit'])
    expect(filterSchemas(DOC, 'audit').flatMap((s) => s.tables.map((t) => t.name))).toEqual(['events'])
    expect(filterSchemas(DOC, 'zzz')).toEqual([])
  })
  it('derives incoming and outgoing relationships', () => {
    expect(relatedTables(DOC, 'public', 'orders').outgoing.map((r) => r.to_table)).toEqual(['customers'])
    expect(relatedTables(DOC, 'public', 'customers').incoming.map((r) => r.from_table)).toEqual(['orders'])
    expect(relatedTables(DOC, 'public', 'big_orders')).toEqual({ outgoing: [], incoming: [] })
  })
})

const ME = { id: '1', email: 'a@example.com', full_name: 'Alice', email_verified: true, mfa_enabled: false, is_super_admin: false,
  active_organization_id: 'o1', organizations: [{ id: 'o1', name: 'Acme', slug: 'acme', role: 'viewer' }], permissions: ['schema:read', 'connection:read'] }
const CONN = (id: string, name: string) => ({ id, name, engine: 'postgresql', host: 'h', port: 5432, database_name: 'shop', username: 'u', ssl_mode: 'require',
  workspace_id: null, allow_writes: false, max_rows: 1000, timeout_seconds: 30, status: 'healthy', last_checked_at: null, created_at: '2026-01-01T00:00:00Z' })
const snapshot = (doc = DOC) => ({ connection_id: 'c1', captured_at: '2026-01-01T00:00:00Z', content_hash: 'h', schema: doc })
const base = [
  http.post('/api/v1/auth/refresh', () => HttpResponse.json({ access_token: 'tok' })),
  http.get('/api/v1/auth/me', () => HttpResponse.json(ME)),
]

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }))
afterEach(() => { server.resetHandlers(); setAccessToken(null) })
afterAll(() => server.close())

describe('Schema Explorer page', () => {
  it('points to connections when there are none', async () => {
    server.use(...base, http.get('/api/v1/connections', () => HttpResponse.json([])))
    renderApp('/schema')
    expect(await screen.findByText('No connections yet')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Go to connections' })).toBeInTheDocument()
  })

  it('lists schemas/tables, shows details, relationships and navigates between related tables', async () => {
    server.use(...base, http.get('/api/v1/connections', () => HttpResponse.json([CONN('c1', 'Shop')])),
      http.get('/api/v1/connections/c1/schema', () => HttpResponse.json(snapshot())))
    renderApp('/schema')
    const tables = within(await screen.findByRole('complementary', { name: 'Tables' }))
    expect(tables.getByText('audit')).toBeInTheDocument()
    expect(screen.getByText(/shop · 4 tables/)).toBeInTheDocument()
    expect(screen.getByText('Select a table')).toBeInTheDocument()

    await userEvent.click(tables.getByRole('button', { name: 'orders' }))
    const detail = within(screen.getByRole('region', { name: 'Table details' }))
    expect(detail.getByRole('heading', { name: 'public.orders' })).toBeInTheDocument()
    const row = detail.getByText('customer_id').closest('tr')!
    expect(within(row).getByText('FK')).toBeInTheDocument()
    expect(within(detail.getByText('id', { selector: 'td' }).closest('tr')!).getByText('PK')).toBeInTheDocument()
    expect(detail.getByText(/ON DELETE CASCADE/)).toBeInTheDocument()

    // follow the relationship to the referenced table
    await userEvent.click(within(detail.getByRole('list', { name: 'References' })).getByRole('button'))
    expect(await screen.findByRole('heading', { name: 'public.customers' })).toBeInTheDocument()
    expect(screen.getByText('People')).toBeInTheDocument()
    expect(within(screen.getByRole('list', { name: 'Referenced by' })).getByText('orders')).toBeInTheDocument()
    expect(screen.getByText('customers_pkey (id)')).toBeInTheDocument()
  })

  it('searches tables and columns and reports no matches', async () => {
    server.use(...base, http.get('/api/v1/connections', () => HttpResponse.json([CONN('c1', 'Shop')])),
      http.get('/api/v1/connections/c1/schema', () => HttpResponse.json(snapshot())))
    renderApp('/schema')
    const search = await screen.findByLabelText('Search tables and columns')
    await userEvent.type(search, 'payload')
    const tables = within(screen.getByRole('complementary', { name: 'Tables' }))
    expect(tables.getByRole('button', { name: 'events' })).toBeInTheDocument()
    expect(tables.queryByRole('button', { name: 'orders' })).toBeNull()
    await userEvent.clear(search)
    await userEvent.type(search, 'zzzz')
    expect(await screen.findByText(/No tables match/)).toBeInTheDocument()
  })

  it('shows a sanitized error with the failure reason and allows retry', async () => {
    let n = 0
    server.use(...base, http.get('/api/v1/connections', () => HttpResponse.json([CONN('c1', 'Shop')])),
      http.get('/api/v1/connections/c1/schema', () => n++ === 0
        ? HttpResponse.json({ error: { code: 'SCHEMA_UNAVAILABLE', message: 'Could not read the database schema', details: { error_code: 'AUTH_FAILED' } } }, { status: 502 })
        : HttpResponse.json(snapshot())))
    renderApp('/schema')
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not read the database schema (auth failed)')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Select a table')).toBeInTheDocument()
  })

  it('refresh replaces the cached snapshot; switching connection loads that schema', async () => {
    let refreshed = false
    const doc2: SchemaDoc = { ...DOC, database: 'other', schemas: [{ name: 'public', tables: [T('widgets', [col('id')])] }], relationships: [] }
    server.use(...base,
      http.get('/api/v1/connections', () => HttpResponse.json([CONN('c1', 'Shop'), CONN('c2', 'Other')])),
      http.get('/api/v1/connections/c1/schema', () => HttpResponse.json(snapshot())),
      http.get('/api/v1/connections/c2/schema', () => HttpResponse.json({ ...snapshot(doc2), connection_id: 'c2' })),
      http.post('/api/v1/connections/c1/schema/refresh', () => { refreshed = true; return HttpResponse.json(snapshot({ ...DOC, database: 'shop_v2' })) }))
    renderApp('/schema')
    await screen.findByText(/shop · 4 tables/)
    await userEvent.click(screen.getByRole('button', { name: 'Refresh' }))
    expect(await screen.findByText(/shop_v2 · 4 tables/)).toBeInTheDocument()
    expect(refreshed).toBe(true)
    await userEvent.selectOptions(screen.getByLabelText('Connection'), 'c2')
    expect(await screen.findByText(/other · 1 tables/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'widgets' })).toBeInTheDocument()
  })
})
