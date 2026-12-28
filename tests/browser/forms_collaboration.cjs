const { chromium, webkit } = require('playwright')
const assert = require('node:assert/strict')
const root = 'http://127.0.0.1:' + Number(process.argv[2])
const errors = []
const button = (p, name) => p.getByRole('button', { name, exact: true }).first()
const label = (p, name) => p.getByLabel(name, { exact: true }).first()
async function login(browser, who, width) {
  const p = await browser.newPage({ viewport: { width: 1440, height: 865 } })
  p.on('pageerror', (err) => errors.push(err.message))
  p.on('dialog', async (d) => {
    if (d.type() === 'alert') errors.push(d.message())
    await d.accept()
  })
  p.setDefaultTimeout(25000)
  await p.route('**/*', (r) => (new URL(r.request().url()).origin === root ? r.continue() : r.abort()))
  await p.goto(root)
  await p.locator('[name=identifier]').fill(who)
  await p.locator('[name=password]').fill('test-password')
  await button(p, 'Sign in').click()
  await p.locator('.topbar').waitFor()
  await p.waitForLoadState('networkidle')
  await label(p, 'Find a Page or Tool').fill('Forms & Assessments')
  await button(p, 'Forms & Assessments').first().click()
  await button(p, 'My Forms').waitFor()
  await p.setViewportSize({ width, height: 865 })
  return p
}
async function save(p, change) {
  const [ack] = await Promise.all([p.waitForResponse(root + '/api/forms/draft'), change()])
  assert.equal(ack.status(), 200)
}
async function test(browser) {
  const p = await login(browser, 'member', 1280)
  await button(p, 'Edit').click()
  await button(p, 'Design & settings').click()
  const sample = await p.evaluate(() => {
    const canvas = document.createElement('canvas')
    const g = canvas.getContext('2d')
    g.fillStyle = '#00443c'
    g.fillRect(0, 0, 300, 150)
    g.fillStyle = 'white'
    g.font = '24px sans-serif'
    g.fillText('Safety check', 20, 75)
    return canvas.toDataURL().split(',')[1]
  })
  await save(p, () =>
    label(p, 'Cover image').setInputFiles({
      name: 'sample.png',
      mimeType: 'image/png',
      buffer: Buffer.from(sample, 'base64'),
    }),
  )
  await p.getByAltText('Cover image').waitFor()
  await button(p, 'Forms').click()
  await p.locator('.fa-item summary').click()
  await button(p, 'Manage access').click()
  await p.locator('.fd-check').filter({ hasText: 'manager Sample' }).first().click()
  await button(p, 'Editor').click()
  await p.locator('summary').filter({ hasText: 'Customize permissions' }).click()
  await label(p, 'Edit branching and rules').uncheck()
  await label(p, 'Change form settings').uncheck()
  const apply = button(p, 'Apply permissions to 1')
  await apply.scrollIntoViewIfNeeded()
  if (process.env.FORMS_SHOTS) await p.screenshot({ path: process.env.FORMS_SHOTS + '/collaboration.png' })
  await apply.click()
  await p.getByText('Access updated.', { exact: true }).waitFor()
  await p.close()
  const e = await login(browser, 'manager', 375)
  await button(e, 'Shared With Me').click()
  await button(e, 'Edit').click()
  await label(e, 'Question text').waitFor()
  assert.equal(await label(e, 'Form title').count(), 0)
  for (const name of ['Publish', 'Results', 'Assign & Share', 'Design & settings', 'Collect Responses'])
    assert.equal(await button(e, name).count(), 0, name)
  assert.equal(await e.getByText('Scoring & review', { exact: true }).count(), 0)
  await save(e, () => label(e, 'Question text').fill('Is the entry secured?'))
  if (process.env.FORMS_SHOTS) await e.screenshot({ path: process.env.FORMS_SHOTS + '/limited-editor.png' })
  await button(e, 'Add Question').click()
  await label(e, 'Question type').selectOption('text')
  await save(e, () => label(e, 'Question text').fill('Additional detail'))
  await button(e, 'Forms').click()
  await button(e, 'Shared With Me').waitFor()
  assert.deepEqual(errors, [])
}
;(async () => {
  const browser =
    process.env.FORMS_WEBKIT === '1'
      ? await webkit.launch({ executablePath: webkit.executablePath() })
      : await chromium.launch({ args: ['--no-sandbox'] })
  try {
    await test(browser)
  } finally {
    await browser.close()
  }
})().catch((err) => {
  console.error(err)
  process.exitCode = 1
})
