// Local fixture only. The pytest driver supplies the disposable workspace and loopback port.
const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const { randomUUID } = require('node:crypto')
const port = Number(process.argv[2])
assert(Number.isInteger(port) && port > 0 && port <= 65535)
const origin = 'http://127.0.0.1:' + port

async function exercise(browser) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 850 } })
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  page.setDefaultTimeout(10000)
  const button = name => page.getByRole('button', { name, exact: true })
  const label = name => page.getByLabel(name, { exact: true })
  const expand = name => page.locator('summary').filter({ hasText: name }).click()
  const save = async name => {
    const [response] = await Promise.all([
      page.waitForResponse(r => r.url().endsWith('/api/admin/accounts/3') && r.request().method() === 'POST'),
      button(name).click()
    ])
    assert.equal(response.status(), 200)
    await page.getByText((await response.json()).message, { exact: true }).waitFor()
    await button('Close account controls').waitFor()
  }
  await page.goto(origin + '/?page=Settings&workspace=3')
  await page.locator('[name=identifier]').fill('admin')
  await page.locator('[name=password]').fill('test-password')
  await button('Sign in').click()
  await button('Sample data').click()
  const legacy = page.getByRole('link', { name: 'View Legacy Interface' })
  assert.equal(await legacy.getAttribute('href'), '/legacy/Settings?fp_page=Settings&fp_workspace=3')
  for (const value of ['employees', 'stores', 'activate']) {
    await label('Sample data action').selectOption(value)
    assert(await button('Apply sample data action').isDisabled())
    const word = value === 'activate' ? 'ACTIVATE' : 'IMPORT'
    await label('Type ' + word + ' to confirm').fill(word)
    await button('Apply sample data action').click()
    await page.getByText(value === 'activate' ? /1 employees reactivated/ : /1 created,/).waitFor()
    if (value === 'stores') await page.getByText(/Brandon Keller/).first().waitFor()
  }
  await button('Account access').click()
  await expand('Login account lookup')
  assert.equal(await legacy.getAttribute('href'), '/legacy/Admin_Controls?fp_page=Admin+controls&fp_workspace=3')
  await label('Username or email').fill(' MEMBER @Example.Test ')
  await button('Check login account').click()
  const lookup = page.locator('details').filter({ hasText: 'Login account lookup' })
  await lookup.getByRole('columnheader', { name: 'Normalized email' }).waitFor()
  assert.deepEqual((await lookup.locator('tbody td').allTextContents()).slice(6, 10),
    ['3', '2', 'member', 'member@example.test'])
  await button('Account details').click()
  const search = label('Find an account…')
  await search.fill('member')
  await button('Manage account').click()
  await expand('Account status')
  await label('Type DISABLE to confirm').fill('DISABLE')
  await search.fill('outside')
  assert.equal(await button('Close account controls').count(), 0)
  await search.fill('member')
  await page.getByRole('columnheader', { name: 'Workspace', exact: true }).waitFor()
  await page.locator('table').filter({ hasText: 'Workspace' }).getByRole('cell', { name: '3', exact: true }).waitFor()
  await button('Manage account').click()
  await expand('Account status')
  assert(await button('Disable user').isDisabled())
  await label('Type DISABLE to confirm').fill('DISABLE')
  await save('Disable user')
  await lookup.getByRole('cell', { name: 'Inactive', exact: true }).waitFor()
  await expand('Account status')
  await save('Reactivate user')
  await expand('Manager assignment')
  await save('Remove manager assignment')
  await expand('Manager assignment')
  await label('Assign to manager').selectOption('2')
  await save('Assign manager')
  for (const role of ['Manager', 'User']) {
    await label('New role').selectOption(role)
    await save('Update role')
    assert.equal(await label('New role').inputValue(), role)
  }
  const password = randomUUID()
  await expand('Temporary password')
  await label('Temporary password').fill(password)
  await label('Confirm temporary password').fill(password)
  await save('Set temporary password')
  const member = await browser.newPage()
  await member.goto(origin + '/?page=Admin+controls&workspace=3')
  await member.locator('[name=identifier]').fill('member')
  await member.locator('[name=password]').fill(password)
  await member.getByRole('button', { name: 'Sign in', exact: true }).click()
  await member.waitForURL(/page=dashboard&workspace=3/)
  assert.equal((await member.request.get(origin + '/api/admin/accounts')).status(), 403)
  assert.deepEqual(errors, [])
}

;(async () => {
  const browser = await chromium.launch({ args: ['--no-sandbox'] })
  try { await exercise(browser) } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode = 1 })
