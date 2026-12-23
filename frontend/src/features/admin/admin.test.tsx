import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { setAccessToken } from '@/lib/api'
import { renderApp } from '@/test/render'
import { server } from '@/test/server'
import type { Analytics, AuditItem, MonitorItem, SecurityItem, Subscription } from './api'

vi.mock('@/features/query/SqlEditor', () => ({
  default: ({ value, onChange }: { value: string; onChange: (v: string) => void }) => <textarea aria-label="SQL editor" value={value} onChange={(e) => onChange(e.target.value)} />,
}))

const ME = (perms: string[], extra: object = {}) => ({ id: 'u1', email: 'a@example.com', full_name: 'Alice', email_verified: true, mfa_enabled: false, is_super_admin: false,
  active_organization_id: 'o1', organizations: [{ id: 'o1', name: 'Acme', slug: 'acme', role: 'org_admin' }], permissions: perms, ...extra })
const base = (perms: string[], extra: object = {}) => [
  http.post('/api/v1/auth/refresh', () => HttpResponse.json({ access_token: 'tok' })),
  http.get('/api/v1/auth/me', () => HttpResponse.json(ME(perms, extra))),
  http.get('/api/v1/connections', () => HttpResponse.json([])),
]
const err = (status: number, code: string, message: string, details: object = {}) => HttpResponse.json({ error: { code, message, details } }, { status })

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }))
afterEach(() => { server.resetHandlers(); setAccessToken(null) })
afterAll(() => server.close())

const ANALYTICS = (over: Partial<Analytics> = {}): Analytics => ({
  days: 30, totals: { queries: 10, succeeded: 7, failed: 2, blocked: 1, success_rate: 0.7, avg_duration_ms: 42, ai_generated: 4 },
  daily: Array.from({ length: 30 }, (_, i) => ({ day: `2026-11-${String(i + 1).padStart(2, '0')}`, success: i === 29 ? 7 : 0, error: i === 29 ? 1 : 0, timeout: i === 29 ? 1 : 0, blocked: i === 29 ? 1 : 0 })),
  by_source: [{ name: 'manual', count: 6 }, { name: 'ai', count: 4 }], by_connection: [{ name: 'Shop', count: 10 }], top_users: [{ name: 'Alice', count: 8 }, { name: 'Bob', count: 2 }], ...over })
const USAGE = { month: '2026-12-01', metrics: [{ metric: 'query_executed', label: 'Queries executed', this_month: 10, last_month: 3 }] }
const MON = (over: Partial<MonitorItem> = {}): MonitorItem => ({ id: 'm1', created_at: '2026-12-01T10:00:00Z', user_name: 'Bob', connection_name: 'Shop', status: 'error', error_code: '42703', duration_ms: 5, sql_text: 'select nope from t', ...over })

describe('navigation', () => {
  it('shows admin entries only to people who can use them', async () => {
    server.use(...base(['analytics:read']), http.get('/api/v1/analytics/dashboard', () => HttpResponse.json(ANALYTICS())), http.get('/api/v1/analytics/usage', () => HttpResponse.json(USAGE)))
    renderApp('/analytics')
    const nav = within(await screen.findByRole('navigation', { name: 'Main' }))
    expect(nav.getByRole('link', { name: 'Analytics' })).toBeInTheDocument()
    expect(nav.getByRole('link', { name: 'Subscription' })).toBeInTheDocument()
    expect(nav.queryByRole('link', { name: 'Audit & Security' })).not.toBeInTheDocument()
    expect(nav.queryByRole('link', { name: 'Platform Admin' })).not.toBeInTheDocument()
  })
  it('shows audit and platform entries to those who hold the permission', async () => {
    server.use(...base(['analytics:read', 'audit:read'], { is_super_admin: true }), http.get('/api/v1/analytics/dashboard', () => HttpResponse.json(ANALYTICS())), http.get('/api/v1/analytics/usage', () => HttpResponse.json(USAGE)))
    renderApp('/analytics')
    const nav = within(await screen.findByRole('navigation', { name: 'Main' }))
    expect(await nav.findByRole('link', { name: 'Audit & Security' })).toBeInTheDocument()
    expect(nav.getByRole('link', { name: 'Platform Admin' })).toBeInTheDocument()
  })
})

describe('Analytics page', () => {
  it('shows totals, charts and the top users for people who may see them', async () => {
    server.use(...base(['analytics:read', 'history:read_all']), http.get('/api/v1/analytics/dashboard', () => HttpResponse.json(ANALYTICS())), http.get('/api/v1/analytics/usage', () => HttpResponse.json(USAGE)),
      http.get('/api/v1/analytics/query-monitor', () => HttpResponse.json({ days: 30, slowest: [MON({ id: 's', status: 'success', error_code: null, duration_ms: 900, sql_text: 'select slow from t' })], failing: [MON()] })))
    renderApp('/analytics')
    expect(await screen.findByText('70.0%')).toBeInTheDocument()
    expect(screen.getByText('2 failed or timed out')).toBeInTheDocument()
    expect(screen.getByText('42 ms')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: /bar chart of Succeeded, Failed, Blocked by day/ })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: /Donut chart of queries by source/ })).toBeInTheDocument()
    expect(screen.getByText('AI assistant')).toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Most active people' })).getByText('Bob')).toBeInTheDocument()
    expect(await screen.findByText('select slow from t')).toBeInTheDocument()
    expect(screen.getByText('select nope from t')).toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Plan usage' })).getByText('Queries executed')).toBeInTheDocument()
  })
  it('hides per-person data and the query monitor from everyone else, and never asks for the monitor', async () => {
    let monitorAsked = false
    server.use(...base(['analytics:read']), http.get('/api/v1/analytics/dashboard', () => HttpResponse.json(ANALYTICS({ top_users: null }))), http.get('/api/v1/analytics/usage', () => HttpResponse.json(USAGE)),
      http.get('/api/v1/analytics/query-monitor', () => { monitorAsked = true; return err(403, 'FORBIDDEN', 'no') }))
    renderApp('/analytics')
    expect(await screen.findByText('70.0%')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Most active people' })).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Slowest queries' })).not.toBeInTheDocument()
    expect(monitorAsked).toBe(false)
  })
  it('requests the chosen period and has an honest empty state', async () => {
    const days: string[] = []
    server.use(...base(['analytics:read']), http.get('/api/v1/analytics/usage', () => HttpResponse.json(USAGE)),
      http.get('/api/v1/analytics/dashboard', ({ request }) => { days.push(new URL(request.url).searchParams.get('days')!); return HttpResponse.json(ANALYTICS({ totals: { ...ANALYTICS().totals, queries: 0 } })) }))
    renderApp('/analytics')
    expect(await screen.findByText('No queries in this period')).toBeInTheDocument()
    await userEvent.selectOptions(screen.getByLabelText('Period'), '90')
    await waitFor(() => expect(days).toEqual(['30', '90']))
  })
  it('shows an error with retry', async () => {
    server.use(...base(['analytics:read']), http.get('/api/v1/analytics/usage', () => HttpResponse.json(USAGE)), http.get('/api/v1/analytics/dashboard', () => err(500, 'INTERNAL_ERROR', 'x')))
    renderApp('/analytics')
    expect(await screen.findByText('Could not load analytics.')).toBeInTheDocument()
  })
})

const SUB = (over: Partial<Subscription> = {}): Subscription => ({
  plan: { code: 'free', name: 'Free', price_cents: 0, limits: { queries_per_month: 500 } }, status: 'active', period_start: '2026-12-01T00:00:00Z', payment_provider: null,
  usage: [{ key: 'queries_per_month', label: 'Queries this month', used: 500, limit: 500 }, { key: 'max_connections', label: 'Database connections', used: 1, limit: 2 }, { key: 'ai_requests_per_month', label: 'AI requests this month', used: 3, limit: null }], ...over })
const PLANS = [{ code: 'free', name: 'Free', price_cents: 0, limits: { queries_per_month: 500, max_rows: 1000 } }, { code: 'pro', name: 'Pro', price_cents: 4900, limits: { queries_per_month: 20000, max_rows: 10000 } },
  { code: 'enterprise', name: 'Enterprise', price_cents: 0, limits: { max_rows: 10000 } }]

describe('Subscription page', () => {
  const stubs = (perms: string[]) => [...base(perms), http.get('/api/v1/subscriptions/current', () => HttpResponse.json(SUB())), http.get('/api/v1/subscriptions/plans', () => HttpResponse.json(PLANS))]
  it('shows usage meters with accessible values and flags a reached limit', async () => {
    server.use(...stubs(['org:read']))
    renderApp('/subscription')
    expect(await screen.findByText('Current plan: Free')).toBeInTheDocument()
    const q = screen.getByRole('progressbar', { name: 'Queries this month' })
    expect(q).toHaveAttribute('aria-valuenow', '500')
    expect(q).toHaveAttribute('aria-valuemax', '500')
    expect(screen.getByText(/500 of 500 · limit reached/)).toBeInTheDocument()
    expect(screen.getByText('3 of unlimited')).toBeInTheDocument()
    expect(screen.queryByRole('progressbar', { name: 'AI requests this month' })).not.toBeInTheDocument() // no bar without a limit
    expect(screen.getByRole('note')).toHaveTextContent(/Online payments are not set up yet/)
    expect(screen.getByText('Unlimited queries / month')).toBeInTheDocument() // enterprise
  })
  it('lets only billing managers switch plan, via a confirmation, with a JSON body', async () => {
    let body: unknown, ct: string | null = null
    server.use(...stubs(['org:read', 'billing:manage']), http.post('/api/v1/subscriptions/change-plan', async ({ request }) => {
      ct = request.headers.get('content-type'); body = await request.json()
      return HttpResponse.json(SUB({ plan: { code: 'pro', name: 'Pro', price_cents: 4900, limits: {} } }))
    }))
    renderApp('/subscription')
    await userEvent.click(await screen.findByRole('button', { name: 'Switch to Pro' }))
    await userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Switch plan' }))
    await waitFor(() => expect(body).toEqual({ plan_code: 'pro' }))
    expect(ct).toMatch(/application\/json/)
    expect(await screen.findByText('Current plan: Pro')).toBeInTheDocument()
  })
  it('hides switching from people without billing:manage', async () => {
    server.use(...stubs(['org:read']))
    renderApp('/subscription')
    await screen.findByText('Current plan: Free')
    expect(screen.queryByRole('button', { name: /^Switch to (Free|Pro|Enterprise)$/ })).not.toBeInTheDocument()
    expect(screen.getByText('Only organization admins can change the plan.')).toBeInTheDocument()
  })
  it('keeps the current plan when the server refuses the change', async () => {
    server.use(...stubs(['org:read', 'billing:manage']), http.post('/api/v1/subscriptions/change-plan', () => err(409, 'CONFLICT', 'You have 3 database connections but the Free plan allows 2.')))
    renderApp('/subscription')
    await userEvent.click(await screen.findByRole('button', { name: 'Switch to Enterprise' }))
    await userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Switch plan' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(screen.getByText('Current plan: Free')).toBeInTheDocument()
  })
})

const AUD = (n: number, over: Partial<AuditItem> = {}): AuditItem => ({ id: `a${n}`, created_at: '2026-12-01T10:00:00Z', action: 'query.execute', actor_id: 'u1', actor_name: 'Alice', resource_type: 'connection', resource_id: 'c1',
  ip: '10.0.0.1', user_agent: 'x', request_id: 'r', metadata: { rows: 3 }, ...over })
const SEC = (n: number, over: Partial<SecurityItem> = {}): SecurityItem => ({ id: `s${n}`, created_at: '2026-12-01T10:00:00Z', type: 'query.rejected', severity: 'warning', user_id: 'u1', user_name: 'Alice', details: { codes: ['NOT_READ_ONLY'] }, ...over })

describe('Audit & Security page', () => {
  it('lists entries, loads more with the server cursor and filters', async () => {
    const seen: URLSearchParams[] = []
    server.use(...base(['audit:read']), http.get('/api/v1/admin/audit-logs/actions', () => HttpResponse.json(['auth.login', 'query.execute'])),
      http.get('/api/v1/admin/audit-logs', ({ request }) => {
        const p = new URL(request.url).searchParams; seen.push(p)
        return HttpResponse.json(p.get('cursor') === 'c2' ? { items: [AUD(2, { action: 'auth.login', actor_name: null, actor_id: null })], next_cursor: null } : { items: [AUD(1)], next_cursor: 'c2' })
      }))
    renderApp('/audit')
    expect(await screen.findByText('query.execute', { selector: 'code' })).toBeInTheDocument()
    expect(screen.getByText('Alice')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Load more' }))
    expect(await screen.findByText('auth.login', { selector: 'code' })).toBeInTheDocument()
    expect(screen.getByText('System')).toBeInTheDocument() // no actor = system, not a blank
    expect(screen.getByText('2 entries loaded')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
    expect(seen.map((p) => p.get('cursor'))).toEqual([null, 'c2'])
    await userEvent.selectOptions(await screen.findByLabelText('Action'), 'auth.login')
    await waitFor(() => expect(seen.at(-1)!.get('action')).toBe('auth.login'))
    await userEvent.type(screen.getByLabelText('To date'), '2026-12-05')
    await waitFor(() => expect(seen.at(-1)!.get('until')).toBe('2026-12-06T00:00:00.000Z')) // inclusive day -> exclusive bound
  })
  it('shows metadata on demand and never renders it as HTML', async () => {
    server.use(...base(['audit:read']), http.get('/api/v1/admin/audit-logs/actions', () => HttpResponse.json([])),
      http.get('/api/v1/admin/audit-logs', () => HttpResponse.json({ items: [AUD(1, { metadata: { note: '<img src=x onerror=alert(1)>' } })], next_cursor: null })))
    renderApp('/audit')
    await userEvent.click(await screen.findByText('1 field'))
    expect(await screen.findByText(/<img src=x onerror=alert\(1\)>/)).toBeInTheDocument()
    expect(document.body.querySelector('img')).toBeNull()
  })
  it('switches to security events with icon-and-label severities', async () => {
    server.use(...base(['audit:read']), http.get('/api/v1/admin/audit-logs/actions', () => HttpResponse.json([])), http.get('/api/v1/admin/audit-logs', () => HttpResponse.json({ items: [], next_cursor: null })),
      http.get('/api/v1/admin/security-events/types', () => HttpResponse.json(['query.rejected'])),
      http.get('/api/v1/admin/security-events', () => HttpResponse.json({ items: [SEC(1), SEC(2, { severity: 'critical', type: 'token.reuse', user_name: null })], next_cursor: null })))
    renderApp('/audit')
    expect(await screen.findByText('No audit entries')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('tab', { name: 'Security events' }))
    const table = within(await screen.findByRole('table', { name: 'Security events' }))
    expect(table.getByText('Warning')).toBeInTheDocument()
    expect(table.getByText('Critical')).toBeInTheDocument()
    expect(table.getByText('token.reuse')).toBeInTheDocument()
  })
  it('explains when the log cannot be loaded', async () => {
    server.use(...base(['audit:read']), http.get('/api/v1/admin/audit-logs/actions', () => HttpResponse.json([])), http.get('/api/v1/admin/audit-logs', () => err(403, 'FORBIDDEN', 'no')))
    renderApp('/audit')
    expect(await screen.findByText('Could not load the audit log.')).toBeInTheDocument()
  })
})

describe('Platform admin page', () => {
  const U = (over: object = {}) => ({ id: 'x1', email: 'bob@example.com', full_name: 'Bob', is_active: true, email_verified: true, is_super_admin: false, organizations: 1, last_login_at: null, created_at: '2026-01-01T00:00:00Z', ...over })
  const summary = { organizations: 3, users: 5, active_users_30d: 2, queries_this_month: 1200, ai_requests_this_month: 7, ai_tokens_this_month: 9000, plans: [{ name: 'free', count: 2 }, { name: 'pro', count: 1 }] }
  it('is closed to everyone but platform admins', async () => {
    server.use(...base(['org:read']))
    renderApp('/admin')
    expect(await screen.findByText(/only available to platform administrators/)).toBeInTheDocument()
  })
  it('shows the overview, searches organizations and says what it never shows', async () => {
    const qs: (string | null)[] = []
    server.use(...base(['org:read'], { is_super_admin: true }), http.get('/api/v1/admin/platform/summary', () => HttpResponse.json(summary)),
      http.get('/api/v1/admin/platform/organizations', ({ request }) => { qs.push(new URL(request.url).searchParams.get('q')); return HttpResponse.json({ total: 1, items: [{ id: 'o9', name: 'Globex', slug: 'globex', owner_email: 'own@globex.com', created_at: '2026-01-01T00:00:00Z', plan: 'pro', members: 4, connections: 2, queries_this_month: 1200, ai_this_month: 7 }] }) }))
    renderApp('/admin')
    expect(await screen.findByText('1,200')).toBeInTheDocument()
    expect(screen.getByText('free: 2')).toBeInTheDocument()
    expect(screen.getByText(/never customer queries, results or credentials/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('tab', { name: 'Organizations' }))
    expect(await screen.findByText('Globex')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Search organizations'), 'glo')
    await waitFor(() => expect(qs.at(-1)).toBe('glo'))
  })
  it('suspends a user after confirmation and offers no button for yourself or other platform admins', async () => {
    let body: unknown, ct: string | null = null
    server.use(...base(['org:read'], { is_super_admin: true }), http.get('/api/v1/admin/platform/summary', () => HttpResponse.json(summary)),
      http.get('/api/v1/admin/platform/users', () => HttpResponse.json({ total: 3, items: [U(), U({ id: 'u1', email: 'a@example.com', full_name: 'Alice' }), U({ id: 'x2', email: 'boss@example.com', full_name: 'Boss', is_super_admin: true })] })),
      http.patch('/api/v1/admin/platform/users/x1', async ({ request }) => { ct = request.headers.get('content-type'); body = await request.json(); return new HttpResponse(null, { status: 204 }) }))
    renderApp('/admin')
    await userEvent.click(await screen.findByRole('tab', { name: 'Users' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Suspend bob@example.com' }))
    expect(screen.queryByRole('button', { name: /a@example.com/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /boss@example.com/ })).not.toBeInTheDocument()
    await userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Suspend' }))
    await waitFor(() => expect(body).toEqual({ is_active: false }))
    expect(ct).toMatch(/application\/json/)
  })
})

describe('quota errors', () => {
  it('tells the editor user their plan limit was reached and links to the plan', async () => {
    server.use(...base(['query:execute', 'connection:read']).slice(0, 2), http.get('/api/v1/connections', () => HttpResponse.json([{ id: 'c1', name: 'Shop', engine: 'postgresql', host: 'h', port: 5432, database_name: 's', username: 'u', ssl_mode: 'require', workspace_id: null, allow_writes: false, max_rows: 1000, timeout_seconds: 30, status: 'healthy', last_checked_at: null, created_at: '2026-01-01T00:00:00Z' }])),
      http.post('/api/v1/connections/c1/query/validate', () => HttpResponse.json({ valid: true, kind: 'select', errors: [], warnings: [], tables: [] })),
      http.post('/api/v1/connections/c1/query/execute', () => err(402, 'QUOTA_EXCEEDED', 'Your Free plan allows 500 per month and you have used 500.', { limit_key: 'queries_per_month' })))
    renderApp('/editor')
    await userEvent.type(await screen.findByLabelText('SQL editor'), 'select 1')
    await userEvent.click(await screen.findByRole('button', { name: /^Run/ }))
    const alert = await screen.findByText('Plan limit reached')
    expect(alert.closest('[role=alert]')).toHaveTextContent(/allows 500 per month/)
    expect(within(alert.closest('[role=alert]') as HTMLElement).getByRole('link', { name: 'View your plan' })).toHaveAttribute('href', '/subscription')
  })
})
