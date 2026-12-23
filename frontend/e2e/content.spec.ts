import { execFileSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { expect, test, type Page } from '@playwright/test'

const PASSWORD = 'Str0ngPassw0rd!'
const psql = (sql: string, db = 'sqlassist') =>
  execFileSync('docker', ['exec', 'infra-postgres-1', 'psql', '-U', 'sqlassist', '-d', db, '-tA', '-c', sql]).toString().trim()

test.beforeAll(() => {
  psql('drop schema if exists e2e_c cascade', 'sqlassist_test')
  psql('create schema e2e_c', 'sqlassist_test')
  psql('create table e2e_c.sales (region text, revenue numeric)', 'sqlassist_test')
  psql("insert into e2e_c.sales values ('North', 120.5), ('South', 80), ('=HYPERLINK(\"http://evil\")', 40)", 'sqlassist_test')
})
test.afterAll(() => {
  psql('drop schema if exists e2e_c cascade', 'sqlassist_test')
  psql("delete from organizations where owner_id in (select id from users where email like 'e2e-content-%')")
  psql("delete from users where email like 'e2e-content-%'")
})

async function setSql(page: Page, sql: string) {
  await page.locator('.monaco-editor').first().click()
  await page.keyboard.press('Control+A')
  await page.keyboard.insertText(sql)
}

test('run -> chart -> save -> history -> dashboard widget; CSV export is formula-safe', async ({ page }) => {
  test.setTimeout(90_000) // a long real-browser journey; the default 30 s is too tight on a loaded machine
  const email = `e2e-content-${Date.now()}@example.com`
  expect((await page.request.post('/api/v1/auth/register', { data: { email, password: PASSWORD, full_name: 'Content User', organization_name: 'Content Org' } })).status()).toBe(201)
  psql(`update users set email_verified_at = now() where email = '${email}'`)
  const token = (await (await page.request.post('/api/v1/auth/login', { data: { email, password: PASSWORD } })).json()).access_token
  expect((await page.request.post('/api/v1/connections', {
    headers: { Authorization: `Bearer ${token}` },
    data: { name: 'Sales DB', engine: 'postgresql', host: '127.0.0.1', port: 55432, database_name: 'sqlassist_test', username: 'sqlassist', password: 'devpassword', ssl_mode: 'disable' },
  })).status()).toBe(201)

  // 1. run a real query in the editor, view it as a chart, then back as a table
  await page.goto('/editor')
  await expect(page.locator('.monaco-editor').first()).toBeVisible({ timeout: 60_000 })
  await setSql(page, 'select region, revenue from e2e_c.sales order by revenue desc')
  await expect(page.getByText('Passes safety checks')).toBeVisible()
  await page.getByRole('button', { name: /^Run/ }).click()
  const results = page.getByRole('region', { name: 'Results' })
  await expect(results.getByText('3 rows')).toBeVisible()
  await results.getByRole('tab', { name: /chart/i }).click()
  await expect(results.getByRole('img', { name: /chart of revenue by region/ })).toBeVisible()
  await expect(results.locator('svg.recharts-surface').first()).toBeVisible()
  await results.getByRole('tab', { name: /table/i }).click()
  await expect(results.getByRole('cell', { name: 'North' })).toBeVisible()

  // 2. CSV export: re-validated and re-run on the server; formula cells are neutralised, UTF-8 BOM present
  const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: /Export CSV/ }).click()])
  expect(download.suggestedFilename()).toMatch(/\.csv$/)
  const csv = readFileSync((await download.path())!, 'utf-8')
  expect(csv.charCodeAt(0)).toBe(0xfeff)
  expect(csv).toContain("'=HYPERLINK") // never a live formula
  expect(csv).not.toMatch(/(^|,)=HYPERLINK/m)

  // 3. save it (visible to the whole organization)
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  const dlg = page.getByRole('dialog')
  await dlg.getByLabel('Title').fill('Revenue by region')
  await dlg.getByLabel('Tags (comma separated)').fill('finance')
  await dlg.getByRole('button', { name: /^Save/ }).click()
  await expect(page.getByText('Query saved')).toBeVisible()

  // 4. history recorded the run
  await page.getByRole('link', { name: 'Query History' }).click()
  await expect(page.getByRole('heading', { name: 'Query History' })).toBeVisible()
  await expect(page.getByRole('table', { name: 'Query history' }).getByText(/select region, revenue from e2e_c\.sales/).first()).toBeVisible()
  await expect(page.getByRole('table', { name: 'Query history' }).getByText('Success').first()).toBeVisible()

  // 5. saved queries page lists it, filterable by tag
  await page.getByRole('link', { name: 'Saved Queries' }).click()
  await expect(page.getByRole('article', { name: 'Revenue by region' })).toBeVisible()
  await page.getByRole('button', { name: 'Filter by tag finance' }).click()
  await expect(page.getByRole('article', { name: 'Revenue by region' })).toBeVisible()

  // 6. dashboard with a widget built from the saved query; data is fetched live
  await page.getByRole('link', { name: 'Dashboards' }).click()
  await expect(page.getByText('No dashboards yet')).toBeVisible()
  await page.getByRole('button', { name: /New dashboard/ }).click()
  await page.getByLabel('Name').fill('Sales overview')
  await page.getByRole('button', { name: 'Create' }).click()
  await expect(page.getByRole('heading', { name: 'Sales overview' })).toBeVisible()
  await page.getByRole('button', { name: /Add widget/ }).click()
  const add = page.getByRole('dialog')
  await add.getByLabel('Saved query').selectOption({ label: 'Revenue by region' })
  await add.getByRole('button', { name: 'Preview data' }).click()
  await expect(add.getByRole('img', { name: /chart of revenue by region/ })).toBeVisible()
  await add.getByRole('button', { name: 'Add to dashboard' }).click()
  const widget = page.getByRole('region', { name: 'Revenue by region' })
  await expect(widget.getByRole('img', { name: /chart of revenue by region/ })).toBeVisible()

  // 7. survives a reload (persisted server-side, not client state)
  await page.reload()
  await expect(page.getByRole('region', { name: 'Revenue by region' }).getByRole('img')).toBeVisible()

  // 8. deleting the saved query removes its widget (documented cascade)
  await page.getByRole('link', { name: 'Saved Queries' }).click()
  await page.getByRole('button', { name: 'Delete Revenue by region' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click()
  await expect(page.getByText('No saved queries yet')).toBeVisible()
  await page.getByRole('link', { name: 'Dashboards' }).click()
  await page.getByRole('link', { name: /Sales overview/ }).click()
  await expect(page.getByText('This dashboard is empty')).toBeVisible()
})
