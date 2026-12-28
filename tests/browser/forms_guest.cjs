// Separate browser contexts for owner and guests. Reopen tabs within a shared guest profile.
const assert = require('node:assert/strict')
const { chromium, webkit } = require('playwright')
const base = 'http://127.0.0.1:' + Number(process.argv[2])
const shared = base + '/#collect=' + process.env.FORMS_EDITABLE_GUEST
const paused = base + '/#collect=' + process.env.FORMS_PAUSED_GUEST
const errors = []
const button = (p, name) => p.getByRole('button', { name, exact: true })
const answer = (p) => p.getByPlaceholder('Your answer', { exact: true })
const person = (p) => p.getByLabel('Your name', { exact: true })
const sent = (p) => p.getByRole('heading', { name: 'Response submitted', exact: true })

async function openTab(context) {
  const p = await context.newPage()
  p.setDefaultTimeout(30000)
  p.on('pageerror', (error) => errors.push(error.message))
  await p.route('**/*', (r) => (new URL(r.request().url()).origin === base ? r.continue() : r.abort()))
  return p
}

async function during(p, action, status, perform) {
  const [res] = await Promise.all([
    p.waitForResponse((r) => r.url() === base + '/api/forms/' + action),
    perform(),
  ])
  assert.equal(res.status(), status, action)
  return res.json()
}

async function saveDraft(p, value) {
  await during(p, 'save', 200, () => answer(p).fill(value))
  await p
    .locator('.fa-status')
    .filter({ hasText: /^Saved$/ })
    .waitFor()
}

async function submit(p) {
  await button(p, 'Review answers').click()
  const record = await during(p, 'submit', 200, () => button(p, 'Submit').click())
  await sent(p).waitFor()
  return record.id
}

async function run(browser) {
  const guests = await browser.newContext({ viewport: { width: 375, height: 812 }, hasTouch: true })
  const requests = []
  guests.on('request', (req) => {
    const path = new URL(req.url()).pathname
    if (path.startsWith('/api/')) requests.push(path)
  })
  const old = await openTab(guests)
  const draft = await during(old, 'start', 200, () => old.goto(shared))
  await during(old, 'save', 200, () => person(old).fill('First visitor'))
  await saveDraft(old, 'Old private note')
  const resumed = await during(old, 'start', 200, () => old.reload())
  assert.equal(resumed.id, draft.id)
  assert.equal(await answer(old).inputValue(), 'Old private note')
  assert.equal(await person(old).inputValue(), 'First visitor')
  assert.equal(
    await old.evaluate(() => {
      const cached = JSON.stringify([localStorage, sessionStorage])
      return /Old private note|First visitor/.test(cached)
    }),
    false,
  )
  await old.close()

  // Same browser ID, different session storage. No draft contents may cross tabs.
  const next = await openTab(guests)
  const denied = await during(next, 'start', 403, () => next.goto(shared))
  assert.doesNotMatch(JSON.stringify(denied), /Old private note|First visitor/)
  const fresh = button(next, 'Start fresh')
  await fresh.waitFor()
  assert.equal(await answer(next).count(), 0)
  next.once('dialog', (d) => d.dismiss())
  await fresh.click()
  await fresh.waitFor()
  next.once('dialog', (d) => d.accept())
  const blank = await during(next, 'start', 200, () => fresh.click())
  assert.notEqual(blank.id, draft.id)
  assert.deepEqual(blank.identity, {})
  assert.deepEqual(blank.data, { answers: {}, notes: {} })
  assert.equal(await answer(next).inputValue(), '')
  assert.equal(await person(next).inputValue(), '')
  assert.equal(await next.locator('.sidebar,.topbar').count(), 0)
  await person(next).fill('Next visitor')
  await answer(next).fill('Initial observation')
  assert.equal(await submit(next), blank.id)
  await button(next, 'Edit this response').click()
  assert.equal(await answer(next).inputValue(), 'Initial observation')
  await answer(next).fill('Updated observation')
  assert.equal(await submit(next), blank.id)

  // Reload retains the tab credential, but another new tab cannot edit.
  await during(next, 'start', 409, () => next.reload())
  await button(next, 'Edit my response').click()
  assert.equal(await answer(next).inputValue(), 'Updated observation')
  await next.close()
  const later = await openTab(guests)
  const locked = await during(later, 'start', 409, () => later.goto(shared))
  assert.doesNotMatch(JSON.stringify(locked), /Updated observation|Next visitor/)
  await later.getByText('A response has already been submitted.', { exact: true }).waitFor()
  assert.equal(await button(later, 'Edit my response').count(), 0)
  await later.close()

  const pending = await openTab(guests)
  await pending.goto(paused)
  await saveDraft(pending, 'Awaiting submission')
  await button(pending, 'Review answers').click()
  const owner = await openTab(await browser.newContext())
  await owner.goto(base)
  await owner.locator('[name=identifier]').fill('member')
  await owner.locator('[name=password]').fill('test-password')
  await button(owner, 'Sign in').click()
  await owner.locator('.topbar').waitFor()
  await owner.waitForLoadState('networkidle')
  await owner.getByLabel('Find a Page or Tool', { exact: true }).fill('Forms & Assessments')
  await button(owner, 'Forms & Assessments').first().click()
  await button(owner, 'Collect Responses').first().click()
  const row = owner.locator('.fa-row').filter({ hasText: 'Paused invitation · Waiting' })
  owner.once('dialog', (d) => d.accept())
  await during(owner, 'revoke', 200, () => button(row, 'Revoke').first().click())
  await owner.getByText('Paused invitation · Revoked', { exact: true }).waitFor()
  await during(pending, 'submit', 404, () => button(pending, 'Submit').click())
  await pending.getByRole('alert').filter({ hasText: 'unavailable' }).waitFor()
  assert.equal(await sent(pending).count(), 0)
  await during(pending, 'start', 404, () => pending.reload())
  await pending.getByText('This link is unavailable or has expired.', { exact: true }).waitFor()
  assert.ok(
    requests.every((path) => ['/api/forms/start', '/api/forms/save', '/api/forms/submit'].includes(path)),
  )
  assert.deepEqual(errors, [])
}

;(async () => {
  const browser =
    process.env.FORMS_WEBKIT === '1'
      ? await webkit.launch({ executablePath: webkit.executablePath() })
      : await chromium.launch({ args: ['--no-sandbox'] })
  try {
    await run(browser)
  } finally {
    await browser.close()
  }
})().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
