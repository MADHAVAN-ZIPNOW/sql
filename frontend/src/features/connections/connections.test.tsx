import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'
import { setAccessToken } from '@/lib/api'
import { renderApp } from '@/test/render'
import { server } from '@/test/server'
import { connectionSchema } from './schema'

const me = (permissions: string[]) => ({
  id: '1', email: 'a@example.com', full_name: 'Alice', email_verified: true, mfa_enabled: false, is_super_admin: false,
  active_organization_id: 'o1', organizations: [{ id: 'o1', name: 'Acme', slug: 'acme', role: 'org_admin' }], permissions,
})
const session = (permissions: string[]) => [
  http.post('/api/v1/auth/refresh', () => HttpResponse.json({ access_token: 'tok' })),
  http.get('/api/v1/auth/me', () => HttpResponse.json(me(permissions))),
]
const CONN = { id: 'c1', name: 'Warehouse', engine: 'postgresql', host: 'db.example.com', port: 5432, database_name: 'dw', username: 'ro',
  ssl_mode: 'require', workspace_id: null, allow_writes: false, max_rows: 1000, timeout_seconds: 30, status: 'healthy', last_checked_at: null, created_at: '2026-01-01T00:00:00Z' }
const ADMIN = ['connection:read', 'connection:create', 'connection:delete']

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }))
afterEach(() => { server.resetHandlers(); setAccessToken(null) })
afterAll(() => server.close())

describe('connection schema', () => {
  const ok = { name: 'x', engine: 'postgresql', host: 'db.local', port: '5432', database_name: 'd', username: 'u', password: 'p', ssl_mode: 'require' }
  it('accepts valid input and coerces the port', () => expect(connectionSchema.parse(ok).port).toBe(5432))
  it.each([{ port: '0' }, { port: '70000' }, { port: 'abc' }, { host: 'bad host' }, { host: 'a;b' }, { engine: 'oracle' }, { password: '' }, { name: ' ' }])(
    'rejects %j', (patch) => expect(connectionSchema.safeParse({ ...ok, ...patch }).success).toBe(false))
})

describe('Connections page', () => {
  it('shows the empty state', async () => {
    server.use(...session(ADMIN), http.get('/api/v1/connections', () => HttpResponse.json([])))
    renderApp('/connections')
    expect(await screen.findByText('No connections yet')).toBeInTheDocument()
  })

  it('lists connections without ever showing a password', async () => {
    server.use(...session(ADMIN), http.get('/api/v1/connections', () => HttpResponse.json([CONN])))
    renderApp('/connections')
    expect(await screen.findByText('Warehouse')).toBeInTheDocument()
    expect(screen.getByText('ro@db.example.com:5432/dw')).toBeInTheDocument()
    expect(document.body.textContent).not.toMatch(/password/i)
  })

  it('hides write actions for read-only roles', async () => {
    server.use(...session(['connection:read']), http.get('/api/v1/connections', () => HttpResponse.json([CONN])))
    renderApp('/connections')
    await screen.findByText('Warehouse')
    expect(screen.queryByRole('button', { name: /add connection/i })).toBeNull()
    expect(screen.queryByRole('button', { name: /delete warehouse/i })).toBeNull()
  })

  it('shows an error state with retry when loading fails', async () => {
    server.use(...session(ADMIN), http.get('/api/v1/connections', () => HttpResponse.json({ error: { code: 'X', message: 'boom' } }, { status: 500 })))
    renderApp('/connections')
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load connections')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })

  it('validates, tests and saves a new connection', async () => {
    let saved: Record<string, unknown> | null = null
    let tested: Record<string, unknown> | null = null
    server.use(...session(ADMIN),
      http.get('/api/v1/connections', () => HttpResponse.json(saved ? [CONN] : [])),
      http.post('/api/v1/connections/test', async ({ request }) => { tested = (await request.json()) as Record<string, unknown>
        return HttpResponse.json({ ok: true, latency_ms: 12, server_version: '16.1', error_code: null, message: null, warnings: ['Use a read-only user'] }) }),
      http.post('/api/v1/connections', async ({ request }) => { saved = (await request.json()) as Record<string, unknown>; return HttpResponse.json(CONN, { status: 201 }) }))
    renderApp('/connections')
    await userEvent.click(await screen.findByRole('button', { name: /add connection/i }))
    const dlg = within(await screen.findByRole('dialog'))
    await userEvent.click(dlg.getByRole('button', { name: 'Save connection' }))
    expect(await dlg.findByText('Name is required')).toBeInTheDocument()
    expect(dlg.getByText('Host is required')).toBeInTheDocument()
    expect(saved).toBeNull()
    await userEvent.type(dlg.getByLabelText('Connection name'), 'Warehouse')
    await userEvent.type(dlg.getByLabelText('Host'), 'db.example.com')
    await userEvent.type(dlg.getByLabelText('Database'), 'dw')
    await userEvent.type(dlg.getByLabelText('Username'), 'ro')
    await userEvent.type(dlg.getByLabelText('Password'), 'pw-secret')
    await userEvent.click(dlg.getByRole('button', { name: 'Test connection' }))
    expect(await dlg.findByText(/Connected \(12 ms/)).toBeInTheDocument()
    expect(dlg.getByText('Use a read-only user')).toBeInTheDocument()
    expect(tested).not.toHaveProperty('name')
    await userEvent.click(dlg.getByRole('button', { name: 'Save connection' }))
    expect(await screen.findByText('ro@db.example.com:5432/dw')).toBeInTheDocument()
    expect(saved).toMatchObject({ name: 'Warehouse', engine: 'postgresql', port: 5432, password: 'pw-secret', ssl_mode: 'require' })
  })

  it('switching engine updates the default port; failed tests show a friendly message', async () => {
    server.use(...session(ADMIN), http.get('/api/v1/connections', () => HttpResponse.json([])),
      http.post('/api/v1/connections/test', () => HttpResponse.json({ ok: false, latency_ms: 5, server_version: null, error_code: 'AUTH_FAILED', message: 'Authentication failed. Check the username and password.', warnings: [] })))
    renderApp('/connections')
    await userEvent.click(await screen.findByRole('button', { name: /add connection/i }))
    const dlg = within(await screen.findByRole('dialog'))
    await userEvent.selectOptions(dlg.getByLabelText('Engine'), 'mysql')
    expect(dlg.getByLabelText('Port')).toHaveValue('3306')
    await userEvent.type(dlg.getByLabelText('Host'), 'h')
    await userEvent.type(dlg.getByLabelText('Database'), 'd')
    await userEvent.type(dlg.getByLabelText('Username'), 'u')
    await userEvent.type(dlg.getByLabelText('Password'), 'p')
    await userEvent.click(dlg.getByRole('button', { name: 'Test connection' }))
    expect(await dlg.findByText(/Authentication failed/)).toBeInTheDocument()
  })

  it('asks for confirmation before deleting', async () => {
    let deleted = false
    server.use(...session(ADMIN), http.get('/api/v1/connections', () => HttpResponse.json(deleted ? [] : [CONN])),
      http.delete('/api/v1/connections/c1', () => { deleted = true; return new HttpResponse(null, { status: 204 }) }))
    renderApp('/connections')
    await userEvent.click(await screen.findByRole('button', { name: 'Delete Warehouse' }))
    expect(deleted).toBe(false)
    await userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Delete' }))
    expect(await screen.findByText('No connections yet')).toBeInTheDocument()
  })
})

describe('Team page', () => {
  const MEMBERS = [{ user_id: '1', email: 'a@example.com', full_name: 'Alice', role: 'org_admin', status: 'active' },
    { user_id: '2', email: 'b@example.com', full_name: 'Bob', role: 'viewer', status: 'active' }]

  it('viewers see members but no invite/manage controls', async () => {
    server.use(...session(['member:read']), http.get('/api/v1/organizations/o1/members', () => HttpResponse.json(MEMBERS)))
    renderApp('/team')
    expect(await screen.findByText('Bob')).toBeInTheDocument()
    expect(screen.queryByLabelText('Invitee email')).toBeNull()
    expect(screen.queryByRole('button', { name: /remove/i })).toBeNull()
    expect(screen.queryAllByRole('combobox')).toHaveLength(0)
  })

  it('admins can invite (with validation) and change roles; cannot remove self', async () => {
    let invited: unknown = null
    let patched: unknown = null
    server.use(...session(['member:read', 'member:invite', 'member:manage']),
      http.get('/api/v1/organizations/o1/members', () => HttpResponse.json(MEMBERS)),
      http.get('/api/v1/organizations/o1/invitations', () => HttpResponse.json([])),
      http.post('/api/v1/organizations/o1/invitations', async ({ request }) => { invited = await request.json(); return HttpResponse.json({ id: 'i', email: 'c@example.com', role: 'analyst', expires_at: '2027-01-01T00:00:00Z' }, { status: 201 }) }),
      http.patch('/api/v1/organizations/o1/members/2', async ({ request }) => { patched = await request.json(); return HttpResponse.json({ ...MEMBERS[1], role: 'analyst' }) }))
    renderApp('/team')
    await screen.findByText('Bob')
    expect(screen.queryByRole('button', { name: 'Remove a@example.com' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Remove b@example.com' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Invite' }))
    expect(await screen.findByText('Email is required')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Invitee email'), 'c@example.com')
    await userEvent.selectOptions(screen.getByLabelText('Role'), 'analyst')
    await userEvent.click(screen.getByRole('button', { name: 'Invite' }))
    await screen.findByLabelText('Invitee email')
    await vi.waitFor(() => expect(invited).toEqual({ email: 'c@example.com', role: 'analyst' }))
    await userEvent.selectOptions(screen.getByLabelText('Role for b@example.com'), 'analyst')
    await vi.waitFor(() => expect(patched).toEqual({ role: 'analyst' }))
  })
})
