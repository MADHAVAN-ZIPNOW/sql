import { execFileSync } from 'node:child_process'
import { expect, test } from '@playwright/test'

const PASSWORD = 'Str0ngPassw0rd!'

/** Test-only shortcut: the app has no SMTP yet, so mark the user verified directly in the dev DB. */
function verifyInDb(email: string) {
  execFileSync('docker', ['exec', 'infra-postgres-1', 'psql', '-U', 'sqlassist', '-c',
    `update users set email_verified_at = now() where email = '${email}'`])
}

test('anonymous visitors are redirected to login', async ({ page }) => {
  await page.goto('/connections')
  await expect(page).toHaveURL(/\/login$/)
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
})

test('register -> verify -> login -> dashboard -> refresh keeps session -> logout', async ({ page }) => {
  const email = `e2e-${Date.now()}@example.com`
  await page.goto('/register')
  await page.getByLabel('Full name').fill('E2E User')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Organization (optional)').fill('E2E Org')
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('heading', { name: 'Check your email' })).toBeVisible()

  // Unverified accounts cannot sign in.
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toContainText('not verified')

  verifyInDb(email)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Welcome, E2E User' })).toBeVisible()
  await expect(page.getByText('E2E Org').first()).toBeVisible()

  // Session survives a full reload via the httpOnly refresh cookie; nothing sensitive in web storage.
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Welcome, E2E User' })).toBeVisible()
  expect(await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))).not.toMatch(/eyJ/)
  const cookies = await page.context().cookies()
  expect(cookies.find((c) => c.name === 'refresh_token')?.httpOnly).toBe(true)

  await page.getByRole('link', { name: 'Subscription' }).click()
  await expect(page.getByRole('heading', { name: 'Subscription' })).toBeVisible()
  await expect(page.getByText('Current plan: Free')).toBeVisible()

  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL(/\/login$/)
  await page.goto('/')
  await expect(page).toHaveURL(/\/login$/)
})

test('wrong password shows a generic error', async ({ page }) => {
  await page.goto('/login')
  await page.getByLabel('Email').fill('nobody@example.com')
  await page.getByLabel('Password').fill('whatever')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toHaveText('Invalid email or password')
})

test('theme toggle persists across reloads', async ({ page }) => {
  await page.goto('/login')
  const before = await page.evaluate(() => document.documentElement.classList.contains('dark'))
  await page.evaluate((d) => { localStorage.setItem('theme', d ? 'light' : 'dark') }, before)
  await page.reload()
  expect(await page.evaluate(() => document.documentElement.classList.contains('dark'))).toBe(!before)
})

test('mobile layout: sidebar opens via menu button', async ({ page }) => {
  const email = `e2e-m-${Date.now()}@example.com`
  await page.request.post('/api/v1/auth/register', { data: { email, password: PASSWORD, full_name: 'Mobile' } })
  verifyInDb(email)
  await page.setViewportSize({ width: 390, height: 800 })
  await page.goto('/login')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Welcome, Mobile' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Schema Explorer' })).not.toBeInViewport()
  await page.getByRole('button', { name: 'Open menu' }).click()
  await expect(page.getByRole('link', { name: 'Schema Explorer' })).toBeInViewport()
})
