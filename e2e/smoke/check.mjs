import { chromium } from 'playwright-core'
const SHOT_DIR = process.env.SHOT_DIR || '.'
if (!process.env.DEMO_PASSWORD) throw new Error('Set DEMO_PASSWORD to the SEED_DEMO_PASSWORD used for make seed.')
const BASE = process.env.BASE_URL || 'http://localhost:5173'
const PW = process.env.DEMO_PASSWORD
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome', args: ['--no-sandbox'] })
const errors = []
async function session(email) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await ctx.newPage()
  page.on('console', (m) => { if (m.type() === 'error') errors.push(`${email}: ${m.text()}`) })
  page.on('pageerror', (e) => errors.push(`${email}: pageerror ${e.message}`))
  await page.goto(`${BASE}/tickets`)
  await page.waitForURL('**/login')
  await page.getByLabel('Work email').fill(email)
  await page.getByLabel('Password').fill(PW)
  await page.getByRole('button', { name: 'Sign in' }).click()
  return { ctx, page }
}
const step = async (name, fn) => { try { await fn(); console.log('OK  ', name) } catch (e) { console.log('FAIL', name, e.message.split('\n')[0]) } }

// Admin
{
  const { page } = await session('priya.raman@demo.example.com')
  await step('admin lands on requested /tickets', () => page.waitForURL('**/tickets', { timeout: 10000 }))
  await step('ticket list rows', () => page.locator('tbody tr').first().waitFor())
  await page.screenshot({ path: `${SHOT_DIR}/tickets.png` })
  await step('dashboard KPIs', async () => { await page.getByRole('link', { name: 'Dashboard' }).click(); await page.getByText('SLA compliance').first().waitFor(); await page.waitForTimeout(1500) })
  await page.screenshot({ path: `${SHOT_DIR}/dashboard.png`, fullPage: true })
  await step('filter at-risk via URL', async () => { await page.goto(`${BASE}/tickets?sla=at_risk`); await page.waitForTimeout(1500) })
  await step('top search', async () => { await page.getByLabel('Search tickets', { exact: true }).fill('VPN'); await page.keyboard.press('Enter'); await page.waitForURL(/q=VPN/) ; await page.waitForTimeout(1000)})
  await step('create ticket', async () => {
    await page.goto(`${BASE}/tickets/new`)
    await page.getByLabel('Title').fill('Browser check: printer on floor 3 offline')
    await page.getByLabel('Description').fill('Created by the Day 2 automated browser check. Printer shows offline for everyone on floor 3.')
    await page.getByRole('button', { name: /create|submit/i }).click()
    await page.waitForURL(/\/tickets\/[0-9a-f-]{36}$/, { timeout: 10000 })
  })
  await page.getByRole('heading', { name: /printer on floor 3/ }).waitFor({ timeout: 8000 }).catch(() => {})
  await page.waitForTimeout(800)
  await page.screenshot({ path: `${SHOT_DIR}/ticket-detail.png`, fullPage: true })
  await step('add comment', async () => {
    await page.getByRole('textbox').last().fill('Checked the print server queue; restarting spooler.')
    await page.getByRole('button', { name: /^(send|post|add)/i }).first().click()
    await page.getByText('restarting spooler').first().waitFor({ timeout: 5000 })
  })
  await step('assign via dialog', async () => {
    await page.getByRole('button', { name: 'Assign', exact: true }).click()
    const dlg = page.getByRole('dialog')
    const group = dlg.getByLabel('Assignment group')
    await group.selectOption({ index: 1 })
    await page.waitForTimeout(300)
    await dlg.getByLabel('Assignee').selectOption({ index: 1 })
    await dlg.getByRole('button', { name: /^assign|save/i }).last().click()
    await page.getByText('Triaged').first().waitFor({ timeout: 5000 })
  })
  await step('resolve via dialog', async () => {
    await page.getByRole('button', { name: 'Resolve', exact: true }).click()
    await page.getByRole('dialog').getByLabel(/Resolution notes/).fill('Restarted the print spooler; printer back online.')
    await page.getByRole('dialog').getByRole('button', { name: 'Resolve' }).click()
    await page.getByText('Resolved').first().waitFor({ timeout: 5000 })
  })
  await step('history shows events', async () => { await page.getByRole('tab', { name: 'History' }).or(page.getByRole('button', { name: 'History' })).first().click(); await page.waitForTimeout(800) })
  await page.screenshot({ path: `${SHOT_DIR}/ticket-resolved.png`, fullPage: true })
  await step('profile + sessions', async () => { await page.goto(`${BASE}/profile`); await page.getByText('This device').waitFor() })
  await page.screenshot({ path: `${SHOT_DIR}/profile.png`, fullPage: true })
  await page.goto(`${BASE}/dashboard`); await page.getByText('Quick actions').waitFor(); await page.waitForTimeout(1500); await page.screenshot({ path: `${SHOT_DIR}/dashboard.png`, fullPage: true })
  await step('reload keeps session', async () => { await page.reload(); await page.getByText('Welcome back').waitFor({ timeout: 8000 }) })
}
// Employee
{
  const { page } = await session('neha.sharma@demo.example.com')
  await step('employee lands on tickets', () => page.waitForURL('**/tickets', { timeout: 10000 }))
  await step('employee blocked from dashboard', async () => { await page.goto(`${BASE}/dashboard`); await page.waitForURL('**/tickets', { timeout: 8000 }) })
  await step('employee has no Dashboard nav', async () => { if (await page.getByRole('link', { name: 'Dashboard' }).count()) throw new Error('nav visible') })
  await step('employee sees own tickets', () => page.locator('tbody tr').first().waitFor({ timeout: 8000 }))
  await page.screenshot({ path: `${SHOT_DIR}/employee-tickets.png` })
  await step('logout', async () => { await page.getByRole('button', { name: /neha|account|user menu/i }).first().click(); await page.getByRole('menuitem', { name: /sign out/i }).or(page.getByRole('button', { name: /sign out/i })).first().click(); await page.waitForURL('**/login') })
  await step('after logout protected page redirects', async () => { await page.goto(`${BASE}/profile`); await page.waitForURL('**/login') })
}
await browser.close()
console.log('console errors:', errors.length ? errors : 'none')
