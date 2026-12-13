const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const origin = 'http://127.0.0.1:' + Number(process.argv[2])
async function exercise(browser, user) {
  const page = await browser.newPage()
  page.setDefaultTimeout(25000)
  await page.route('**/*', route => route.request().url().startsWith(origin + '/') ? route.continue() : route.abort())
  const pageName = 'PMT Monthly Scheduler'
  const label = name => page.getByLabel(name, {exact: true})
  await page.goto(origin + '/?page=PMT+Monthly+Scheduler&workspace=3&run=1')
  await page.locator('[name=identifier]').fill(user)
  await page.locator('[name=password]').fill('test-password')
  await page.getByRole('button', {name:'Sign in',exact:true}).click()
  await label('Published PMT plan').waitFor()
  assert.equal(await label('Published PMT plan').inputValue(), '1')
  const legacy = page.locator('a[href*="fp_run=1"]').last()
  const stream = page.waitForEvent('websocket', socket => socket.url().includes('/legacy/_stcore/stream'))
  await legacy.click()
  await stream
  const back = page.getByRole('link',{name:'← Return to React ' + pageName})
  await back.waitFor({state:'attached'})
  const plan = page.locator('[data-testid=stSelectbox]').filter({hasText:'Schedule plan'}).first()
  await plan.waitFor()
  const input = plan.locator('input').first()
  await input.waitFor()
  assert.match([await plan.innerText(), await input.inputValue(), await input.getAttribute('aria-valuetext'),
    await input.getAttribute('aria-label'),await plan.locator('[title]').evaluateAll(nodes => nodes.map(n=>n.title).join())].join(' '),
    /#1 - January cycle/)
  const url = new URL(await back.getAttribute('href'),origin)
  assert.equal(url.origin,origin)
  assert.equal(url.searchParams.get('workspace'),'3')
  assert.equal(url.searchParams.get('run'),'1')
  await back.click()
  await label('Published PMT plan').waitFor()
  assert.equal(await label('Workspace').inputValue(), '3')
  assert.equal(await label('Published PMT plan').inputValue(),'1')
  await page.getByRole('button',{name:'Reconcile assignments',exact:true}).click()
  await page.getByRole('button',{name:'Download reconciliation workbook'}).waitFor()
  await legacy.click()
  const scope = page.locator('[data-testid=stSelectbox]').filter({hasText:'Schedule run scope'}).first()
  await scope.waitFor()
  const selected = scope.locator('input').first()
  await selected.waitFor()
  assert.match([await scope.innerText(), await selected.inputValue(), await selected.getAttribute('aria-valuetext'),
    await selected.getAttribute('aria-label'),await scope.locator('[title]').evaluateAll(nodes => nodes.map(n=>n.title).join())].join(' '),
    /#1 - January cycle/)
  await page.getByRole('link',{name:'← Return to React Schedule reconciliation'}).click()
  await page.getByRole('button',{name:'Download reconciliation workbook'}).waitFor()
  assert.equal(await label('Workspace').inputValue(), '3')
  assert.equal(await label('Published schedule').inputValue(),'1')
  await page.close()
}
;(async()=>{
  const browser = await chromium.launch()
  try {
    for (const user of ['member','manager','admin']) await exercise(browser,user)
  } finally { await browser.close() }
})().catch(error=>{console.error(error);process.exitCode=1})
