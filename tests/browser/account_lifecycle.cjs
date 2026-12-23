// Use only with the disposable React PostgreSQL fixture, with profile and recovery columns enabled.
const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const { randomUUID } = require('node:crypto')
const port = Number(process.argv[2])
assert(Number.isInteger(port) && port > 0 && port <= 65535)
const origin = 'http://127.0.0.1:' + port

async function exercise(browser, width) {
  const page = await browser.newPage({ viewport: { width, height: 850 }, isMobile: width < 500, hasTouch: width < 500 })
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  page.setDefaultTimeout(15000)
  const checkWidth = async () => assert(await page.evaluate(() => document.documentElement.scrollWidth) <= width + 1)
  const button = name => page.getByRole('button', { name, exact: true })
  const field = name => page.locator('[name="' + name + '"]')
  const fill = async values => {
    for (const [key, value] of Object.entries(values)) await field(key).fill(value)
  }
  const logout = async () => {
    await button('Account menu').click()
    await button('Sign out').click()
    await button('Sign in').waitFor()
    assert.equal(new URL(page.url()).search, '')
    assert.equal((await page.request.get(origin + '/api/session')).status(), 401)
  }
  const email = 'account' + width + '@example.test'
  const username = 'fixture' + width
  const password = randomUUID()
  const answer = randomUUID()
  await page.goto(origin + '/?page=Admin+controls&workspace=3')
  await button('Create an account').click()
  await fill({ first_name: 'New', last_name: 'Account', position_title: 'Operations', s_number: 'S' + width,
    street_address: '1 Main', city: 'Dayton', state: 'OH', zip_code: '45402', email, username,
    password, confirmation: password, secret_answer: answer })
  const [question] = await field('secret_question').selectOption({ index: 1 })
  await checkWidth()
  await button('Create account').click()
  await button('Account menu').waitFor()
  const session = await (await page.request.get(origin + '/api/session')).json()
  assert.equal(session.user.role, 'User')
  assert.deepEqual(session.workspaces.map(row => row.id), [String(session.user.id)])
  assert.equal((await page.request.get(origin + '/api/workspaces/3/profile')).status(), 403)
  assert.equal((await page.request.get(origin + '/api/admin/accounts')).status(), 403)
  await button('Account menu').click()
  await button('My own profile').click()
  const legacy = await page.getByRole('link', { name: 'View Legacy Interface' }).getAttribute('href')
  const link = new URL(legacy, origin)
  assert.equal(link.pathname, '/legacy/My_Profile')
  assert.equal(link.searchParams.get('fp_workspace'), String(session.user.id))
  await field('city').fill('Columbus')
  await button('− Collapse profile form').click()
  await button('+ Show profile form').click()
  assert.equal(await field('city').inputValue(),'Columbus')
  page.once('dialog',d=>d.dismiss())
  await button('Cancel profile changes').click()
  assert.equal(await field('city').inputValue(),'Columbus')
  await button('Save profile').click()
  await page.getByText('Profile updated.').waitFor()
  await page.reload()
  await field('city').waitFor()
  assert.equal(await field('city').inputValue(), 'Columbus')
  assert(await page.getByLabel('Username', { exact: true }).evaluate(input => input.readOnly))
  await logout()
  await button('Recover an account').click()
  const replacement = randomUUID()
  await fill({ identifier: email, question, answer, password: replacement, confirmation: replacement })
  await checkWidth()
  await button('Reset password').click()
  await button('Sign in').waitFor()
  await fill({ identifier: username, password: replacement })
  await button('Sign in').click()
  await button('Account menu').waitFor()
  assert.equal((await (await page.request.get(origin + '/api/session')).json()).user.id, session.user.id)
  await logout()
  assert.deepEqual(errors, [])
  await page.close()
  console.log('Account lifecycle passed', width)
}

async function switchOwner(browser, width) {
  const p = await browser.newPage({viewport:{width,height:850}})
  const button = name => p.getByRole('button',{name,exact:true})
  const city = p.locator('input[name=city]')
  const username = p.getByLabel('Username',{exact:true})
  await p.goto(origin+'/?workspace=3&page=My+profile')
  await p.locator('[name=identifier]').fill('admin')
  await p.locator('[name=password]').fill('test-password')
  await button('Sign in').click()
  await p.getByRole('heading',{name:'Workspace profile',exact:true}).waitFor()
  assert.equal(await username.inputValue(),'member')
  await city.fill('Pending')
  for (const accept of [false,true]) {
    await button('Account menu').click()
    const warnings = []
    p.once('dialog', async dialog => {
      warnings.push(dialog.message())
      await (accept ? dialog.accept() : dialog.dismiss())
    })
    await button('My own profile').click()
    assert.equal(warnings.length,1)
    assert.match(warnings[0],/Discard unsaved/)
    if (!accept) {
      assert.equal(await city.inputValue(),'Pending')
      assert.equal(await username.inputValue(),'member')
    }
  }
  await p.getByRole('heading',{name:'My profile',exact:true}).waitFor()
  assert.equal(await username.inputValue(),'admin')
  await p.goBack()
  await p.getByRole('heading',{name:'Workspace profile',exact:true}).waitFor()
  assert.equal(await username.inputValue(),'member')
  assert.notEqual(await city.inputValue(),'Pending')
  await p.close()
}

async function run() {
  const browser = await chromium.launch()
  try {
    for (const width of [390, 1280]) {
      await exercise(browser, width)
      await switchOwner(browser, width)
    }
  } finally {
    await browser.close()
  }
}
run().catch(error => { console.error(error.message.split('\n').slice(0,12).join('\n')); process.exitCode = 1 })
