import { ADMIN, EMPLOYEE, ENGINEER, ENGINEER_2, expect, stamp, test } from '../support/fixtures'

/**
 * One ticket through all three portals: the employee raises it, the Desktop Support engineer
 * (auto-assigned) sets an expected fix date, chats, asks for a part and writes the management
 * report; the IT Manager approves the part, comments, and reads the report.
 */
test('employee → agent → management: ETA, chat, parts approval, report', async ({ signIn }) => {
  test.setTimeout(120_000)
  const s = stamp()
  const title = `Laptop will not charge ${s}`

  // Employee portal
  const emp = await signIn(EMPLOYEE)
  await expect(emp.getByTestId('portal-name')).toHaveText('Employee portal')
  await emp.getByRole('link', { name: /^Hardware/ }).click()
  await emp.getByLabel('Title').fill(title)
  await emp.getByLabel('Description').fill('The charger light is on but the battery stays at 3 percent.')
  await emp.getByRole('button', { name: 'Create ticket' }).click()
  await emp.waitForURL(/\/tickets\/[0-9a-f-]{36}$/)
  const ticketPath = new URL(emp.url()).pathname
  const timeline = emp.getByTestId('status-timeline')
  await expect(timeline.getByText('Submitted')).toBeVisible()
  // Auto-assigned to a Desktop Support engineer.
  await expect(timeline.getByText(/Arjun Mehta|Kavya Iyer/)).toBeVisible()
  const assignee = (await timeline.getByText(/Arjun Mehta|Kavya Iyer/).innerText()).trim()
  await expect(emp.getByRole('link', { name: 'Email' })).toHaveAttribute('href', /^mailto:(arjun\.mehta|kavya\.iyer)@demo\.example\.com\?subject=%5BPD-\d+%5D/)

  // Agent workspace: the assigned engineer
  const eng = await signIn(assignee === 'Arjun Mehta' ? ENGINEER : ENGINEER_2)
  await expect(eng.getByTestId('portal-name')).toHaveText('Agent workspace')
  await eng.goto(ticketPath)
  await expect(eng.getByRole('tab', { name: /Employee chat/ })).toBeVisible()
  await expect(eng.getByRole('link', { name: 'Email' })).toHaveAttribute('href', /^mailto:karthik\.subramanian@demo\.example\.com/)
  const eta = new Date(Date.now() + 2 * 86_400_000)
  const pad = (n: number) => String(n).padStart(2, '0')
  await eng.getByLabel('Expected fix date').fill(`${eta.getFullYear()}-${pad(eta.getMonth() + 1)}-${pad(eta.getDate())}T17:00`)
  await eng.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(eng.getByText('Expected fix date shared with the requester.')).toBeVisible()

  // Quick reply (no AI needed) fills the box; the AI suggestion replaces it, labelled, unsent.
  await eng.getByRole('group', { name: 'Quick replies' }).getByRole('button', { name: 'Need details' }).click()
  await expect(eng.getByLabel('Write a reply')).toHaveValue(/^Hi Karthik, could you share a screenshot/)
  await eng.getByRole('button', { name: 'AI suggest' }).click()
  await expect(eng.getByTestId('ai-reply-notice')).toContainText('AI suggestion')
  await expect(eng.getByLabel('Write a reply')).toHaveValue('Hi Karthik, the new charger is on its way. I will update you here.')
  await expect(eng.getByTestId('comment')).toHaveCount(0) // nothing sent yet
  await eng.getByLabel('Write a reply').fill('I am ordering a new charger for you.')
  await eng.getByRole('button', { name: 'Send' }).click()
  await eng.getByRole('radio', { name: 'Internal note' }).click()
  await eng.getByLabel('Write a reply').fill('Charger cable is frayed; warranty expired.')
  await eng.getByRole('button', { name: 'Add note' }).click()
  await expect(eng.getByTestId('comment').filter({ hasText: 'warranty expired' }).getByText('Internal note')).toBeVisible()

  await eng.getByRole('tab', { name: 'Requirements' }).click()
  await eng.getByRole('button', { name: 'Request a part' }).click()
  await eng.getByLabel('Item').fill(`65W USB-C charger ${s}`)
  await eng.getByLabel('Why is it needed?').fill('Original charger is broken and out of warranty.')
  await eng.getByRole('button', { name: 'Send for approval' }).click()
  await expect(eng.getByTestId('part-request').getByText('Waiting for approval')).toBeVisible()
  await expect(eng.getByRole('button', { name: 'Approve' })).toHaveCount(0) // engineers cannot approve

  // Management console: IT Manager approves and comments
  const mgr = await signIn(ADMIN)
  await expect(mgr).toHaveURL(/\/manage$/)
  await expect(mgr.getByTestId('portal-name')).toHaveText('Management console')
  await mgr.getByRole('link', { name: 'Approvals' }).click()
  const row = mgr.getByTestId('approval-part').filter({ hasText: `65W USB-C charger ${s}` })
  await row.getByRole('button', { name: 'Approve' }).click()
  await expect(mgr.getByText(/approved\. The engineer has been notified/)).toBeVisible()
  await mgr.goto(ticketPath)
  await mgr.getByLabel('Write a reply').fill('Manager: approved, please prioritise.')
  await mgr.getByRole('button', { name: 'Send' }).click()
  await expect(mgr.getByTestId('comment').filter({ hasText: 'Manager: approved' })).toBeVisible()

  // Employee sees the date, the parts wait, and the conversation (no internal note)
  await emp.reload()
  await expect(timeline.getByText(/Expected fix by/)).toBeVisible()
  await expect(timeline.getByText('Waiting for a spare part')).toBeVisible()
  await expect(emp.getByTestId('comment').filter({ hasText: 'ordering a new charger' }).getByText('IT Engineer')).toBeVisible()
  await expect(emp.getByTestId('comment').filter({ hasText: 'Manager: approved' }).getByText('Manager', { exact: true })).toBeVisible()
  await expect(emp.getByText('warranty expired')).toHaveCount(0)

  // Engineer receives the part, resolves, and writes the management report with the AI draft
  await eng.reload()
  await eng.getByRole('tab', { name: 'Requirements' }).click()
  await eng.getByRole('button', { name: 'Mark received' }).click()
  await expect(eng.getByRole('button', { name: 'Mark received' })).toHaveCount(0)
  await expect(eng.getByTestId('part-request')).toContainText('Received')
  // A colleague from the same team resolves it: the ticket now names them, not the auto-assignee.
  const other = await signIn(assignee === 'Arjun Mehta' ? ENGINEER_2 : ENGINEER)
  const otherName = assignee === 'Arjun Mehta' ? 'Kavya Iyer' : 'Arjun Mehta'
  await other.goto(ticketPath)
  await other.getByRole('button', { name: 'Resolve', exact: true }).click()
  const dlg = other.getByRole('dialog')
  await dlg.getByRole('button', { name: 'Part replaced' }).click()
  await expect(dlg.getByLabel(/Resolution notes/)).toHaveValue(/^Resolved: replaced the faulty part/)
  await dlg.getByRole('button', { name: 'Resolve' }).click()
  await expect(other.getByText('Resolved').first()).toBeVisible()
  await emp.reload()
  await expect(timeline.getByText(otherName)).toBeVisible()

  await eng.reload()
  await eng.getByRole('tab', { name: 'Management report' }).click()
  await eng.getByRole('button', { name: 'AI draft' }).click()
  await expect(eng.getByTestId('ai-draft-notice')).toContainText('AI suggestion')
  await expect(eng.getByLabel('Root cause')).toHaveValue('Faulty charger cable.')
  await eng.getByLabel('Time spent (minutes)').fill('40')
  await eng.getByRole('button', { name: 'Save report' }).click()
  await expect(eng.getByText('Report saved for management.')).toBeVisible()

  // Manager reads it in Reports
  await mgr.getByRole('link', { name: 'Reports' }).click()
  const report = mgr.getByTestId('report-row').filter({ hasText: title })
  await expect(report).toContainText('Faulty charger cable.')
  await expect(report).toContainText('40m')
})

test('engineer cannot open a ticket from another department queue', async ({ signIn }) => {
  const s = stamp()
  const emp = await signIn(EMPLOYEE)
  await emp.goto('/portal')
  await emp.getByRole('link', { name: /^Network/ }).click()
  await emp.getByLabel('Title').fill(`VPN blocked at branch ${s}`)
  await emp.getByLabel('Description').fill('The branch office cannot reach the VPN gateway.')
  await emp.getByRole('button', { name: 'Create ticket' }).click()
  await emp.waitForURL(/\/tickets\/[0-9a-f-]{36}$/)
  const path = new URL(emp.url()).pathname

  const eng = await signIn(ENGINEER) // Desktop Support + Service Desk, not Network
  await eng.goto(path)
  await expect(eng.getByText('Ticket not found')).toBeVisible()
  await eng.goto(`/agent?q=${encodeURIComponent(`VPN blocked at branch ${s}`)}`)
  await expect(eng.getByText('No tickets match these filters')).toBeVisible()
})

test('management dashboard drills down: cards, departments and critical issues', async ({ signIn }) => {
  const mgr = await signIn(ADMIN)
  await mgr.getByRole('link', { name: /Open now: open the matching tickets/ }).click()
  await mgr.waitForURL(/\/tickets\?.*status=new/)
  await expect(mgr.getByRole('heading', { name: 'All tickets' })).toBeVisible()
  await expect(mgr.locator('tbody tr').first()).toBeVisible()

  await mgr.getByRole('link', { name: 'Departments & teams' }).click()
  const finance = mgr.getByTestId('breakdown-row').filter({ hasText: 'Finance' })
  await finance.getByRole('link').first().click()
  await mgr.waitForURL(/department_id=/)
  await expect(mgr.getByTestId('drill-filter')).toContainText('department')

  await mgr.goto('/manage')
  const banner = mgr.getByTestId('critical-banner')
  await expect(banner).toContainText(/critical issues? needs? attention/)
  await banner.getByRole('link', { name: /^\d+ SLA breached$/ }).click()
  await mgr.waitForURL(/sla=breached/)
})

test('employee leaves the category empty: the ticket is auto-routed from its text', async ({ signIn }) => {
  const s = stamp()
  const emp = await signIn(EMPLOYEE)
  await emp.goto('/tickets/new')
  await expect(emp.getByText(/reads your description and sends it to the right team/)).toBeVisible()
  await emp.getByLabel('Title').fill(`Printer jams on every page ${s}`)
  await emp.getByLabel('Description').fill('The office printer shows a paper jam error and will not print.')
  await emp.getByRole('button', { name: 'Create ticket' }).click()
  await emp.waitForURL(/\/tickets\/[0-9a-f-]{36}$/)
  const path = new URL(emp.url()).pathname

  const mgr = await signIn(ADMIN)
  await mgr.goto(path)
  await expect(mgr.getByTestId('auto-routed')).toHaveText('(auto-routed by AI)')
  await expect(mgr.getByText(/^Hardware/).first()).toBeVisible()
  await mgr.getByRole('tab', { name: 'History' }).click()
  await expect(mgr.getByText(/auto-routed the ticket from its description to/)).toBeVisible()
  await expect(mgr.getByText(/Hardware \/ \w+ \(\d+%, ticket_classifier/)).toBeVisible()
})
