import { ADMIN, EMPLOYEE, PASSWORD, expect, latestEmailLink, stamp, test } from '../support/fixtures'

test('wrong password is refused without saying whether the account exists', async ({ page }) => {
  await page.goto('/login')
  for (const email of [EMPLOYEE, 'nobody@demo.example.com']) {
    await page.getByLabel('Work email').fill(email)
    await page.getByLabel('Password').fill('definitely-not-the-password')
    await page.getByRole('button', { name: 'Sign in' }).click()
    await expect(page.getByRole('alert')).toContainText(/email or password/i)
  }
  await expect(page).toHaveURL(/\/login/)
})

test('session survives a reload, tokens stay out of JavaScript, logout ends it', async ({ signIn }) => {
  const page = await signIn(ADMIN)
  await expect(page.getByRole('heading', { name: /Welcome back, Priya/ })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: /Welcome back, Priya/ })).toBeVisible()
  // Access token only in memory; refresh token only in an HttpOnly cookie.
  const stored = await page.evaluate(() => ({
    cookie: document.cookie,
    local: JSON.stringify(localStorage),
    session: JSON.stringify(sessionStorage),
  }))
  expect(stored.cookie).not.toMatch(/refresh/i)
  expect(stored.local + stored.session).not.toMatch(/eyJ[\w-]+\.[\w-]+/)
  const cookies = await page.context().cookies()
  const refresh = cookies.find((c) => /refresh/i.test(c.name))
  expect(refresh?.httpOnly).toBe(true)
  expect(refresh?.sameSite).toBe('Strict')

  await page.getByRole('button', { name: /Priya Raman/ }).click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await page.waitForURL('**/login')
  await page.goto('/tickets')
  await page.waitForURL('**/login')
  await page.goBack()
  await expect(page).toHaveURL(/\/login/)
})

test('forgot password: email link, new password works, old one stops working', async ({ page, signIn }) => {
  const email = 'rohan.gupta@demo.example.com'
  await page.goto('/login')
  await page.getByRole('link', { name: 'Forgot your password?' }).click()
  await page.getByLabel('Work email').fill(email)
  await page.getByRole('button', { name: 'Send reset link' }).click()
  await expect(page.getByRole('status')).toContainText('If an active account uses that email')
  await page.goto(await latestEmailLink(email, '/reset-password'))
  const fresh = `Fresh-Pass-${stamp()}!x`
  await page.getByLabel('New password', { exact: true }).fill(fresh)
  await page.getByLabel('Confirm new password').fill(fresh)
  await page.getByRole('button', { name: 'Set new password' }).click()
  await page.waitForURL('**/login')

  await page.getByLabel('Work email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toBeVisible()
  const signedIn = await signIn(email, fresh)
  await expect(signedIn).toHaveURL(/\/tickets/)
})

test('an admin invites a new hire who activates the account from the email', async ({ signIn, page }) => {
  const admin = await signIn(ADMIN)
  const s = stamp()
  const email = `new.hire${s}@demo.example.com`
  await admin.goto('/admin/users')
  await admin.getByRole('button', { name: 'Invite user' }).click()
  const d = admin.getByRole('dialog')
  await d.getByLabel('Work email').fill(email)
  await d.getByLabel('Full name').fill(`New Hire ${s}`)
  await d.getByRole('button', { name: 'Send invitation' }).click()
  await expect(admin.getByText(email).first()).toBeVisible()

  await page.goto(await latestEmailLink(email, '/accept-invite'))
  const pw = `Welcome-${s}-Aboard!`
  await page.getByLabel('Full name').fill(`New Hire ${s}`)
  await page.getByLabel('Password', { exact: true }).fill(pw)
  await page.getByLabel('Confirm password').fill(pw)
  await page.getByRole('button', { name: 'Activate account' }).click()
  await page.waitForURL((u) => !u.pathname.startsWith('/accept-invite'))
  await expect(page.getByText(`New Hire ${s}`).first()).toBeVisible()
  // The link is single-use.
  await page.goto(await latestEmailLink(email, '/accept-invite'))
  await page.getByLabel('Full name').fill(`New Hire ${s}`)
  await page.getByLabel('Password', { exact: true }).fill(pw)
  await page.getByLabel('Confirm password').fill(pw)
  await page.getByRole('button', { name: 'Activate account' }).click()
  await expect(page.getByRole('alert')).toBeVisible()
})

test('an admin resends an invitation; only the newest link works', async ({ signIn, page }) => {
  const admin = await signIn(ADMIN)
  const s = stamp()
  const email = `resend${s}@demo.example.com`
  const name = `Resend Hire ${s}`
  await admin.goto('/admin/users')
  await admin.getByRole('button', { name: 'Invite user' }).click()
  const d = admin.getByRole('dialog')
  await d.getByLabel('Work email').fill(email)
  await d.getByLabel('Full name').fill(name)
  await d.getByRole('button', { name: 'Send invitation' }).click()
  await expect(admin.getByText(email).first()).toBeVisible()
  const firstLink = await latestEmailLink(email, '/accept-invite')

  await admin.getByRole('button', { name: `Edit ${name}` }).click()
  await admin.getByRole('dialog').getByRole('button', { name: 'Resend invitation' }).click()
  await expect(admin.getByText(`A new invitation was sent to ${email}`)).toBeVisible()
  let secondLink = firstLink
  for (let i = 0; i < 20 && secondLink === firstLink; i++) secondLink = await latestEmailLink(email, '/accept-invite')
  expect(secondLink).not.toEqual(firstLink)

  const pw = `Welcome-${s}-Again!`
  const activate = async (link: string) => {
    await page.goto(link)
    await page.getByLabel('Full name').fill(name)
    await page.getByLabel('Password', { exact: true }).fill(pw)
    await page.getByLabel('Confirm password').fill(pw)
    await page.getByRole('button', { name: 'Activate account' }).click()
  }
  await activate(firstLink)
  await expect(page.getByRole('alert')).toBeVisible()
  await activate(secondLink)
  await page.waitForURL((u) => !u.pathname.startsWith('/accept-invite'))
  await expect(page.getByText(name).first()).toBeVisible()
})
