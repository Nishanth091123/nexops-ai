import { EMPLOYEE, ENGINEER, NETWORK_ENGINEER, expect, stamp, test } from '../support/fixtures'

// AI replies come from the scripted test-double model (support/fake_llm.py): these tests check
// the product's plumbing (streaming, citations, feedback, human decisions), not model quality.

test('employee: knowledge base respects visibility; search, read and rate', async ({ signIn }) => {
  const emp = await signIn(EMPLOYEE)
  await emp.getByRole('link', { name: 'Help center' }).click()
  await expect(emp.getByText('Reset your password with self-service')).toBeVisible()
  await expect(emp.getByText('Internal websites do not open (DNS problems)')).toHaveCount(0)
  await expect(emp.getByRole('button', { name: 'Upload document' })).toHaveCount(0)
  await emp.getByLabel('Search the knowledge base').fill('outlook not syncing')
  await emp.getByRole('button', { name: 'Search', exact: true }).click()
  await expect(emp.getByText(/Keyword search|Hybrid search/)).toBeVisible()
  await emp.getByRole('link', { name: 'Outlook does not sync or shows disconnected' }).first().click()
  await expect(emp.getByRole('heading', { name: 'Outlook does not sync or shows disconnected' })).toBeVisible()
  await emp.getByRole('button', { name: 'Rate 5 of 5' }).click()
  await expect(emp.getByText('You rated it 5.')).toBeVisible()
})

test('employee: Copilot streams a cited answer, takes feedback and opens a ticket', async ({ signIn }) => {
  const emp = await signIn(EMPLOYEE)
  await emp.getByRole('link', { name: 'AI Copilot' }).click()
  await emp.getByLabel('Your question').fill('My VPN keeps disconnecting every few minutes when I work from home')
  await emp.getByRole('button', { name: /Ask/ }).click()
  await expect(emp.getByText('Cites sources')).toBeVisible()
  await expect(emp.getByRole('link', { name: /^\[1\] VPN does not connect/ })).toBeVisible()
  await emp.getByRole('button', { name: 'Helpful', exact: true }).click()
  await expect(emp.getByRole('button', { name: 'Helpful', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await emp.getByRole('button', { name: /Create a ticket/ }).click()
  await emp.waitForURL(/\/tickets\/[0-9a-f-]{36}$/)
  await expect(emp.getByRole('heading', { name: 'VPN disconnects every few minutes' })).toBeVisible()
  await expect(emp.getByText('copilot', { exact: true })).toBeVisible()
})

test('engineer: override AI triage, get cited solution steps', async ({ signIn }) => {
  const emp = await signIn(EMPLOYEE)
  await emp.goto('/tickets/new')
  await emp.getByLabel('Title').fill(`VPN drops at home ${stamp()}`)
  await emp.getByLabel('Description').fill('Since Monday my VPN disconnects every few minutes and I lose my Teams calls.')
  await emp.getByRole('button', { name: 'Create ticket' }).click()
  await emp.waitForURL(/\/tickets\/[0-9a-f-]{36}$/)
  const url = new URL(emp.url()).pathname

  // The VPN ticket was auto-routed to Network Operations, so their engineer triages it.
  const eng = await signIn(NETWORK_ENGINEER)
  await eng.goto(url)
  await expect(eng.getByTestId('auto-routed')).toBeVisible()
  await expect(eng.getByRole('button', { name: 'Accept' })).toBeVisible()
  await eng.getByRole('button', { name: 'Edit & apply' }).click()
  const d = eng.getByRole('dialog')
  await d.getByLabel('Priority').selectOption('P3')
  await d.getByLabel('Why was the AI wrong? (optional)').fill('Workaround exists: mobile hotspot.')
  await d.getByRole('button', { name: 'Apply my values' }).click()
  await expect(eng.getByText('overridden')).toBeVisible()
  await eng.getByRole('button', { name: 'Suggest steps' }).click()
  await expect(eng.getByRole('button', { name: 'Useful', exact: true })).toBeVisible()
  await expect(eng.getByRole('link', { name: /Article: VPN does not connect/ }).first()).toBeVisible()
})

test('engineer: upload and index a document, write and archive an article', async ({ signIn }) => {
  const s = stamp()
  const eng = await signIn(ENGINEER)
  await eng.goto('/kb')
  await eng.getByRole('button', { name: 'Upload document' }).click()
  const d = eng.getByRole('dialog')
  await d.getByLabel('File').setInputFiles({
    name: `badge-reader-${s}.md`,
    mimeType: 'text/markdown',
    buffer: Buffer.from('# Badge reader\nHold the badge flat on the reader for two seconds. If the light stays red, ask reception.\n'),
  })
  await d.getByRole('button', { name: 'Upload and index' }).click()
  await expect(d.getByText('Indexed', { exact: true })).toBeVisible({ timeout: 30_000 })
  await d.getByRole('button', { name: 'Open article' }).click()
  await expect(eng.getByText(/passages indexed/)).toBeVisible()

  await eng.goto('/kb/new')
  await eng.getByLabel('Title').fill(`Kiosk restart ${s}`)
  await eng.getByLabel('Body').fill('# Steps\n1. Hold the power button for ten seconds.\n2. Wait for the login screen.')
  await eng.getByRole('button', { name: 'Save' }).click()
  await expect(eng.getByRole('heading', { name: `Kiosk restart ${s}` })).toBeVisible()
  await eng.getByRole('button', { name: 'Archive' }).click()
  await eng.getByRole('dialog').getByRole('button', { name: 'Archive' }).click()
  await eng.waitForURL('**/kb')
})

test('an executable disguised as a document is refused in the browser', async ({ signIn }) => {
  const eng = await signIn(ENGINEER)
  await eng.goto('/kb')
  await eng.getByRole('button', { name: 'Upload document' }).click()
  const d = eng.getByRole('dialog')
  await d.getByLabel('File').setInputFiles({
    name: 'guide.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.concat([Buffer.from('MZ'), Buffer.alloc(64)]),
  })
  await d.getByRole('button', { name: 'Upload and index' }).click()
  await expect(eng.getByRole('alert').filter({ hasText: /type|not supported|not allowed/i })).toBeVisible()
  await expect(eng.getByRole('link', { name: /^guide/ })).toHaveCount(0)
})
