// Browser checks for Day 4: knowledge base, AI Copilot, AI triage and solutions.
// Needs the API started with an AI provider. Without a real key use the test double:
//   python3 e2e/smoke/fake_llm.py 9900
//   FALLBACK_LLM_BASE_URL=http://127.0.0.1:9900 FALLBACK_LLM_MODEL=scripted-test-double make api
//   make worker   (or JOBS_EAGER=true for the API)
// With NO_AI=1 it checks the "not configured" states instead.
import { chromium } from 'playwright-core'
const SHOT_DIR = process.env.SHOT_DIR || '.'
if (!process.env.DEMO_PASSWORD) throw new Error('Set DEMO_PASSWORD to the SEED_DEMO_PASSWORD used for make seed.')
const BASE = process.env.BASE_URL || 'http://localhost:5173'
const NO_AI = process.env.NO_AI === '1'
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome', args: ['--no-sandbox'] })
const errors = []
let failed = 0
const step = async (name, fn) => {
  try { await fn(); console.log('OK  ', name) } catch (e) { failed++; console.log('FAIL', name, e.message.split('\n')[0]) }
}
async function signIn(email) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await ctx.newPage()
  page.on('console', (m) => { if (m.type() === 'error' && !/503|Service Unavailable/.test(m.text())) errors.push(`${email}: ${m.text()}`) })
  page.on('pageerror', (e) => errors.push(`${email}: pageerror ${e.message}`))
  await page.goto(`${BASE}/login`)
  await page.getByLabel('Work email').fill(email)
  await page.getByLabel('Password').fill(process.env.DEMO_PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.waitForURL((u) => !u.pathname.startsWith('/login'))
  return page
}
const stamp = Date.now().toString().slice(-6)

const emp = await signIn('karthik.subramanian@demo.example.com')
await step('employee: knowledge base list hides IT-only articles', async () => {
  await emp.getByRole('link', { name: 'Knowledge base' }).click()
  await emp.getByText('Reset your password with self-service').waitFor()
  if (await emp.getByText('Internal websites do not open (DNS problems)').count()) throw new Error('IT-only article visible')
  if (await emp.getByRole('button', { name: 'Upload document' }).count()) throw new Error('upload offered to employee')
})
await emp.screenshot({ path: `${SHOT_DIR}/kb.png` })
await step('employee: search and open an article, rate it', async () => {
  await emp.getByLabel('Search the knowledge base').fill('outlook not syncing')
  await emp.getByRole('button', { name: 'Search', exact: true }).click()
  await emp.getByText(/Keyword search|Hybrid search/).waitFor()
  await emp.getByRole('link', { name: 'Outlook does not sync or shows disconnected' }).first().click()
  await emp.getByRole('heading', { name: 'Outlook does not sync or shows disconnected' }).waitFor()
  await emp.getByRole('button', { name: 'Rate 5 of 5' }).click()
  await emp.getByText('You rated it 5.').waitFor()
})
await emp.screenshot({ path: `${SHOT_DIR}/kb-article.png`, fullPage: true })

if (NO_AI) {
  await step('copilot shows not configured with KB fallback', async () => {
    await emp.getByRole('link', { name: 'AI Copilot' }).click()
    await emp.getByText('The Copilot needs an AI provider.').waitFor()
    await emp.getByLabel('Search the knowledge base').fill('vpn')
    await emp.keyboard.press('Enter')
    await emp.waitForURL('**/kb?q=vpn')
  })
  await emp.goto(`${BASE}/copilot`)
  await emp.getByText('The Copilot needs an AI provider.').waitFor()
  await emp.screenshot({ path: `${SHOT_DIR}/copilot-not-configured.png` })
} else {
  await step('employee: copilot streams a cited answer', async () => {
    await emp.getByRole('link', { name: 'AI Copilot' }).click()
    await emp.getByLabel('Your question').fill('My VPN keeps disconnecting every few minutes when I work from home')
    await emp.getByRole('button', { name: /Ask/ }).click()
    await emp.getByText('Cites sources').waitFor({ timeout: 15000 })
    await emp.getByRole('link', { name: /^\[1\] VPN does not connect/ }).waitFor()
  })
  await step('employee: feedback on the answer', async () => {
    await emp.getByRole('button', { name: 'Helpful', exact: true }).click()
    await emp.waitForFunction(() => document.querySelector('[aria-label="Helpful"]')?.getAttribute('aria-pressed') === 'true')
  })
  await emp.screenshot({ path: `${SHOT_DIR}/copilot.png` })
  await step('employee: escalate the conversation to a ticket', async () => {
    await emp.getByRole('button', { name: /Create a ticket/ }).click()
    await emp.waitForURL(/\/tickets\/[0-9a-f-]{36}$/)
    await emp.getByRole('heading', { name: 'VPN disconnects every few minutes' }).waitFor()
    await emp.getByText('copilot', { exact: true }).waitFor()
  })
}

let ticketUrl = ''
await step('employee: new ticket with live AI preview', async () => {
  await emp.goto(`${BASE}/tickets/new`)
  await emp.getByLabel('Title').fill(`VPN drops at home ${stamp}`)
  await emp.getByLabel('Description').fill('Since Monday my VPN disconnects every few minutes and I lose my Teams calls.')
  if (!NO_AI) {
    await emp.getByRole('button', { name: 'Use these values' }).waitFor({ timeout: 15000 })
    await emp.screenshot({ path: `${SHOT_DIR}/new-ticket-ai.png` })
    await emp.getByRole('button', { name: 'Use these values' }).click()
    if ((await emp.getByLabel('Priority').inputValue()) !== 'P2') throw new Error('priority not copied')
  } else if (await emp.getByText('AI suggestion').count()) throw new Error('preview shown without AI')
  await emp.getByRole('button', { name: 'Create ticket' }).click()
  await emp.waitForURL(/\/tickets\/[0-9a-f-]{36}$/)
  ticketUrl = emp.url()
})

const eng = await signIn('arjun.mehta@demo.example.com')
if (!NO_AI) {
  await step('engineer: triage suggestion is pending, not applied', async () => {
    await eng.goto(ticketUrl)
    await eng.getByText('AI assistance').waitFor()
    await eng.getByRole('button', { name: 'Accept' }).waitFor({ timeout: 15000 })
  })
  await step('engineer: edit & apply an override', async () => {
    await eng.getByRole('button', { name: 'Edit & apply' }).click()
    const d = eng.getByRole('dialog')
    await d.getByLabel('Priority').selectOption('P3')
    await d.getByLabel('Why was the AI wrong? (optional)').fill('Workaround exists: mobile hotspot.')
    await d.getByRole('button', { name: 'Apply my values' }).click()
    await eng.getByText('overridden').waitFor()
    await eng.getByText('P3', { exact: false }).first().waitFor()
  })
  await step('engineer: suggested solution cites sources', async () => {
    await eng.getByRole('button', { name: 'Suggest steps' }).click()
    await eng.getByRole('button', { name: 'Useful', exact: true }).waitFor({ timeout: 15000 })
    await eng.getByRole('link', { name: /Article: VPN does not connect/ }).first().waitFor()
  })
  await eng.screenshot({ path: `${SHOT_DIR}/ticket-ai.png`, fullPage: true })
} else {
  await step('engineer: AI panel says no LLM (classifier-only triage if a model is trained)', async () => {
    await eng.goto(ticketUrl)
    await eng.getByText(/AI triage and solutions need an AI provider|No LLM is configured: triage comes from the trained text classifier only/).waitFor()
    if (await eng.getByRole('button', { name: 'Suggest steps' }).count()) throw new Error('generate offered')
  })
}
await step('engineer: upload a document and wait for indexing', async () => {
  await eng.goto(`${BASE}/kb`)
  await eng.getByRole('button', { name: 'Upload document' }).click()
  const d = eng.getByRole('dialog')
  await d.getByLabel('File').setInputFiles({ name: `badge-reader-${stamp}.md`, mimeType: 'text/markdown', buffer: Buffer.from('# Badge reader\nHold the badge flat on the reader for two seconds. If the light stays red, ask reception.\n') })
  await d.getByRole('button', { name: 'Upload and index' }).click()
  await d.getByText('Indexed', { exact: true }).waitFor({ timeout: 20000 })
  await d.getByRole('button', { name: 'Open article' }).click()
  await eng.getByText(/passages indexed/).waitFor()
})
await step('engineer: write and archive an article', async () => {
  await eng.goto(`${BASE}/kb/new`)
  await eng.getByLabel('Title').fill(`Kiosk restart ${stamp}`)
  await eng.getByLabel('Body').fill('# Steps\n1. Hold the power button for ten seconds.\n2. Wait for the login screen.')
  await eng.getByRole('button', { name: 'Save' }).click()
  await eng.getByRole('heading', { name: `Kiosk restart ${stamp}` }).waitFor()
  await eng.getByRole('button', { name: 'Archive' }).click()
  await eng.getByRole('dialog').getByRole('button', { name: 'Archive' }).click()
  await eng.waitForURL('**/kb')
})

console.log(errors.length ? `Console errors:\n${errors.join('\n')}` : 'No console errors')
await browser.close()
process.exit(failed ? 1 : 0)
