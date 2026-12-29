// Three isolated contexts, no outgoing requests or messages. Never capture a live token.
const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const base = 'http://127.0.0.1:' + Number(process.argv[2])
const errors = []
const click = (p, name) => p.getByRole('button', { name, exact: true }).first().click()
async function page(browser, width) {
  const p = await browser.newPage({ viewport: { width, height: 860 }, hasTouch: true })
  p.setDefaultTimeout(25000)
  p.on('dialog', (d) => d.accept())
  p.on('pageerror', (e) => errors.push(e.message))
  await p.route('**/*', (r) => (new URL(r.request().url()).origin === base ? r.continue() : r.abort()))
  return p
}
async function download(p, name, suffix) {
  const [file] = await Promise.all([p.waitForEvent('download'), click(p, name)])
  assert.ok(file.suggestedFilename().toLowerCase().endsWith(suffix))
  assert.equal(await file.failure(), null)
}
async function shot(p, name) {
  assert.equal(await p.evaluate(() => document.documentElement.scrollWidth === innerWidth), true, name)
  if (process.env.FORMS_SHOTS) await p.screenshot({ path: process.env.FORMS_SHOTS + '/' + name + '.png' })
}
async function run(browser) {
  const owner = await page(browser, 1280)
  await owner.goto(base)
  await owner.locator('[name=identifier]').fill('member')
  await owner.locator('[name=password]').fill('test-password')
  await click(owner, 'Sign in')
  await owner.locator('.topbar').waitFor()
  await owner.goto(base + '/?page=Forms%20%26%20Assessments&workspace=3')
  await click(owner, 'Access')
  await click(owner, 'Choose completed survey')
  await owner.getByRole('combobox', { name: /^Reviewer/ }).selectOption('-1')
  await owner.getByText('Allow Excel & PDF exports').click()
  await click(owner, 'Share survey')
  await owner.getByText('Survey shared.', { exact: true }).waitFor()
  await shot(owner, 'handoff')
  await click(owner, 'My Forms')
  await click(owner, 'Collect Responses')
  await owner.getByLabel('Who can open this link?').selectOption('anyone')
  await owner.getByText('Invitation, expiration & response limits').click()
  await owner.getByLabel('Individual invitation label').fill('Walkthrough A')
  await owner.getByLabel('Email address', { exact: true }).check()
  await shot(owner, 'invitation')
  await click(owner, 'Create link')
  const url = await owner.getByLabel('Shareable link', { exact: true }).inputValue()
  assert.equal(new URL(url).origin, base)
  assert.ok(new URL(url).hash.startsWith('#collect='))
  const mail = await owner.locator('.fd-preview a[href^="mailto:"]').getAttribute('href')
  assert.ok(decodeURIComponent(mail).includes(url))
  const qr = owner.getByRole('img', {name:'Scan to open the response form'})
  await qr.waitFor()
  assert(await qr.evaluate(async img=>{await img.decode();return img.naturalWidth>200}))
  await download(owner, 'Download QR code', '.png')
  await owner.close()

  const guest = await page(browser, 375)
  await guest.goto(url)
  await guest.getByLabel('Email address').fill('walker@example.test')
  await click(guest, 'No')
  await guest.getByPlaceholder('Your answer').fill('Paint cans by entrance')
  assert.equal(await guest.locator('.sidebar,.topbar').count(), 0)
  await click(guest, 'Review answers')
  await click(guest, 'Submit')
  await guest.getByText('Response submitted', { exact: true }).waitFor()
  await guest.close()

  const limited = await page(browser, 390)
  await limited.goto(base + '/#portal')
  await limited.getByLabel('Username').fill('inspection-review')
  await limited.getByLabel('Password').fill('sample-restricted-review')
  await click(limited, 'Sign in')
  await click(limited, 'Shared inspections')
  await limited.getByRole('button', { name: /^Review survey/ }).click()
  await limited.getByText('23 Fiction Road', { exact: true }).waitFor()
  await limited.getByText('Note · Inspection note 50', { exact: true }).waitFor()
  assert.equal(await limited.locator('.sidebar,.topbar').count(), 0)
  await shot(limited, 'portal-review')
  await download(limited, 'Excel', '.xlsx')
  await download(limited, 'PDF', '.pdf')
  await click(limited, 'Sign out')
  await limited.getByLabel('Password').waitFor()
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
