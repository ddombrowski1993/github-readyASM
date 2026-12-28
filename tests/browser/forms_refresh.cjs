// Exercise the owner's real controls. Only the replacement account uses an administrative fixture.
const { chromium, request } = require('playwright')
const assert = require('node:assert/strict')
const base = 'http://127.0.0.1:' + Number(process.argv[2])

async function replaceInspector() {
  const admin = await request.newContext({ baseURL: base, extraHTTPHeaders: { Origin: base } })
  try {
    for (const [path, data] of [
      ['/api/login', { identifier: 'admin', password: 'test-password' }],
      ['/api/forms/disable', { member: -1 }],
      [
        '/api/forms/member',
        {
          login: 'replacement-inspector',
          password: 'local-fixture-only',
          name: 'Casey Sample',
          area: 3,
          employee: 2,
        },
      ],
    ]) {
      const response = await admin.post(path, { data, maxRedirects: 0 })
      assert.equal(response.status(), 200, path)
    }
  } finally {
    await admin.dispose()
  }
}

async function run(browser) {
  const p = await browser.newPage({ viewport: { width: 1366, height: 960 } })
  p.setDefaultTimeout(30000)
  const errors = []
  p.on('pageerror', (e) => errors.push(e.message))
  await p.route('**/*', (r) => (new URL(r.request().url()).origin === base ? r.continue() : r.abort()))
  const button = (name) => p.getByRole('button', { name, exact: true }).first()
  const click = (name) => button(name).click()
  const select = (name, value) => p.getByRole('combobox', { name }).selectOption(value)
  const check = (name) => p.getByRole('checkbox', { name }).check()
  async function exclude() {
    // This controlled checkbox commits only after the new preview returns.
    const option = p.getByRole('checkbox', { name: 'Exclude these employees and preview again' })
    await option.click()
    await p.locator('.fd-preview input[type=checkbox]:checked').waitFor()
    assert.ok(await option.isChecked())
  }
  await p.goto(base)
  await p.locator('[name=identifier]').fill('member')
  await p.locator('[name=password]').fill('test-password')
  await click('Sign in')
  await p.locator('.topbar').waitFor()
  await p.goto(base + '/?page=Forms%20%26%20Assessments&workspace=3')
  await click('Collect Responses')
  await select(/^Choose recipients/, 'service')
  await p.getByText('Choose areas', { exact: true }).waitFor()
  await check(/member Sample/i)
  await select(/^Service category/, 'PMT')
  await select(/^Frequency/, 'monthly')
  await p.getByLabel('Start', { exact: true }).fill(process.env.FORMS_START)
  await check('Allow membership refresh for future periods')
  await click('Preview assignments')
  await p
    .locator('.fd-preview')
    .getByText(/Second PMT/)
    .waitFor()
  assert.ok(await button('Issue assignments').isDisabled())
  await exclude()
  await click('Issue assignments')
  await p.getByText('2 assignments issued.', { exact: true }).waitFor()

  await click('Build')
  await p.getByLabel('Form title', { exact: true }).fill('Team check · revised')
  await click('Publish')
  await click('Publish version 2')
  await p.getByText('New assignment · Version 2', { exact: true }).waitFor()
  await replaceInspector()

  await click('Responsibilities')
  await p.getByText('Refresh membership', { exact: true }).click()
  await click('Find my plans')
  const plan = p.getByRole('combobox', { name: /^Assignment plan/ })
  assert.match(await plan.locator('option:checked').innerText(), /PMT.*Version 1/)
  await click('Preview membership changes')
  const preview = p.locator('.fd-preview')
  await preview.getByText(/Field Technician/).waitFor()
  assert.ok(await button('Confirm membership changes').isDisabled())
  await exclude()
  await preview.locator('[role=alert]').waitFor({ state: 'detached' })
  await preview.getByText('2 new tasks · 2 tasks to retire', { exact: true }).waitFor()
  await preview.locator('summary').filter({ hasText: 'New tasks' }).click()
  await preview.locator('summary').filter({ hasText: 'Tasks to retire' }).click()
  assert.equal(await preview.getByText(/^Casey Sample · /).count(), 2)
  assert.equal(await preview.getByText(/^Alex Sample · /).count(), 2)
  await p
    .locator('.fd')
    .filter({ has: preview })
    .evaluate((el) => el.scrollIntoView({ block: 'center' }))
  assert.ok(await p.evaluate(() => document.documentElement.scrollWidth === innerWidth))
  if (process.env.FORMS_SHOTS) await p.screenshot({ path: process.env.FORMS_SHOTS + '/refresh.png' })
  await click('Confirm membership changes')
  await p.getByText('2 new tasks added. 2 future tasks retired.', { exact: true }).waitFor()
  await click('Preview membership changes')
  await preview.getByText('0 new tasks · 0 tasks to retire', { exact: true }).waitFor()
  assert.deepEqual(errors, [])
}

;(async () => {
  const browser = await chromium.launch({ args: ['--no-sandbox'] })
  try {
    await run(browser)
  } finally {
    await browser.close()
  }
})().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
