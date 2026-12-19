import { defineConfig, devices } from '@playwright/test'

// One command runs everything: a scripted test-double LLM, the API on a freshly seeded e2e
// database (support/stack.sh) and the web app, then the browser tests.
//   DEMO_PASSWORD=... npx playwright test
// Set CHROME_PATH to use an installed Chrome instead of Playwright's bundled Chromium.
const API_PORT = process.env.API_PORT ?? '8100'
const WEB_PORT = process.env.WEB_PORT ?? '5180'
const BASE_URL = process.env.BASE_URL ?? `http://localhost:${WEB_PORT}`
process.env.BASE_URL = BASE_URL

export default defineConfig({
  testDir: './tests',
  // The tests share one seeded database and a simulated IT environment, so they run in order.
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  forbidOnly: !!process.env.CI,
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'playwright-report' }]],
  use: {
    baseURL: BASE_URL,
    viewport: { width: 1440, height: 900 },
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
        viewport: { width: 1440, height: 900 },
        launchOptions: process.env.CHROME_PATH
          ? { executablePath: process.env.CHROME_PATH, args: ['--no-sandbox'] }
          : {},
      },
    },
  ],
  webServer: process.env.E2E_NO_SERVER
    ? undefined
    : [
        {
          command: `python3 support/fake_llm.py ${process.env.FAKE_LLM_PORT ?? '9900'}`,
          url: `http://127.0.0.1:${process.env.FAKE_LLM_PORT ?? '9900'}/v1/models`,
          reuseExistingServer: !process.env.CI,
        },
        {
          command: 'bash support/stack.sh',
          url: `http://127.0.0.1:${API_PORT}/api/v1/health/ready`,
          timeout: 240_000,
          reuseExistingServer: false,
          env: { API_PORT, BASE_URL },
          stdout: 'ignore',
          stderr: 'pipe',
        },
        {
          command: `npm --prefix ../frontend run dev -- --port ${WEB_PORT} --strictPort`,
          url: BASE_URL,
          timeout: 120_000,
          reuseExistingServer: !process.env.CI,
          env: { API_PROXY_TARGET: `http://127.0.0.1:${API_PORT}` },
        },
      ],
})
