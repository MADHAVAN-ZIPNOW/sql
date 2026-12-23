import { execFileSync } from 'node:child_process'
import { expect, test } from '@playwright/test'

const PASSWORD = 'Str0ngPassw0rd!'
const psql = (sql: string, db = 'sqlassist') =>
  execFileSync('docker', ['exec', 'infra-postgres-1', 'psql', '-U', 'sqlassist', '-d', db, '-tA', '-c', sql]).toString().trim()
const CONN = { engine: 'postgresql', host: '127.0.0.1', port: 55432, database_name: 'sqlassist_test', username: 'sqlassist', password: 'devpassword', ssl_mode: 'disable' }

test.afterAll(() => {
  psql("delete from organizations where owner_id in (select id from users where email like 'e2e-admin-%')")
  psql("delete from users where email like 'e2e-admin-%'")
})

test('analytics, audit & security, plan limits, subscription and platform admin work end to end', async ({ page, browser }) => {
  test.setTimeout(90_000) // a long real-browser journey; the default 30 s is too tight on a loaded machine
  const stamp = Date.now()
  const owner = `e2e-admin-owner-${stamp}@example.com`
  const boss = `e2e-admin-boss-${stamp}@example.com`
  for (const [email, org] of [[owner, `Admin E2E Org ${stamp}`], [boss, `Boss Org ${stamp}`]] as const) {
    expect((await page.request.post('/api/v1/auth/register', { data: { email, password: PASSWORD, full_name: email.includes('boss') ? 'Boss User' : 'Owner User', organization_name: org } })).status()).toBe(201)
    psql(`update users set email_verified_at = now() where email = '${email}'`)
  }
  psql(`insert into user_roles(user_id, role_id) select u.id, r.id from users u, roles r where u.email = '${boss}' and r.name = 'super_admin'`)

  const token = (await (await page.request.post('/api/v1/auth/login', { data: { email: owner, password: PASSWORD } })).json()).access_token as string
  const auth = { Authorization: `Bearer ${token}` }
  const mk = (name: string) => page.request.post('/api/v1/connections', { headers: auth, data: { ...CONN, name } })
  expect((await mk('Main')).status()).toBe(201)
  const connId = (await (await page.request.get('/api/v1/connections', { headers: auth })).json())[0].id as string
  const run = (sql: string) => page.request.post(`/api/v1/connections/${connId}/query/execute`, { headers: auth, data: { sql } })
  expect((await run('select 1 as one')).status()).toBe(200)
  expect((await run('select 2 as two')).status()).toBe(200)
  expect((await run('delete from users')).status()).toBe(422) // blocked: counts as a security event, not as usage

  // plan limit: Free allows 2 connections
  expect((await mk('Second')).status()).toBe(201)
  const third = await mk('Third')
  expect(third.status()).toBe(402)
  expect((await third.json()).error.code).toBe('QUOTA_EXCEEDED')

  // analytics reflect exactly what happened
  await page.goto('/')
  await page.getByRole('link', { name: 'Analytics' }).click()
  await expect(page.getByRole('heading', { name: 'Analytics' })).toBeVisible()
  await expect(page.getByText('66.7%')).toBeVisible() // 2 of 3
  await expect(page.getByText('1 blocked by safety checks')).toBeVisible()
  await expect(page.getByRole('img', { name: /bar chart of Succeeded, Failed, Blocked by day/ })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Most active people' }).getByText('Owner User')).toBeVisible()
  await expect(page.getByRole('region', { name: 'Slowest queries' })).toBeVisible()

  // audit & security viewer
  await page.getByRole('link', { name: 'Audit & Security' }).click()
  await expect(page.getByRole('table', { name: 'Audit log' }).getByText('query.execute', { exact: true }).first()).toBeVisible()
  await page.getByRole('tab', { name: 'Security events' }).click()
  const sec = page.getByRole('table', { name: 'Security events' })
  await expect(sec.getByText('query.rejected')).toBeVisible()
  await expect(sec.getByText('Warning')).toBeVisible()
  // the audit trail cannot be rewritten, even by someone with database access through the app's own role
  expect(() => psql("update audit_logs set action = 'tampered'")).toThrow()
  expect(psql("select count(*) from audit_logs where action = 'tampered'")).toBe('0')

  // subscription: meters, then upgrade lifts the connection limit
  await page.getByRole('link', { name: 'Subscription' }).click()
  await expect(page.getByText('Current plan: Free')).toBeVisible()
  await expect(page.getByRole('progressbar', { name: 'Queries this month' })).toHaveAttribute('aria-valuenow', '2')
  await expect(page.getByRole('progressbar', { name: 'Database connections' })).toHaveAttribute('aria-valuenow', '2')
  await page.getByRole('button', { name: 'Switch to Pro' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Switch plan' }).click()
  await expect(page.getByText('Current plan: Pro')).toBeVisible()
  expect((await mk('Third')).status()).toBe(201)

  // platform admin (a different person, in a separate browser session)
  const ctx = await browser.newContext({ baseURL: 'http://127.0.0.1:5199' })
  try {
    expect((await ctx.request.post('/api/v1/auth/login', { data: { email: boss, password: PASSWORD } })).status()).toBe(200)
    const p2 = await ctx.newPage()
    await p2.goto('/admin')
    await expect(p2.getByRole('heading', { name: 'Platform Admin' })).toBeVisible()
    await p2.getByRole('tab', { name: 'Organizations' }).click()
    await p2.getByLabel('Search organizations').fill(`Admin E2E Org ${stamp}`)
    const row = p2.getByRole('row', { name: new RegExp(`Admin E2E Org ${stamp}`) })
    await expect(row).toBeVisible()
    await expect(row.getByText('pro')).toBeVisible()
    await p2.getByRole('tab', { name: 'Users' }).click()
    await p2.getByLabel('Search users').fill(owner)
    await p2.getByRole('button', { name: `Suspend ${owner}` }).click()
    await p2.getByRole('dialog').getByRole('button', { name: 'Suspend' }).click()
    await expect(p2.getByText('Suspended', { exact: true })).toBeVisible()
    // the suspended user's existing session stops working immediately
    expect((await page.request.get('/api/v1/auth/me', { headers: auth })).status()).toBe(401)
    // and a regular user cannot reach the platform API
    const other = await page.request.get('/api/v1/admin/platform/users', { headers: auth })
    expect([401, 403]).toContain(other.status())
  } finally {
    await ctx.close()
  }
})
