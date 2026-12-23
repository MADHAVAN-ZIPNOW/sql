import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { ApiError, setAccessToken } from '@/lib/api'
import { renderApp } from '@/test/render'
import { server } from '@/test/server'
import { aiErrorMessage, assistantTurn, type AIResult } from './api'

const ME = (perms: string[]) => ({ id: '1', email: 'a@example.com', full_name: 'Alice', email_verified: true, mfa_enabled: false, is_super_admin: false,
  active_organization_id: 'o1', organizations: [{ id: 'o1', name: 'Acme', slug: 'acme', role: 'analyst' }], permissions: perms })
const CONN = (id: string, name: string) => ({ id, name, engine: 'postgresql', host: 'h', port: 5432, database_name: 'shop', username: 'u', ssl_mode: 'require',
  workspace_id: null, allow_writes: false, max_rows: 1000, timeout_seconds: 30, status: 'healthy', last_checked_at: null, created_at: '2026-01-01T00:00:00Z' })
const RESULT = (over: Partial<AIResult> = {}): AIResult => ({
  connection_id: 'c1', task: 'generate', sql: 'SELECT count(*) FROM public.orders', explanation: 'Counts all orders.', assumptions: ['All time'],
  suggestions: [], tables_used: ['public.orders'], is_read_only: true, warnings: [], usage: { model: 'm', input_tokens: 100, output_tokens: 20 },
  context: { tables_in_prompt: 3, total_tables: 3, narrowed: false }, ...over })
const base = (perms = ['ai:generate', 'connection:read']) => [
  http.post('/api/v1/auth/refresh', () => HttpResponse.json({ access_token: 'tok' })),
  http.get('/api/v1/auth/me', () => HttpResponse.json(ME(perms))),
  http.get('/api/v1/connections', () => HttpResponse.json([CONN('c1', 'Shop'), CONN('c2', 'Other')])),
]

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }))
afterEach(() => { server.resetHandlers(); setAccessToken(null) })
afterAll(() => server.close())

const ask = async (q: string) => {
  await userEvent.type(await screen.findByLabelText('Your question'), q)
  await userEvent.click(screen.getByRole('button', { name: /Ask/ }))
}

describe('ai api helpers', () => {
  it('maps errors to safe user messages', () => {
    expect(aiErrorMessage(new ApiError(503, 'AI_UNAVAILABLE', 'x', { reason: 'not_configured' }))).toMatch(/not configured/)
    expect(aiErrorMessage(new ApiError(429, 'RATE_LIMITED', 'x'))).toMatch(/too quickly/)
    expect(aiErrorMessage(new ApiError(502, 'AI_BAD_RESPONSE', 'The AI returned an unreadable response.'))).toBe('The AI returned an unreadable response.')
    expect(aiErrorMessage(new TypeError('boom'))).toBe('Something went wrong. Please try again.')
  })
  it('replays an answer as assistant history', () => {
    expect(JSON.parse(assistantTurn(RESULT()).content)).toEqual({ sql: 'SELECT count(*) FROM public.orders', explanation: 'Counts all orders.' })
  })
})

describe('AI assistant page', () => {
  it('asks a question and shows SQL, explanation, read-only badge and assumptions', async () => {
    let body: unknown, contentType: string | null = null
    server.use(...base(), http.post('/api/v1/connections/c1/ai/generate', async ({ request }) => { contentType = request.headers.get('content-type'); body = await request.json(); return HttpResponse.json(RESULT()) }))
    renderApp('/assistant')
    await ask('How many orders are there?')
    const answer = within(await screen.findByRole('article', { name: 'Generated query' }))
    expect(answer.getByLabelText('Generated SQL')).toHaveTextContent('SELECT count(*) FROM public.orders')
    expect(answer.getByText('Counts all orders.')).toBeInTheDocument()
    expect(answer.getByText('Read-only')).toBeInTheDocument()
    expect(answer.getByText('All time')).toBeInTheDocument()
    expect(answer.getByText('120 tokens')).toBeInTheDocument()
    expect(contentType).toBe('application/json') // FastAPI rejects text/plain bodies with 422
    expect(body).toEqual({ question: 'How many orders are there?', history: [] })
    expect(screen.getByLabelText('Your question')).toHaveValue('')
  })

  it('sends earlier turns as history on a follow-up and resets when switching connection', async () => {
    const bodies: { question: string; history: unknown[] }[] = []
    server.use(...base(), http.post('/api/v1/connections/:id/ai/generate', async ({ request }) => { bodies.push(await request.json() as never); return HttpResponse.json(RESULT()) }))
    renderApp('/assistant')
    await ask('first question')
    await screen.findByRole('article')
    await ask('and now by month')
    await vi.waitFor(() => expect(bodies).toHaveLength(2))
    expect(bodies[1]?.history).toEqual([{ role: 'user', content: 'first question' }, { role: 'assistant', content: JSON.stringify({ sql: 'SELECT count(*) FROM public.orders', explanation: 'Counts all orders.' }) }])
    await userEvent.selectOptions(screen.getByLabelText('Connection'), 'c2')
    expect(screen.queryByRole('article')).toBeNull()
    await ask('fresh start')
    await vi.waitFor(() => expect(bodies).toHaveLength(3))
    expect(bodies[2]?.history).toEqual([])
  })

  it('flags non-read-only SQL and shows warnings', async () => {
    server.use(...base(), http.post('/api/v1/connections/c1/ai/generate', () => HttpResponse.json(RESULT({ sql: 'DELETE FROM public.orders', is_read_only: false, warnings: ['This statement is not a read-only query and cannot be run in read-only mode.'] }))))
    renderApp('/assistant')
    await ask('delete all orders')
    expect(await screen.findByText('Not read-only')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('not a read-only query')
  })

  it('explains a generated query through the explain endpoint', async () => {
    let sent: unknown
    server.use(...base(), http.post('/api/v1/connections/c1/ai/generate', () => HttpResponse.json(RESULT())),
      http.post('/api/v1/connections/c1/ai/explain', async ({ request }) => { sent = await request.json(); return HttpResponse.json(RESULT({ task: 'explain', explanation: 'Step by step.' })) }))
    renderApp('/assistant')
    await ask('count orders')
    await userEvent.click(await screen.findByRole('button', { name: 'Explain' }))
    expect(await screen.findByRole('article', { name: 'Explanation' })).toHaveTextContent('Step by step.')
    expect(sent).toEqual({ sql: 'SELECT count(*) FROM public.orders' })
  })

  it('shows a clear message when the server has no API key, and keeps the question flow usable', async () => {
    server.use(...base(), http.post('/api/v1/connections/c1/ai/generate', () => HttpResponse.json({ error: { code: 'AI_UNAVAILABLE', message: 'The AI assistant is not configured on this server.', details: { reason: 'not_configured' } } }, { status: 503 })))
    renderApp('/assistant')
    await ask('anything')
    expect(await screen.findByRole('alert')).toHaveTextContent(/not configured.*API key/)
    expect(screen.getByRole('button', { name: /Ask/ })).toBeDisabled() // empty input again
  })

  it('does not allow sending a too-short question', async () => {
    server.use(...base())
    renderApp('/assistant')
    await userEvent.type(await screen.findByLabelText('Your question'), 'hi')
    expect(screen.getByRole('button', { name: /Ask/ })).toBeDisabled()
  })

  it('hides the assistant from roles without ai:generate', async () => {
    server.use(...base(['connection:read']))
    renderApp('/assistant')
    expect(await screen.findByText('AI assistant unavailable')).toBeInTheDocument()
    expect(screen.queryByLabelText('Your question')).toBeNull()
  })

  it('points to connections when there are none', async () => {
    server.use(http.get('/api/v1/connections', () => HttpResponse.json([])), ...base())
    renderApp('/assistant')
    expect(await screen.findByText('No connections yet')).toBeInTheDocument()
  })
})
