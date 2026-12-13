// Browser checks for Day 5: approval-gated automation, Copilot action proposals, ML risk scores.
// Needs the API with a trained model (make train) and an AI provider for the Copilot step. Without
// a real key use the test double (see ai.mjs), and run the worker or JOBS_EAGER=true.
import { chromium } from 'playwright-core'
const SHOT_DIR = process.env.SHOT_DIR || '.'
if (!process.env.DEMO_PASSWORD) throw new Error('Set DEMO_PASSWORD to the SEED_DEMO_PASSWORD used for make seed.')
const BASE = process.env.BASE_URL || 'http://localhost:5173'
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome', args: ['--no-sandbox'] })
const errors = []
let failed = 0
let passed = 0
const step = async (name, fn) => {
  try { await fn(); passed++; console.log('OK  ', name) } catch (e) { failed++; console.log('FAIL', name, e.message.split('\n')[0]) }
}
async function signIn(email) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await ctx.newPage()
  page.on('console', (m) => { if (m.type() === 'error' && !/403|409|Forbidden|Conflict/.test(m.text())) errors.push(`${email}: ${m.text()}`) })
  page.on('pageerror', (e) => errors.push(`${email}: pageerror ${e.message}`))
  await page.goto(`${BASE}/login`)
  await page.getByLabel('Work email').fill(email)
  await page.getByLabel('Password').fill(process.env.DEMO_PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.waitForURL((u) => !u.pathname.startsWith('/login'))
  return page
}

const admin = await signIn('priya.raman@demo.example.com')
await step('admin: reset the simulated environment', async () => {
  await admin.goto(`${BASE}/automation/environment`)
  await admin.getByRole('button', { name: 'Reset to starting state' }).click()
  await admin.getByRole('button', { name: 'Reset', exact: true }).click()
  await admin.getByText(/Simulated environment reset/).waitFor()
})

const eng = await signIn('arjun.mehta@demo.example.com')
await step('engineer: Copilot proposes an unlock, nothing runs until submitted', async () => {
  await eng.getByRole('link', { name: 'AI Copilot' }).click()
  await eng.getByLabel('Your question').fill('Karthik Subramanian is locked out of his account, please unlock it')
  await eng.getByRole('button', { name: /Ask/ }).click()
  await eng.getByText('Suggested action: Unlock account').waitFor({ timeout: 20000 })
  await eng.getByText('Nothing runs until you submit this and another person approves it.').waitFor()
})
await eng.screenshot({ path: `${SHOT_DIR}/copilot-action-proposal.png`, fullPage: true })
await step('engineer: submit the proposal for approval', async () => {
  await eng.getByRole('button', { name: 'Submit for approval' }).click()
  await eng.getByRole('link', { name: 'Open request' }).click()
  await eng.getByText('Waiting for approval', { exact: true }).first().waitFor()
  await eng.getByText('Suggested by Copilot').waitFor()
  await eng.getByText('Waiting for another person to approve. You cannot approve your own request.').waitFor()
  if (await eng.getByRole('button', { name: 'Approve and run' }).count()) throw new Error('requester offered approve')
})
await step('engineer: read-only check runs without approval', async () => {
  await eng.goto(`${BASE}/automation/new`)
  await eng.getByRole('heading', { name: 'Check account status' }).waitFor()
  await eng.locator('div').filter({ has: eng.getByRole('heading', { name: 'Check account status' }) }).getByRole('button', { name: 'Choose' }).first().click()
  await eng.getByLabel('Account').selectOption('karthik.subramanian@demo.example.com')
  await eng.getByLabel('Why is this needed?').fill('User says he cannot sign in')
  await eng.getByRole('button', { name: 'Run check' }).click()
  await eng.getByText('Auto-approved (read-only)').waitFor()
  await eng.getByText('Succeeded', { exact: true }).waitFor({ timeout: 15000 })
  await eng.getByText(/Account is locked; 5 failed sign-ins/).waitFor()
})
await step('engineer: request a restart on an offline host', async () => {
  await eng.goto(`${BASE}/automation/new?workflow=restart_service`)
  await eng.getByLabel('Host').selectOption('legacy-app-02')
  await eng.getByLabel('Service').selectOption('legacy-erp')
  await eng.getByLabel('Why is this needed?').fill('ERP is down for the finance team')
  await eng.getByRole('button', { name: 'Submit for approval' }).click()
  await eng.getByText('Nothing has run. The workflow starts only after another person approves it.').waitFor()
})
await step('engineer: a ticket shows its breach-risk score and an Automate button', async () => {
  await eng.goto(`${BASE}/tickets`)
  await eng.getByRole('columnheader', { name: 'Breach risk' }).waitFor()
  await eng.locator('tbody tr').filter({ hasText: '% risk' }).first().click()
  await eng.getByTestId('sla-risk').waitFor()
  await eng.getByRole('button', { name: 'Automate' }).waitFor()
})
await eng.screenshot({ path: `${SHOT_DIR}/ticket-sla-risk.png` })

await step('admin: dashboard shows predicted breaches and pending approvals', async () => {
  await admin.goto(`${BASE}/dashboard`)
  await admin.getByRole('heading', { name: 'Predicted SLA breaches' }).waitFor()
  await admin.getByRole('heading', { name: 'Waiting for approval' }).waitFor()
  await admin.getByRole('link', { name: 'Unlock account' }).first().waitFor()
})
await admin.screenshot({ path: `${SHOT_DIR}/dashboard-day5.png`, fullPage: true })
await step('admin: approve the unlock; the simulated run succeeds', async () => {
  await admin.goto(`${BASE}/automation`)
  await admin.locator('tbody tr').filter({ hasText: 'Unlock account' }).first().click()
  await admin.getByRole('button', { name: 'Approve and run' }).click()
  await admin.getByTestId('execution').getByText('Succeeded', { exact: true }).waitFor({ timeout: 15000 })
  await admin.getByText('Verified: account is unlocked.').waitFor()
})
await admin.screenshot({ path: `${SHOT_DIR}/automation-request-approved.png`, fullPage: true })
await step('admin: the simulated directory shows Karthik unlocked', async () => {
  await admin.goto(`${BASE}/automation/environment`)
  const row = admin.locator('tr').filter({ hasText: 'karthik.subramanian@demo.example.com' })
  await row.getByText('Active').waitFor()
})
await admin.screenshot({ path: `${SHOT_DIR}/automation-environment.png`, fullPage: true })
await step('admin: failed run on the offline host can be retried', async () => {
  await admin.goto(`${BASE}/automation`)
  await admin.locator('tbody tr').filter({ hasText: 'Restart service' }).first().click()
  await admin.getByRole('button', { name: 'Approve and run' }).click()
  await admin.getByTestId('execution').getByText('Failed', { exact: true }).waitFor({ timeout: 15000 })
  await admin.getByText(/legacy-app-02 is not reachable/).first().waitFor()
  await admin.getByRole('button', { name: 'Retry' }).click()
  await admin.getByText('attempt 2').waitFor({ timeout: 15000 })
})
await admin.screenshot({ path: `${SHOT_DIR}/automation-failed-retry.png`, fullPage: true })
await step('admin: own request cannot be self-approved', async () => {
  await admin.goto(`${BASE}/automation/new?workflow=clear_print_queue`)
  await admin.getByLabel('Printer').selectOption('PRN-HQ-2F-01')
  await admin.getByLabel('Why is this needed?').fill('Floor 2 printer queue is stuck')
  await admin.getByRole('button', { name: 'Submit for approval' }).click()
  await admin.getByText('Waiting for another person to approve. You cannot approve your own request.').waitFor()
  await admin.getByRole('button', { name: 'Cancel request' }).click()
  await admin.getByText('Cancelled', { exact: true }).first().waitFor()
})
await step('admin: workflow catalogue', async () => {
  await admin.goto(`${BASE}/automation/new`)
  await admin.getByRole('heading', { name: 'Disable account' }).waitFor()
  await admin.getByText('High risk').first().waitFor()
})
await admin.screenshot({ path: `${SHOT_DIR}/automation-catalogue.png`, fullPage: true })
await step('admin: ML models page shows metrics against the baseline', async () => {
  await admin.goto(`${BASE}/admin/models`)
  await admin.getByText('SLA-breach risk (XGBoost)').waitFor()
  await admin.getByText('Ticket classifier (TF-IDF + logistic regression)').waitFor()
  if ((await admin.getByLabel('Better than baseline').count()) < 4) throw new Error('baseline comparison missing')
  await admin.getByRole('button', { name: 'Re-score open tickets now' }).click()
  await admin.getByText(/Scored \d+ open tickets/).waitFor()
})
await admin.screenshot({ path: `${SHOT_DIR}/admin-ml-models.png`, fullPage: true })

const emp = await signIn('karthik.subramanian@demo.example.com')
await step('employee: no automation menu, page redirects', async () => {
  if (await emp.getByRole('link', { name: 'Automation' }).count()) throw new Error('automation nav shown to employee')
  await emp.goto(`${BASE}/automation`)
  await emp.waitForURL((u) => !u.pathname.startsWith('/automation'))
})

await browser.close()
console.log(errors.length ? `console errors:\n${errors.join('\n')}` : 'No console errors')
console.log(`${passed} passed, ${failed} failed`)
process.exit(failed || errors.length ? 1 : 0)
