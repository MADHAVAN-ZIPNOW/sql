import { defineConfig } from '@playwright/test'

// Real end-to-end: browser -> Vite (proxy) -> FastAPI -> PostgreSQL. Requires the dev Postgres container to be up.
const python = process.platform === 'win32' ? '..\\backend\\.venv\\Scripts\\python' : '../backend/.venv/bin/python'

export default defineConfig({
  testDir: './e2e',
  workers: 1,
  use: { baseURL: 'http://127.0.0.1:5199', trace: 'retain-on-failure' },
  projects: [{ name: 'desktop', use: { browserName: 'chromium', viewport: { width: 1280, height: 800 } } }],
  webServer: [
    {
      command: `${python} -m uvicorn app.main:app --port 8765`,
      cwd: '../backend', url: 'http://127.0.0.1:8765/api/v1/health/live', reuseExistingServer: false,
      env: { COOKIE_SECURE: 'false', RATE_LIMIT_ENABLED: 'false' }, // 12+ sign-ups from one IP exceed the real register limit
    },
    { command: 'npm run dev -- --host 127.0.0.1', url: 'http://127.0.0.1:5199', reuseExistingServer: false,
      env: { VITE_PORT: '5199' } },
  ],
})
