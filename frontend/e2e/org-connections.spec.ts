import { execFileSync } from 'node:child_process'
import { expect, test, type Page } from '@playwright/test'

const PASSWORD = 'Str0ngPassw0rd!'
const psql = (sql: string) =>
  execFileSync('docker', ['exec', 'infra-postgres-1', 'psql', '-U', 'sqlassist', '-tA', '-c', sql]).toString().trim()

async function signup(page: Page, email: string, org: string) {
  const r = await page.request.post('/api/v1/auth/register', { data: { email, password: PASSWORD, full_name: 'E2E Admin', organization_name: org } })
  expect(r.status()).toBe(201)
  psql(`update users set email_verified_at = now() where email = '${email}'`)
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: /Welcome/ })).toBeVisible()
}

test.afterAll(() => {
  psql("delete from organizations where owner_id in (select id from users where email like 'e2e-org-%')")
  psql("delete from users where email like 'e2e-org-%'")
})

test('connections: validate, test, save (encrypted at rest), re-test, delete', async ({ page }) => {
  await signup(page, `e2e-org-${Date.now()}@example.com`, 'Conn Org')
  await page.getByRole('link', { name: 'Database Connections' }).click()
  await expect(page.getByText('No connections yet')).toBeVisible()

  await page.getByRole('button', { name: 'Add connection' }).click()
  const dlg = page.getByRole('dialog')
  await dlg.getByRole('button', { name: 'Save connection' }).click()
  await expect(dlg.getByText('Name is required', { exact: true })).toBeVisible()

  await dlg.getByLabel('Connection name').fill('Local PG')
  await dlg.getByLabel('SSL mode').selectOption('disable')
  await dlg.getByLabel('Host').fill('127.0.0.1')
  await dlg.getByLabel('Port').fill('55432')
  await dlg.getByLabel('Database').fill('sqlassist_test')
  await dlg.getByLabel('Username').fill('sqlassist')
  await dlg.getByLabel('Password').fill('wrong-password')
  await dlg.getByRole('button', { name: 'Test connection' }).click()
  await expect(dlg.getByText(/Authentication failed/)).toBeVisible()
  await expect(dlg).not.toContainText('wrong-password')

  await dlg.getByLabel('Password').fill('devpassword')
  await dlg.getByRole('button', { name: 'Test connection' }).click()
  await expect(dlg.getByText(/Connected \(/)).toBeVisible()
  await expect(dlg.getByText(/read-only user/).first()).toBeVisible() // superuser => warning
  await dlg.getByRole('button', { name: 'Save connection' }).click()

  const row = page.getByRole('listitem').filter({ hasText: 'Local PG' })
  await expect(row).toBeVisible()
  await expect(row).toContainText('unknown')
  expect(await page.content()).not.toContain('devpassword')
  const stored = psql("select password_encrypted from database_connections where name = 'Local PG'")
  expect(stored.startsWith('v1.')).toBe(true)
  expect(stored).not.toContain('devpassword')

  await row.getByRole('button', { name: 'Test' }).click()
  await expect(row).toContainText('healthy')

  await row.getByRole('button', { name: 'Delete Local PG' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click()
  await expect(page.getByText('No connections yet')).toBeVisible()
})

test('team: invite, pending list, revoke; viewer sees no management controls', async ({ page, browser }) => {
  const admin = `e2e-org-a-${Date.now()}@example.com`
  const viewer = `e2e-org-v-${Date.now()}@example.com`
  await signup(page, admin, 'Team Org')
  await page.getByRole('link', { name: 'Team Management' }).click()
  await page.getByLabel('Invitee email').fill(viewer)
  await page.getByLabel('Role', { exact: true }).selectOption('viewer')
  await page.getByRole('button', { name: 'Invite' }).click()
  const pending = page.getByRole('region', { name: 'Pending invitations' })
  await expect(pending).toContainText(viewer)
  await pending.getByRole('button', { name: 'Revoke' }).click()
  await expect(pending).toHaveCount(0)

  // A viewer member: no invite form, no add-connection button.
  const ctx = await browser.newContext({ baseURL: 'http://127.0.0.1:5199' })
  const vp = await ctx.newPage()
  await vp.request.post('/api/v1/auth/register', { data: { email: viewer, password: PASSWORD, full_name: 'View Er' } })
  psql(`update users set email_verified_at = now() where email = '${viewer}'`)
  psql(`insert into organization_members(organization_id, user_id, role_id) select o.id, u.id, r.id from organizations o join users ou on ou.id=o.owner_id and ou.email='${admin}', users u, roles r where u.email='${viewer}' and r.name='viewer' and r.scope='organization'`)
  const orgId = psql(`select o.id from organizations o join users u on u.id=o.owner_id where u.email='${admin}'`)
  const login = await vp.request.post('/api/v1/auth/login', { data: { email: viewer, password: PASSWORD, organization_id: orgId } })
  expect(login.status()).toBe(200)
  await vp.goto('/team')
  await expect(vp.getByText('E2E Admin')).toBeVisible()
  await expect(vp.getByLabel('Invitee email')).toHaveCount(0)
  await vp.getByRole('link', { name: 'Database Connections' }).click()
  await expect(vp.getByRole('button', { name: 'Add connection' })).toHaveCount(0)
  await ctx.close()
})
