import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'
import { getAccessToken, setAccessToken } from '@/lib/api'
import { server } from '@/test/server'
import { renderApp } from '@/test/render'

const ME = {
  id: '1', email: 'a@example.com', full_name: 'Alice', email_verified: true, mfa_enabled: false, is_super_admin: false,
  active_organization_id: 'o1', organizations: [{ id: 'o1', name: 'Acme', slug: 'acme', role: 'org_admin' }],
  permissions: ['connection:create'],
}
const noSession = http.post('/api/v1/auth/refresh', () => HttpResponse.json({ error: { code: 'UNAUTHENTICATED', message: 'x' } }, { status: 401 }))

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }))
afterEach(() => { server.resetHandlers(); setAccessToken(null) })
afterAll(() => server.close())

describe('auth flows (API mocked at the network edge)', () => {
  it('redirects anonymous users to login', async () => {
    server.use(noSession)
    const router = renderApp('/connections')
    await screen.findByRole('heading', { name: 'Sign in' })
    expect(router.state.location.pathname).toBe('/login')
  })

  it('shows client-side validation errors without calling the API', async () => {
    server.use(noSession)
    renderApp('/login')
    await userEvent.click(await screen.findByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('Email is required')).toBeInTheDocument()
    expect(screen.getByText('Password is required')).toBeInTheDocument()
  })

  it('logs in, keeps the token in memory and shows the dashboard', async () => {
    let session = false
    server.use(
      http.post('/api/v1/auth/refresh', () => session ? HttpResponse.json({ access_token: 'tok' }) : HttpResponse.json({}, { status: 401 })),
      http.post('/api/v1/auth/login', async ({ request }) => {
        const b = (await request.json()) as { email: string; password: string }
        expect(b).toMatchObject({ email: 'a@example.com', password: 'Str0ngPassw0rd!' })
        session = true
        return HttpResponse.json({ access_token: 'tok', token_type: 'bearer', expires_in: 900 })
      }),
      http.get('/api/v1/auth/me', ({ request }) => request.headers.get('authorization') === 'Bearer tok' ? HttpResponse.json(ME) : HttpResponse.json({}, { status: 401 })),
    )
    renderApp('/login')
    await userEvent.type(await screen.findByLabelText('Email'), 'a@example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'Str0ngPassw0rd!')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('Welcome, Alice')).toBeInTheDocument()
    expect(getAccessToken()).toBe('tok')
    expect(localStorage.length).toBe(0) // no token persisted in web storage
  })

  it('shows the server error on bad credentials', async () => {
    server.use(noSession, http.post('/api/v1/auth/login', () =>
      HttpResponse.json({ error: { code: 'UNAUTHENTICATED', message: 'Invalid email or password' } }, { status: 401 })))
    renderApp('/login')
    await userEvent.type(await screen.findByLabelText('Email'), 'a@example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'wrong')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid email or password')
  })

  it('asks for the MFA code when the server requires it', async () => {
    server.use(noSession, http.post('/api/v1/auth/login', () =>
      HttpResponse.json({ error: { code: 'UNAUTHENTICATED', message: 'MFA code required or invalid', details: { mfa_required: true } } }, { status: 401 })))
    renderApp('/login')
    await userEvent.type(await screen.findByLabelText('Email'), 'a@example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'x')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByLabelText('Authentication code')).toBeInTheDocument()
  })

  it('register: enforces password rules, then shows confirmation', async () => {
    server.use(noSession, http.post('/api/v1/auth/register', () => HttpResponse.json({ message: 'ok' }, { status: 201 })))
    renderApp('/register')
    await userEvent.type(await screen.findByLabelText('Full name'), 'Alice')
    await userEvent.type(screen.getByLabelText('Email'), 'a@example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'weak')
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByText('Use at least 10 characters')).toBeInTheDocument()
    await userEvent.clear(screen.getByLabelText('Password'))
    await userEvent.type(screen.getByLabelText('Password'), 'Str0ngPassw0rd!')
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByRole('heading', { name: 'Check your email' })).toBeInTheDocument()
  })

  it('register: surfaces a duplicate-email error', async () => {
    server.use(noSession, http.post('/api/v1/auth/register', () =>
      HttpResponse.json({ error: { code: 'CONFLICT', message: 'An account with this email already exists' } }, { status: 409 })))
    renderApp('/register')
    await userEvent.type(await screen.findByLabelText('Full name'), 'Alice')
    await userEvent.type(screen.getByLabelText('Email'), 'a@example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'Str0ngPassw0rd!')
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('already exists')
  })

  it('forgot password shows a neutral confirmation', async () => {
    server.use(noSession, http.post('/api/v1/auth/forgot-password', () => HttpResponse.json({ message: 'x' }, { status: 202 })))
    renderApp('/forgot-password')
    await userEvent.type(await screen.findByLabelText('Email'), 'a@example.com')
    await userEvent.click(screen.getByRole('button', { name: 'Send reset link' }))
    expect(await screen.findByRole('status')).toHaveTextContent('If an account exists')
  })

  it('refreshes the access token once on 401 and retries', async () => {
    let meCalls = 0
    server.use(
      http.post('/api/v1/auth/refresh', () => HttpResponse.json({ access_token: meCalls === 0 ? 't1' : 't2' })),
      http.get('/api/v1/auth/me', ({ request }) => {
        meCalls++
        const ok = request.headers.get('authorization') === 'Bearer t2'
        return ok ? HttpResponse.json(ME) : HttpResponse.json({ error: { code: 'UNAUTHENTICATED', message: 'expired' } }, { status: 401 })
      }),
    )
    renderApp('/')
    expect(await screen.findByText('Welcome, Alice')).toBeInTheDocument()
    await waitFor(() => expect(getAccessToken()).toBe('t2'))
  })

  it('signs out and returns to login', async () => {
    server.use(
      http.post('/api/v1/auth/refresh', () => HttpResponse.json({ access_token: 'tok' })),
      http.get('/api/v1/auth/me', () => HttpResponse.json(ME)),
      http.post('/api/v1/auth/logout', () => new HttpResponse(null, { status: 204 })),
    )
    renderApp('/')
    await userEvent.click(await screen.findByRole('button', { name: /sign out/i }))
    await screen.findByRole('heading', { name: 'Sign in' })
    expect(getAccessToken()).toBeNull()
  })

  it('an unknown page shows not-found instead of a blank screen', async () => {
    server.use(http.post('/api/v1/auth/refresh', () => HttpResponse.json({ access_token: 'tok' })), http.get('/api/v1/auth/me', () => HttpResponse.json(ME)))
    renderApp('/no-such-page')
    expect(await screen.findByText('Page not found')).toBeInTheDocument()
  })
})
