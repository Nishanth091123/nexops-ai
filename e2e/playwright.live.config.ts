import { defineConfig, devices } from '@playwright/test'

// Read-only smoke test of a deployed site (docs/deploy.md, step 4). Starts no local servers.
//   LIVE_URL=https://<pages-address> LIVE_API_URL=https://<api>.onrender.com \
//   [LIVE_EMAIL=... LIVE_PASSWORD=...] npx playwright test -c playwright.live.config.ts
export default defineConfig({
  testDir: './live',
  workers: 1,
  retries: 1,
  // The free API sleeps when idle; the first request can take about a minute.
  timeout: 180_000,
  expect: { timeout: 90_000 },
  reporter: [['list']],
  use: {
    baseURL: process.env.LIVE_URL,
    trace: 'retain-on-failure',
    // Behind a corporate/agent proxy, send browser and API checks through it.
    proxy: process.env.HTTPS_PROXY ? { server: process.env.HTTPS_PROXY } : undefined,
  },
  projects: [
    {
      name: 'chromium',
      use: {
        ...devices['Desktop Chrome'],
        launchOptions: process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH, args: ['--no-sandbox'] } : {},
      },
    },
  ],
})
