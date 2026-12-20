import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { type Browser, type Page, expect, test as base } from '@playwright/test'

export const PASSWORD = process.env.DEMO_PASSWORD ?? ''
if (!PASSWORD) throw new Error('Set DEMO_PASSWORD (the SEED_DEMO_PASSWORD for the e2e seed).')

// Synthetic demo accounts created by the seed (all @demo.example.com, labelled synthetic).
export const ADMIN = 'priya.raman@demo.example.com'
export const ENGINEER = 'arjun.mehta@demo.example.com'
export const ENGINEER_2 = 'kavya.iyer@demo.example.com'
/** Network Operations engineer: VPN tickets are auto-routed to this team. */
export const NETWORK_ENGINEER = 'vikram.singh@demo.example.com'
export const EMPLOYEE = 'karthik.subramanian@demo.example.com'
export const EMPLOYEE_2 = 'neha.sharma@demo.example.com'

// Failed requests the app expects and handles (permission checks, conflicts, validation).
const EXPECTED = /status of (401|403|404|409|413|415|422|429)\b/

export type SignIn = (email: string, password?: string) => Promise<Page>

async function newSession(browser: Browser, errors: string[], email: string, password: string) {
  const ctx = await browser.newContext()
  const page = await ctx.newPage()
  page.on('console', (m) => {
    if (m.type() === 'error' && !EXPECTED.test(m.text())) errors.push(`${email}: ${m.text()}`)
  })
  page.on('pageerror', (e) => errors.push(`${email}: ${e.message}`))
  page.on('dialog', (d) => {
    errors.push(`${email}: unexpected ${d.type()} dialog: ${d.message()}`)
    void d.dismiss()
  })
  await page.goto('/login')
  await page.getByLabel('Work email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.waitForURL((u) => !u.pathname.startsWith('/login'))
  return page
}

export const test = base.extend<{ signIn: SignIn; consoleErrors: string[] }>({
  consoleErrors: async ({}, use) => {
    const errors: string[] = []
    await use(errors)
    expect(errors, 'browser console errors, page errors or dialogs').toEqual([])
  },
  signIn: async ({ browser, consoleErrors }, use) => {
    await use((email, password = PASSWORD) => newSession(browser, consoleErrors, email, password))
  },
})

export { expect }

export const stamp = () => Date.now().toString().slice(-7)

/** The newest email in the labelled development mailbox for ``to`` (SMTP is not configured). */
export async function latestEmailLink(to: string, path: string): Promise<string> {
  const dir = resolve(process.env.DEV_MAILBOX_DIR ?? '../backend/var/e2e-mailbox')
  for (let i = 0; i < 40; i++) {
    const files = readdirSync(dir, { withFileTypes: true })
      .filter((f) => f.isFile() && f.name.endsWith('.eml'))
      .map((f) => join(dir, f.name))
      .sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs)
    for (const file of files) {
      const raw = readFileSync(file, 'utf8')
      if (!raw.includes(`To: ${to}`)) continue
      // quoted-printable: join soft line breaks and decode =3D
      const body = raw.replace(/=\r?\n/g, '').replace(/=3D/g, '=')
      const m = body.match(new RegExp(`https?://\\S+${path}\\?token=[\\w-]+`))
      if (m) return new URL(m[0]).pathname + new URL(m[0]).search
    }
    await new Promise((r) => setTimeout(r, 250))
  }
  throw new Error(`No ${path} email for ${to} in ${dir}`)
}
