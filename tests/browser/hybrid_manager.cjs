const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const origin = 'http://127.0.0.1:' + Number(process.argv[2])

async function compare(browser, user) {
  const page = await browser.newPage()
  page.setDefaultTimeout(20000)
  await page.route('**/*', route => route.request().url().startsWith(origin + '/') ? route.continue() : route.abort())
  const manager = page.getByLabel('Reporting manager', {exact:true})
  await page.goto(origin + '/?page=Manager+tools&workspace=3')
  await page.locator('[name=identifier]').fill(user)
  await page.locator('[name=password]').fill('test-password')
  await page.getByRole('button',{name:'Sign in',exact:true}).click()
  await manager.waitFor()
  if (user==='admin') {
    await manager.selectOption('2')
    await page.waitForURL(/manager=2/)
    await page.reload()
    assert.equal(await manager.inputValue(),'2')
  }
  await page.locator('a[href*="fp_page=Manager+tools"]').last().click()
  await page.getByText('Managed Area Breakdown',{exact:true}).first().waitFor()
  const stores = page.locator('[data-testid="stMetric"]').filter({hasText:'Active Stores'}).first()
  assert.equal(await stores.locator('[data-testid="stMetricValue"]').innerText(),'1')
  assert.equal(await page.locator('[data-testid="stException"]').count(),0)
  const back=page.getByRole('link',{name:'← Return to React Manager tools'})
  await back.click()
  assert.equal(await manager.inputValue(),user==='admin'?'2':'')
  assert.equal(await page.getByLabel('Workspace',{exact:true}).inputValue(),'3')
  assert.equal(await page.getByRole('button',{name:'Open area',exact:true}).count(),1)
  await page.close()
}
;(async()=>{
  const browser = await chromium.launch()
  try {
    for (const user of ['manager','admin']) await compare(browser,user)
  } finally { await browser.close() }
})().catch(error=>{console.error(error);process.exitCode=1})
