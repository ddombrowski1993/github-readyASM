const {chromium} = require('playwright')
const assert = require('node:assert/strict')
const origin = 'http://127.0.0.1:' + Number(process.argv[2])
;(async () => {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage()
    const sources = []
    let release
    const hold = new Promise(resolve => { release = resolve })
    const path = '/api/workspaces/3/equipment/1'
    page.on('request',request => {
      const url = new URL(request.url())
      if (url.pathname === path) sources.push(url.searchParams.get('source'))
    })
    await page.route('**/equipment/1/sources?*',async route => {
      const response = await route.fetch()
      await hold
      await route.fulfill({response})
    },{times:1})
    await page.goto(origin+'/?page=equipment&workspace=3')
    await page.locator('[name=identifier]').fill('admin')
    await page.locator('[name=password]').fill('test-password')
    const start = Date.now()
    const catalog = page.waitForRequest(request=>new URL(request.url()).pathname === path+'/sources')
    await page.getByRole('button',{name:'Sign in'}).click()
    await catalog
    await page.getByText('Reporting scope',{exact:true}).waitFor()
    release()
    const order = page.getByText('WO-open',{exact:true})
    await order.waitFor()
    console.log('Initial equipment requests',sources,'sign-in to order ms',Date.now()-start)
    await page.getByRole('button',{name:'Jump to results'}).click()
    await page.locator('#equipment-results:focus .stats').waitFor()
    assert.deepEqual(sources,['1'])
    await page.route('**/equipment/1/sources?*',route=>route.fulfill({status:409,json:{
      error:'Schedule choices are unavailable. Workbook totals are still available.'
    }}))
    await page.reload()
    await page.getByText(/Schedule choices are unavailable/).waitFor()
    await order.waitFor()
    assert.deepEqual(sources,['1','none'])
  } finally { await browser.close() }
})().catch(error=>{console.error(error);process.exitCode=1})
