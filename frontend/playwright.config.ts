import { defineConfig } from '@playwright/test'

// Serves the built app, so that it can run next to a dev server.
// Runs against the real API, graph and MongoDB with a scripted model and cut filings. See backend/tests/scripted_server.py.
export default defineConfig({
  testDir: 'e2e',
  outputDir: 'node_modules/.tmp/playwright',
  timeout: 40_000,
  workers: 1,
  use: { baseURL: 'http://127.0.0.1:5199', channel: process.env.CI ? undefined : 'chrome' },
  webServer: [
    { command: 'uv run python -m tests.scripted_server 8099', cwd: '../backend', url: 'http://127.0.0.1:8099/api/health', env: { SCRIPTED_DB: 'finsight_e2e', SCRIPTED_DELAY: '0.6' }, timeout: 60_000 },
    { command: 'npm run build && npx vite preview --port 5199 --strictPort --host 127.0.0.1', url: 'http://127.0.0.1:5199', env: { API_URL: 'http://127.0.0.1:8099' } },
  ],
})
