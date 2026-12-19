import { ADMIN, EMPLOYEE, ENGINEER, expect, stamp, test } from '../support/fixtures'

// Flow 1 from the Stage 1 doc: employee submits -> AI triage suggests -> engineer decides,
// assigns, works and resolves -> employee sees the result and rates it -> audit trail.
test('core ticket lifecycle across all three roles', async ({ signIn }) => {
  const s = stamp()
  const title = `E2E laptop VPN drops ${s}`

  const emp = await signIn(EMPLOYEE)
  await emp.goto('/tickets/new')
  await emp.getByLabel('Title').fill(title)
  await emp.getByLabel('Description').fill('Since Monday my VPN disconnects every few minutes and I lose my Teams calls.')
  // Live AI preview (scripted test-double model); nothing is applied until the user chooses.
  await emp.getByRole('button', { name: 'Use these values' }).click()
  await expect(emp.getByLabel('Priority')).toHaveValue('P2')
  await emp.getByRole('button', { name: 'Create ticket' }).click()
  await emp.waitForURL(/\/tickets\/[0-9a-f-]{36}$/)
  const url = new URL(emp.url()).pathname
  await expect(emp.getByRole('heading', { name: title })).toBeVisible()

  const eng = await signIn(ENGINEER)
  await eng.goto(url)
  await expect(eng.getByText('AI assistance')).toBeVisible()
  await eng.getByRole('button', { name: 'Accept' }).click()
  await expect(eng.getByText('accepted', { exact: false }).first()).toBeVisible()

  await eng.getByRole('button', { name: 'Assign', exact: true }).click()
  const assign = eng.getByRole('dialog')
  await assign.getByLabel('Assignment group').selectOption({ label: 'Desktop Support' })
  await assign.getByLabel('Assignee').selectOption({ label: 'Arjun Mehta' })
  await assign.getByRole('button', { name: /^(assign|save)/i }).last().click()
  await expect(eng.getByText('Arjun Mehta').first()).toBeVisible()

  await eng.getByLabel('Write a reply').fill(`Internal ${s}: user's home router firmware is old.`)
  await eng.getByLabel('Internal note').check()
  await eng.getByRole('button', { name: 'Send' }).click()
  await expect(eng.getByText(`Internal ${s}`)).toBeVisible()
  // The internal-note switch stays on after sending (safer default); switch it off to reply.
  await expect(eng.getByLabel('Internal note')).toBeChecked()
  await eng.getByLabel('Internal note').uncheck()
  await eng.getByLabel('Write a reply').fill(`Public ${s}: please switch the VPN profile to TCP.`)
  await eng.getByRole('button', { name: 'Send' }).click()
  await expect(eng.getByText(`Public ${s}`)).toBeVisible()

  await eng.getByRole('button', { name: 'Resolve', exact: true }).click()
  await eng.getByRole('dialog').getByLabel(/Resolution notes/).fill('Switched the VPN profile to TCP; stable for an hour.')
  await eng.getByRole('dialog').getByRole('button', { name: 'Resolve' }).click()
  await expect(eng.getByText('Resolved').first()).toBeVisible()

  await emp.reload()
  await expect(emp.getByText('Resolved').first()).toBeVisible()
  await expect(emp.getByText(`Public ${s}`)).toBeVisible()
  await expect(emp.getByText(`Internal ${s}`)).toHaveCount(0)
  await expect(emp.getByText('Switched the VPN profile to TCP')).toBeVisible()
  await emp.getByRole('button', { name: 'Rate support' }).click()
  await emp.getByRole('radio', { name: '5 stars' }).click()
  await emp.getByRole('button', { name: 'Submit rating' }).click()
  await expect(emp.getByRole('button', { name: 'Rated 5/5' })).toBeVisible()

  const admin = await signIn(ADMIN)
  await admin.goto('/admin/audit')
  await admin.getByLabel('Action starts with').fill('ticket.')
  await admin.getByRole('button', { name: 'Apply' }).click()
  await expect(admin.getByText('ticket.resolved').first()).toBeVisible()
  await expect(admin.getByText('ticket.rated').first()).toBeVisible()
})

test('ticket list, search, filters and the dashboard work from live data', async ({ signIn }) => {
  const admin = await signIn(ADMIN)
  await expect(admin.getByText('SLA compliance').first()).toBeVisible()
  await expect(admin.getByRole('heading', { name: 'Predicted SLA breaches' })).toBeVisible()
  await admin.getByLabel('Search tickets', { exact: true }).fill('VPN')
  await admin.keyboard.press('Enter')
  await admin.waitForURL(/q=VPN/)
  await expect(admin.locator('tbody tr').first()).toBeVisible()
  await admin.goto('/tickets?sla=at_risk')
  await expect(admin.getByRole('columnheader', { name: 'Breach risk' })).toBeVisible()
})
