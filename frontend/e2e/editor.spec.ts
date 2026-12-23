import { execFileSync } from 'node:child_process'
import { expect, test, type Page } from '@playwright/test'

const PASSWORD = 'Str0ngPassw0rd!'
const psql = (sql: string, db = 'sqlassist') =>
  execFileSync('docker', ['exec', 'infra-postgres-1', 'psql', '-U', 'sqlassist', '-d', db, '-tA', '-c', sql]).toString().trim()

test.beforeAll(() => {
  psql('drop schema if exists e2e_q cascade', 'sqlassist_test')
  psql('create schema e2e_q', 'sqlassist_test')
  psql('create table e2e_q.e2e_items (id int primary key, name text, big bigint)', 'sqlassist_test')
  psql("insert into e2e_q.e2e_items values (1, 'alpha', 9007199254740993), (2, null, 2), (3, 'gamma', 3)", 'sqlassist_test')
})
test.afterAll(() => {
  psql('drop schema if exists e2e_q cascade', 'sqlassist_test')
  psql("delete from organizations where owner_id in (select id from users where email like 'e2e-editor-%')")
  psql("delete from users where email like 'e2e-editor-%'")
})

// Monaco auto-closes quotes/brackets when typing, so set the text the way a paste would.
async function setSql(page: Page, sql: string) {
  await page.locator('.monaco-editor').first().click()
  await page.keyboard.press('Control+A')
  await page.keyboard.insertText(sql)
}

test('write and run real queries in the Monaco editor; unsafe SQL is blocked; failures can be fixed', async ({ page }) => {
  const cdn: string[] = []
  page.on('request', (r) => { if (!r.url().includes('127.0.0.1') && !r.url().startsWith('data:') && !r.url().startsWith('blob:')) cdn.push(r.url()) })

  const email = `e2e-editor-${Date.now()}@example.com`
  expect((await page.request.post('/api/v1/auth/register', { data: { email, password: PASSWORD, full_name: 'Editor User', organization_name: 'Editor Org' } })).status()).toBe(201)
  psql(`update users set email_verified_at = now() where email = '${email}'`)
  const token = (await (await page.request.post('/api/v1/auth/login', { data: { email, password: PASSWORD } })).json()).access_token
  expect((await page.request.post('/api/v1/connections', {
    headers: { Authorization: `Bearer ${token}` },
    data: { name: 'Items DB', engine: 'postgresql', host: '127.0.0.1', port: 55432, database_name: 'sqlassist_test', username: 'sqlassist', password: 'devpassword', ssl_mode: 'disable' },
  })).status()).toBe(201)

  await page.goto('/')
  await page.getByRole('link', { name: 'SQL Editor' }).click()
  await expect(page.getByRole('heading', { name: 'SQL Editor' })).toBeVisible()
  await expect(page.locator('.monaco-editor').first()).toBeVisible({ timeout: 60_000 })
  await expect(page.getByRole('button', { name: /^Run/ })).toBeDisabled()

  // 1. a real query: validated, run with the button, typed results incl. NULL and a > 2^53 integer
  await setSql(page, 'select id, name, big from e2e_q.e2e_items order by id')
  await expect(page.getByText('Passes safety checks')).toBeVisible()
  await page.getByRole('button', { name: /^Run/ }).click()
  const results = page.getByRole('region', { name: 'Results' })
  await expect(results.getByText('3 rows')).toBeVisible()
  await expect(results.getByRole('columnheader', { name: /^name\s*text/ })).toBeVisible()
  await expect(results.getByRole('cell', { name: 'alpha' })).toBeVisible()
  await expect(results.getByRole('cell', { name: 'NULL' })).toBeVisible()
  await expect(results.getByRole('cell', { name: '9007199254740993', exact: true })).toBeVisible() // no JS precision loss

  // 2. Ctrl+Enter inside the editor runs it too
  await setSql(page, 'select count(*) as n from e2e_q.e2e_items')
  await expect(page.getByText('Passes safety checks')).toBeVisible()
  await page.locator('.monaco-editor').first().click()
  await page.keyboard.press('Control+Enter')
  await expect(results.getByRole('cell', { name: '3', exact: true })).toBeVisible()

  // 3. destructive SQL is blocked before it is ever sent, and the data is untouched
  await setSql(page, 'delete from e2e_q.e2e_items')
  await expect(page.getByRole('alert').filter({ hasText: /not a read-only query/ })).toBeVisible()
  await expect(page.getByRole('button', { name: /^Run/ })).toBeDisabled()
  expect(psql('select count(*) from e2e_q.e2e_items', 'sqlassist_test')).toBe('3')
  await setSql(page, 'select pg_sleep(30)')
  await expect(page.getByRole('alert').filter({ hasText: /pg_sleep\(\) is not allowed/ })).toBeVisible()

  // 4. a query the DB rejects shows its message; "Fix with AI" degrades honestly without an API key
  await setSql(page, 'select nope from e2e_q.e2e_items')
  await expect(page.getByText('Passes safety checks')).toBeVisible()
  await page.getByRole('button', { name: /^Run/ }).click()
  await expect(page.getByText('Query failed')).toBeVisible()
  await expect(page.getByText(/column "nope" does not exist/)).toBeVisible()
  await page.getByRole('button', { name: /Fix with AI/ }).click()
  if (!process.env.ANTHROPIC_API_KEY) await expect(page.getByText(/not configured/i)).toBeVisible()

  // Monaco is served locally: nothing was fetched from a third-party CDN
  expect(cdn).toEqual([])
})
