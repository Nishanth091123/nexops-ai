import { EMPLOYEE, EMPLOYEE_2, ENGINEER, expect, test } from '../support/fixtures'

test('employee sees only their own work and no staff screens', async ({ signIn }) => {
  const emp = await signIn(EMPLOYEE)
  await expect(emp).toHaveURL(/\/tickets/)
  for (const name of ['Dashboard', 'Administration', 'Automation']) {
    await expect(emp.getByRole('link', { name })).toHaveCount(0)
  }
  for (const path of ['/dashboard', '/admin/users', '/admin/audit', '/automation', '/kb/new']) {
    await emp.goto(path)
    await emp.waitForURL((u) => u.pathname !== path)
  }
  await emp.goto('/tickets')
  const rows = emp.locator('tbody tr')
  await expect(rows.first()).toBeVisible()
  await expect(emp.getByRole('columnheader', { name: 'Breach risk' })).toHaveCount(0)
})

test("another employee's ticket link shows not found", async ({ signIn }) => {
  const a = await signIn(EMPLOYEE)
  await a.goto('/tickets/new')
  await a.getByLabel('Title').fill('Private ticket for the RBAC check')
  await a.getByLabel('Description').fill('Only Karthik and IT staff may read this ticket.')
  await a.getByRole('button', { name: 'Create ticket' }).click()
  await a.waitForURL(/\/tickets\/[0-9a-f-]{36}$/)
  const url = new URL(a.url()).pathname

  const b = await signIn(EMPLOYEE_2)
  await b.goto(url)
  await expect(b.getByText(/not found|does not exist|no access/i).first()).toBeVisible()
  await expect(b.getByText('Only Karthik and IT staff may read this ticket.')).toHaveCount(0)
})

test('engineer works tickets but has no administration', async ({ signIn }) => {
  const eng = await signIn(ENGINEER)
  await expect(eng).toHaveURL(/\/dashboard/)
  await expect(eng.getByRole('link', { name: 'Administration' })).toHaveCount(0)
  await eng.goto('/admin/users')
  await eng.waitForURL('**/dashboard')
  await eng.goto('/automation')
  await expect(eng.getByRole('heading', { name: /Automation/ }).first()).toBeVisible()
})
