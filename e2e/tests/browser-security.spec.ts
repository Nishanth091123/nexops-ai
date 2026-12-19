import { EMPLOYEE, ENGINEER, expect, test } from '../support/fixtures'

const XSS = `<img src=x onerror="window.__pwned=1"><script>window.__pwned=1</script>`

test('script in ticket text and comments renders as plain text', async ({ signIn }) => {
  const emp = await signIn(EMPLOYEE)
  await emp.goto('/tickets/new')
  await emp.getByLabel('Title').fill(`XSS probe ${XSS}`.slice(0, 190))
  await emp.getByLabel('Description').fill(`Description with ${XSS} inside.`)
  await emp.getByRole('button', { name: 'Create ticket' }).click()
  await emp.waitForURL(/\/tickets\/[0-9a-f-]{36}$/)
  const url = new URL(emp.url()).pathname

  const eng = await signIn(ENGINEER)
  await eng.goto(url)
  await eng.getByLabel('Write a reply').fill(`Reply ${XSS}`)
  await eng.getByRole('button', { name: 'Send' }).click()
  await expect(eng.getByText(`Reply ${XSS}`)).toBeVisible()  // shown literally
  await eng.goto('/tickets?q=XSS%20probe')
  await expect(eng.locator('tbody tr').first()).toBeVisible()
  for (const page of [emp, eng]) {
    await page.goto(url)
    await expect(page.getByText(`Description with ${XSS} inside.`)).toBeVisible()
    expect(await page.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined()
    expect(await page.locator('img[src="x"]').count()).toBe(0)
  }
})

test('markdown in a knowledge article cannot inject HTML', async ({ signIn }) => {
  const eng = await signIn(ENGINEER)
  await eng.goto('/kb/new')
  await eng.getByLabel('Title').fill('Markdown safety probe')
  await eng.getByLabel('Body').fill(`# Heading\n**bold** <script>window.__pwned=1</script>\n[click](javascript:window.__pwned=1)\n${XSS}`)
  await eng.getByRole('button', { name: 'Save' }).click()
  await expect(eng.getByRole('heading', { name: 'Markdown safety probe' })).toBeVisible()
  await expect(eng.getByText('bold', { exact: true })).toBeVisible()
  expect(await eng.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined()
  expect(await eng.locator('a[href^="javascript:"]').count()).toBe(0)
  expect(await eng.locator('main script').count()).toBe(0)
  await eng.getByRole('button', { name: 'Archive' }).click()
  await eng.getByRole('dialog').getByRole('button', { name: 'Archive' }).click()
})
