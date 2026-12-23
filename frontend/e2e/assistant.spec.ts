import { execFileSync } from 'node:child_process'
import { expect, test } from '@playwright/test'

const PASSWORD = 'Str0ngPassw0rd!'
const HAS_KEY = !!process.env.ANTHROPIC_API_KEY
const psql = (sql: string, db = 'sqlassist') =>
  execFileSync('docker', ['exec', 'infra-postgres-1', 'psql', '-U', 'sqlassist', '-d', db, '-tA', '-c', sql]).toString().trim()

test.beforeAll(() => {
  psql('drop schema if exists e2e_ai cascade', 'sqlassist_test')
  psql('create schema e2e_ai', 'sqlassist_test')
  psql('create table e2e_ai.e2e_widgets (id serial primary key, colour text not null)', 'sqlassist_test')
})
test.afterAll(() => {
  psql('drop schema if exists e2e_ai cascade', 'sqlassist_test')
  psql("delete from organizations where owner_id in (select id from users where email like 'e2e-ai-%')")
  psql("delete from users where email like 'e2e-ai-%'")
})

// Without ANTHROPIC_API_KEY this proves the real stack degrades honestly (503 -> clear message, no crash, no leak).
// With a key it exercises the real Claude API end to end.
test(HAS_KEY ? 'ask a question and get SQL from the real Claude API' : 'assistant reports clearly that the AI is not configured', async ({ page }) => {
  const email = `e2e-ai-${Date.now()}@example.com`
  expect((await page.request.post('/api/v1/auth/register', { data: { email, password: PASSWORD, full_name: 'AI User', organization_name: 'AI Org' } })).status()).toBe(201)
  psql(`update users set email_verified_at = now() where email = '${email}'`)
  const token = (await (await page.request.post('/api/v1/auth/login', { data: { email, password: PASSWORD } })).json()).access_token
  const created = await page.request.post('/api/v1/connections', {
    headers: { Authorization: `Bearer ${token}` },
    data: { name: 'Widgets DB', engine: 'postgresql', host: '127.0.0.1', port: 55432, database_name: 'sqlassist_test', username: 'sqlassist', password: 'devpassword', ssl_mode: 'disable' },
  })
  expect(created.status()).toBe(201)

  await page.goto('/')
  await page.getByRole('link', { name: 'AI SQL Assistant' }).click()
  await expect(page.getByRole('heading', { name: 'AI SQL Assistant' })).toBeVisible()
  await expect(page.getByText('Ask your first question')).toBeVisible()

  await page.getByLabel('Your question').fill('How many widgets are there for each colour?')
  await page.getByRole('button', { name: /Ask/ }).click()

  if (HAS_KEY) {
    const answer = page.getByRole('article', { name: 'Generated query' })
    await expect(answer).toBeVisible({ timeout: 60_000 })
    await expect(answer.getByLabel('Generated SQL')).toContainText(/e2e_widgets/i)
    await expect(answer.getByText('Read-only')).toBeVisible()
  } else {
    await expect(page.getByRole('alert')).toContainText(/not configured/i)
    await expect(page.getByLabel('Your question')).toBeEnabled()
  }
})
