import { execFileSync } from 'node:child_process'
import { expect, test } from '@playwright/test'

const PASSWORD = 'Str0ngPassw0rd!'
const stackDb = (sql: string) => execFileSync('docker', ['exec', 'sqlstack-db-1', 'psql', '-U', 'sqlassist', '-d', 'sqlassist', '-tA', '-c', sql]).toString().trim()

test('production images: strict CSP does not break the app, Monaco or charts', async ({ page }) => {
  test.setTimeout(120_000)
  const violations: string[] = []
  const external: string[] = []
  page.on('console', (m) => { if (/content security policy|refused to/i.test(m.text())) violations.push(m.text()) })
  page.on('pageerror', (e) => violations.push(`pageerror: ${e.message}`))
  page.on('request', (r) => { const u = r.url(); if (!u.startsWith('http://127.0.0.1:8081') && !u.startsWith('data:') && !u.startsWith('blob:')) external.push(u) })

  const email = `smoke-${Date.now()}@example.com`
  expect((await page.request.post('/api/v1/auth/register', { data: { email, password: PASSWORD, full_name: 'Smoke User', organization_name: 'Smoke Org' } })).status()).toBe(201)
  stackDb(`update users set email_verified_at = now() where email = '${email}'`)
  const token = (await (await page.request.post('/api/v1/auth/login', { data: { email, password: PASSWORD } })).json()).access_token as string
  const mk = await page.request.post('/api/v1/connections', {
    headers: { Authorization: `Bearer ${token}` },
    // the dev Postgres container, reached from inside the backend container via the Docker host
    data: { name: 'Dev DB', engine: 'postgresql', host: 'host.docker.internal', port: 55432, database_name: 'sqlassist_test', username: 'sqlassist', password: 'devpassword', ssl_mode: 'disable' },
  })
  expect(mk.status(), await mk.text()).toBe(201)

  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Welcome, Smoke User' })).toBeVisible()
  await page.getByRole('link', { name: 'SQL Editor' }).click()
  await expect(page.locator('.monaco-editor').first()).toBeVisible({ timeout: 60_000 })
  await page.locator('.monaco-editor').first().click()
  await page.keyboard.insertText("select 'a' as k, 3 as n union all select 'b', 5")
  await expect(page.getByText('Passes safety checks')).toBeVisible()
  await page.getByRole('button', { name: /^Run/ }).click()
  const results = page.getByRole('region', { name: 'Results' })
  await expect(results.getByText('2 rows')).toBeVisible()
  await results.getByRole('tab', { name: /chart/i }).click()
  await expect(results.locator('svg.recharts-surface').first()).toBeVisible()

  await page.getByRole('link', { name: 'Analytics' }).click()
  await expect(page.getByRole('heading', { name: 'Analytics' })).toBeVisible()
  await expect(page.getByText('100.0%', { exact: true })).toBeVisible()
  await page.getByRole('link', { name: 'Subscription' }).click()
  await expect(page.getByText('Current plan: Free')).toBeVisible()
  // no paid plan can be self-granted in production
  await page.getByRole('button', { name: 'Switch to Pro' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Switch plan' }).click()
  await expect(page.getByText('Current plan: Free')).toBeVisible()
  const change = await page.request.post('/api/v1/subscriptions/change-plan', { headers: { Authorization: `Bearer ${token}` }, data: { plan_code: 'pro' } })
  expect(change.status()).toBe(402)
  expect((await change.json()).error.code).toBe('PAYMENT_REQUIRED')

  // the saved theme is applied before first paint by an external script (inline scripts are forbidden by the CSP)
  await page.getByRole('button', { name: /Switch to dark theme/ }).click()
  await page.reload()
  await expect(page.locator('html')).toHaveClass(/dark/)

  // headers on the HTML document itself
  const res = await page.request.get('/')
  expect(res.headers()['content-security-policy']).toContain("script-src 'self'")
  expect(violations).toEqual([])
  expect(external).toEqual([])
})
