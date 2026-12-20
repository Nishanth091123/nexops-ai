import { ADMIN, expect, test } from '../support/fixtures'

// Regression: each tab used to keep its own live-update stream open. Browsers allow 6 HTTP/1.1
// connections per site, so with 6 tabs open every further request waited forever.
test('ten open tabs all load; one shared live-update stream', async ({ signIn }) => {
  const first = await signIn(ADMIN)
  const ctx = first.context()
  const streams: string[] = []
  ctx.on('request', (r) => {
    if (r.url().includes('/notifications/stream')) streams.push(r.url())
  })
  for (let n = 2; n <= 10; n++) {
    const tab = await ctx.newPage()
    await tab.goto('/tickets')
    await expect(tab.getByText(/NX-\d+/).first()).toBeVisible({ timeout: 10_000 })
  }
  expect(streams.length).toBeLessThanOrEqual(1)
})
