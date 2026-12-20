import { expect, test } from '@playwright/test'

// Read-only checks of the deployed site. Nothing is created or changed.
const API = process.env.LIVE_API_URL
const EMAIL = process.env.LIVE_EMAIL
const PASSWORD = process.env.LIVE_PASSWORD

test.beforeAll(() => {
  const url = process.env.LIVE_URL ?? ''
  // https for real sites; http only for a local 'wrangler pages dev' rehearsal.
  if (!url.startsWith('https://') && !url.startsWith('http://localhost')) throw new Error('Set LIVE_URL to the https site address')
})

test('API answers through the site proxy', async ({ request }) => {
  const health = await request.get('/api/v1/health', { timeout: 150_000 })
  expect(health.status()).toBe(200)
})

test('web app is served with security headers', async ({ page }) => {
  const resp = await page.goto('/login')
  expect(resp?.status()).toBe(200)
  const headers = resp?.headers() ?? {}
  expect(headers['content-security-policy']).toContain("default-src 'self'")
  expect(headers['x-frame-options']).toBe('DENY')
  await expect(page.getByLabel('Work email')).toBeVisible()
  // Client-side routes load the app too.
  expect((await page.goto('/tickets'))?.status()).toBe(200)
})

test('API host refuses requests that do not come through the site', async ({ request }) => {
  test.skip(!API, 'LIVE_API_URL not set')
  expect((await request.get(`${API}/api/v1/health`, { timeout: 150_000 })).status()).toBe(200)
  const direct = await request.post(`${API}/api/v1/auth/login`, { data: { email: 'nobody@example.com', password: 'x' } })
  expect(direct.status()).toBe(403)
})

test('the configured account signs in and sees its portal', async ({ page }) => {
  test.skip(!EMAIL || !PASSWORD, 'LIVE_EMAIL / LIVE_PASSWORD not set')
  await page.goto('/login')
  await page.getByLabel('Work email').fill(EMAIL!)
  await page.getByLabel('Password').fill(PASSWORD!)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.waitForURL((u) => !u.pathname.startsWith('/login'))
  await expect(page.getByTestId('portal-name')).toBeVisible()
})
