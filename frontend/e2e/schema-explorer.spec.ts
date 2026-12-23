import { execFileSync } from 'node:child_process'
import { expect, test } from '@playwright/test'

const PASSWORD = 'Str0ngPassw0rd!'
const psql = (sql: string, db = 'sqlassist') =>
  execFileSync('docker', ['exec', 'infra-postgres-1', 'psql', '-U', 'sqlassist', '-d', db, '-tA', '-c', sql]).toString().trim()

test.beforeAll(() => {
  psql('drop schema if exists e2e_shop cascade', 'sqlassist_test')
  psql('create schema e2e_shop', 'sqlassist_test')
  psql('create table e2e_shop.e2e_customers (id serial primary key, email text not null unique)', 'sqlassist_test')
  psql("create table e2e_shop.e2e_orders (id serial primary key, customer_id int not null references e2e_shop.e2e_customers(id) on delete cascade, status text default 'new')", 'sqlassist_test')
})
test.afterAll(() => {
  psql('drop schema if exists e2e_shop cascade', 'sqlassist_test')
  psql("delete from organizations where owner_id in (select id from users where email like 'e2e-schema-%')")
  psql("delete from users where email like 'e2e-schema-%'")
})

test('explore a real database: tables, columns, keys, relationships, search, refresh', async ({ page }) => {
  const email = `e2e-schema-${Date.now()}@example.com`
  expect((await page.request.post('/api/v1/auth/register', { data: { email, password: PASSWORD, full_name: 'Schema User', organization_name: 'Schema Org' } })).status()).toBe(201)
  psql(`update users set email_verified_at = now() where email = '${email}'`)
  const login = await page.request.post('/api/v1/auth/login', { data: { email, password: PASSWORD } })
  const token = (await login.json()).access_token
  const created = await page.request.post('/api/v1/connections', {
    headers: { Authorization: `Bearer ${token}` },
    data: { name: 'Shop DB', engine: 'postgresql', host: '127.0.0.1', port: 55432, database_name: 'sqlassist_test', username: 'sqlassist', password: 'devpassword', ssl_mode: 'disable' },
  })
  expect(created.status()).toBe(201)

  // the API login above already set the httpOnly refresh cookie in this browser context: the app restores the session
  await page.goto('/')
  await page.getByRole('link', { name: 'Schema Explorer' }).click()

  const aside = page.getByRole('complementary', { name: 'Tables' })
  const tables = aside
  await expect(tables.getByRole('button', { name: /^e2e_shop/ })).toBeVisible()
  await expect(page.getByText('Select a table')).toBeVisible()

  await tables.getByRole('button', { name: 'e2e_orders', exact: true }).click()
  const detail = page.getByRole('region', { name: 'Table details' })
  await expect(detail.getByRole('heading', { name: 'e2e_shop.e2e_orders' })).toBeVisible()
  await expect(detail.getByRole('row', { name: /customer_id.*integer.*no.*FK/ })).toBeVisible()
  await expect(detail.getByRole('row', { name: /^id .*PK/ })).toBeVisible()
  await expect(detail.getByText(/ON DELETE CASCADE/)).toBeVisible()
  await expect(detail.getByText('e2e_orders_pkey (id)')).toBeVisible()

  // follow the foreign key to the referenced table; incoming relationship lists orders
  await detail.getByRole('list', { name: 'References' }).getByRole('button').click()
  await expect(detail.getByRole('heading', { name: 'e2e_shop.e2e_customers' })).toBeVisible()
  await expect(detail.getByRole('list', { name: 'Referenced by' }).getByText('e2e_orders')).toBeVisible()
  expect(page.url()).toContain('table=e2e_shop.e2e_customers')

  // search by column name
  await page.getByLabel('Search tables and columns').fill('status')
  await expect(tables.getByRole('button', { name: 'e2e_orders', exact: true })).toBeVisible()
  await expect(tables.getByRole('button', { name: 'e2e_customers', exact: true })).toHaveCount(0)

  // schema changes show up after refresh (cached snapshot until then)
  psql('alter table e2e_shop.e2e_orders add column note text', 'sqlassist_test')
  await page.getByLabel('Search tables and columns').fill('')
  await tables.getByRole('button', { name: 'e2e_orders', exact: true }).click()
  await expect(detail.getByRole('cell', { name: 'note', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: 'Refresh', exact: true }).click()
  await expect(detail.getByRole('cell', { name: 'note', exact: true })).toBeVisible()
})
