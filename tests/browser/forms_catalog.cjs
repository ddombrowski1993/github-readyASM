// Run only with the disposable API fixture and a separate browser context per account.
const { chromium, webkit } = require('playwright')
const assert = require('node:assert/strict')
const root = 'http://127.0.0.1:' + Number(process.argv[2])
const errors = []
const button = (scope, name) => scope.getByRole('button', { name, exact: true })
const click = (scope, name) => button(scope, name).click()
const card = (p, name = 'Team check') => p.locator('.fa-item').filter({ hasText: name })
const walk = 'Regional floor walk'
const tab = (p, name) => click(p.getByRole('navigation', { name: 'Organization library' }), name)
const label = (p, name) => p.getByLabel(name, { exact: true })
const text = (p, value) => p.getByText(value, { exact: true }).first().waitFor()

async function login(browser, user, width) {
  const p = await browser.newPage({ viewport: { width: 1440, height: width < 600 ? 940 : 1060 } })
  p.setDefaultTimeout(25000)
  p.on('pageerror', (error) => errors.push(error.message))
  p.on('dialog', (dialog) => dialog.accept())
  p.on('response', (r) => {
    if (r.status() >= 400 && r.url().includes('/forms/'))
      console.log('forms', r.url().split('/').at(-1), r.status())
  })
  await p.route('**/*', (route) =>
    new URL(route.request().url()).origin === root ? route.continue() : route.abort(),
  )
  await p.goto(root)
  await p.locator('[name=identifier]').fill(user)
  await p.locator('[name=password]').fill('test-password')
  await click(p, 'Sign in')
  await p.locator('.topbar').waitFor()
  // Allow workspace setup and the dashboard notice to settle before navigating away.
  await p.waitForLoadState('networkidle')
  await label(p, 'Find a Page or Tool').fill('Forms & Assessments')
  await button(p, 'Forms & Assessments').first().click()
  await button(p, 'My Forms').waitFor()
  await p.setViewportSize({ width, height: width < 600 ? 940 : 1060 })
  return p
}

async function checkpoint(p, name) {
  await p.evaluate(() => document.fonts.ready)
  assert.equal(await p.evaluate(() => document.documentElement.scrollWidth === innerWidth), true, name)
  if (process.env.FORMS_SHOTS) {
    await p.screenshot({ path: process.env.FORMS_SHOTS + '/' + name + '.png', animations: 'disabled' })
  }
}

async function commit(p, action, trigger) {
  const [ack] = await Promise.all([p.waitForResponse(root + '/api/forms/' + action), trigger()])
  assert.equal(ack.status(), 200, action)
}

async function rename(p, title) {
  const input = p.getByLabel('Form title', { exact: true })
  assert.match(await input.inputValue(), /Team check/)
  await commit(p, 'draft', () => input.fill(title))
  await p
    .locator('.fa-status')
    .filter({ hasText: /^Saved$/ })
    .waitFor()
}

async function openSharing(p, name) {
  await click(card(p, name), 'Edit')
  await click(p, 'Assign & Share')
  await button(p, 'Submit for Official Approval').waitFor()
}

async function nominate(p, regional) {
  await click(p, 'Submit for Official Approval')
  if (regional) {
    await click(p, 'Share a live form')
    await p.getByRole('combobox', { name: /Approval scope/ }).selectOption('2')
  }
  await label(p, 'Purpose').fill(regional ? 'Plan a floor walk' : 'Collect team feedback')
  await label(p, 'Intended audience').fill(regional ? 'Area service managers' : 'Field managers')
  await label(p, 'Expected benefit').fill('Identify issues early')
  await label(p, 'Proposed results visibility').fill('Owner and designated reviewers')
  if (regional) {
    await button(p, 'Send for review').evaluate((el) => el.closest('.fc').scrollIntoView({ block: 'center' }))
    await checkpoint(p, 'regional-request')
  }
  await commit(p, 'listing', () => click(p, 'Send for review'))
  await text(p, 'Submitted for approval.')
}

async function run(browser) {
  const owner = await login(browser, 'member', 1366)
  await card(owner)
    .getByText(/1 response$/)
    .waitFor()
  await openSharing(owner)
  await click(owner, 'Share to library')
  assert.equal(await button(owner, 'Share as a template').getAttribute('aria-pressed'), 'true')
  const [confirmation] = await Promise.all([
    owner.waitForEvent('dialog'),
    commit(owner, 'listing', () => click(owner, 'Share version 1')),
  ])
  assert.equal(confirmation.type(), 'confirm')
  await text(owner, 'Shared in the library.')
  await nominate(owner, false)
  await click(owner, 'Forms')
  await openSharing(owner, walk)
  await nominate(owner, true)
  await owner.close()

  const peer = await login(browser, 'outside', 390)
  await click(peer, 'Shared With Me')
  assert.equal(await card(peer).count(), 0)
  await click(peer, 'Official Forms')
  await tab(peer, 'Shared Forms Library')
  await button(card(peer), 'Use a copy').waitFor()
  assert.equal(
    await peer
      .locator('.fa')
      .getByText(/\d+ responses?$/)
      .count(),
    0,
  )
  assert.equal(await button(card(peer), 'Results').count(), 0)
  assert.equal(await button(peer, 'Approval queue').count(), 0)
  assert.equal(await button(peer, 'Editing access').count(), 0)
  await commit(peer, 'favorite', () => click(peer, 'Add to favorites · Team check'))
  await button(peer, 'Remove from favorites · Team check').waitFor()
  await label(peer, 'Sort forms').selectOption('favorites')
  await label(peer, 'Search the library').fill('No match')
  await text(peer, 'No matching forms')
  await label(peer, 'Search the library').fill('Team')
  await button(peer, 'Remove from favorites · Team check').waitFor()
  await label(peer, 'Search the library').blur()
  await checkpoint(peer, 'folder')
  await peer.setViewportSize({ width: 320, height: 920 })
  await peer.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  await card(peer).evaluate((el) => el.scrollIntoView({ block: 'end' }))
  await checkpoint(peer, 'folder-compact-dark')
  await click(card(peer), 'Preview')
  await peer.locator('.fr-run').getByText('Item 0', { exact: true }).waitFor()
  await click(peer, 'Use a copy')
  await rename(peer, 'Local check')
  await peer.close()

  // A manager needs a named delegation to handle an organization request.
  const delegate = await login(browser, 'admin', 1366)
  await click(delegate, 'Official Forms')
  await tab(delegate, 'Approval queue')
  await button(card(delegate), 'Editing access').waitFor()
  await checkpoint(delegate, 'pending')
  await click(card(delegate), 'Editing access')
  await label(delegate, 'Find editors').fill('manager')
  await click(delegate, 'Individual permissions for manager Sample')
  await delegate.getByRole('checkbox', { name: 'Approve organization requests' }).check()
  await commit(delegate, 'edit-policy', () => click(delegate, 'Save editing access'))
  await text(delegate, 'Editing access saved.')
  await click(card(delegate, walk), 'Editing access')
  await label(delegate, 'Find editors').fill('manager')
  await click(delegate, 'Individual permissions for manager Sample')
  await delegate.getByRole('checkbox', { name: 'Change settings' }).check()
  await commit(delegate, 'edit-policy', () => click(delegate, 'Save editing access'))
  await text(delegate, 'Editing access saved.')
  await delegate.close()

  const reviewer = await login(browser, 'manager', 1280)
  await click(reviewer, 'Official Forms')
  await tab(reviewer, 'Approval queue')
  await click(card(reviewer), 'Review')
  assert.ok(await button(reviewer, 'Request changes').isDisabled())
  await reviewer.locator('summary').filter({ hasText: 'All questions' }).click()
  await text(reviewer, 'Item 4')
  await reviewer.locator('summary').filter({ hasText: 'All questions' }).click()
  await button(reviewer, 'Approve for organization').scrollIntoViewIfNeeded()
  await checkpoint(reviewer, 'approval')
  await commit(reviewer, 'listing', () => click(reviewer, 'Approve for organization'))
  await text(reviewer, 'Added to Official Forms.')
  await click(card(reviewer, walk), 'Review')
  await commit(reviewer, 'listing', () => click(reviewer, 'Approve for region'))
  await text(reviewer, 'Added to Official Forms.')
  await tab(reviewer, 'Approved collection')
  await button(card(reviewer, walk), 'Respond').waitFor()
  await checkpoint(reviewer, 'official')
  await click(card(reviewer, walk), 'Respond')
  const answers = reviewer.getByPlaceholder('Your answer')
  for (let i = 0; i < 5; i++) await answers.nth(i).fill('Observation ' + (i + 1))
  await click(reviewer, 'Review answers')
  await click(reviewer, 'Submit')
  await text(reviewer, 'Response submitted')
  await reviewer.close()

  const admin = await login(browser, 'admin', 1366)
  await click(admin, 'Official Forms')
  await click(card(admin), 'Editing access')
  await admin.getByRole('checkbox', { name: /Lock editing/ }).check()
  await label(admin, 'Find editors').fill('manager')
  await admin.getByRole('checkbox', { name: /manager Sample/i }).check()
  await button(admin, 'Save editing access').scrollIntoViewIfNeeded()
  await admin.evaluate(() => window.scrollTo(0, 0))
  await checkpoint(admin, 'editing-access')
  await commit(admin, 'edit-policy', () => click(admin, 'Save editing access'))
  await text(admin, 'Editing access saved.')
  await tab(admin, 'Editing policies')
  await click(card(admin, walk), 'Editing access')
  await admin.getByText('Transfer ownership', { exact: true }).click()
  await admin.getByRole('combobox', { name: /New owner/ }).selectOption('1')
  assert.ok(await button(admin, 'Confirm transfer').isDisabled())
  await admin.getByRole('checkbox', { name: /authorized to see individual results/ }).check()
  await button(admin, 'Confirm transfer').scrollIntoViewIfNeeded()
  await checkpoint(admin, 'transfer')
  await commit(admin, 'ownership', () => click(admin, 'Confirm transfer'))
  await text(admin, 'Ownership transferred.')
  await admin.close()

  const locked = await login(browser, 'member', 820)
  await button(card(locked), 'Results').waitFor()
  assert.equal(await button(card(locked), 'Edit').count(), 0)
  await locked.close()

  const editor = await login(browser, 'manager', 1280)
  await click(editor, 'Shared With Me')
  await click(card(editor), 'Edit')
  await rename(editor, 'Team check · Next edition')
  assert.equal(await button(editor, 'Results').count(), 0)
  await editor.close()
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
