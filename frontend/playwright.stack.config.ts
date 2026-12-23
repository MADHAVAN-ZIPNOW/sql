import { defineConfig } from '@playwright/test'

// Browser smoke test against the PRODUCTION images (nginx + CSP + non-dev backend). Start the stack first:
//   docker compose -p sqlstack --env-file <env> -f infra/docker-compose.yml up -d --build
export default defineConfig({
  testDir: './e2e-stack',
  workers: 1,
  use: { baseURL: process.env.STACK_URL ?? 'http://127.0.0.1:8081', trace: 'retain-on-failure' },
  projects: [{ name: 'stack', use: { browserName: 'chromium', viewport: { width: 1280, height: 800 } } }],
})
