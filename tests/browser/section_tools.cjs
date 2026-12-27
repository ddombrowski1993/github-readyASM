const {chromium} = require('playwright')
const assert = require('node:assert/strict')

;(async () => {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage({viewport:{width:390,height:850},hasTouch:true})
    const errors = []
    page.setDefaultTimeout(18000)
    page.on('pageerror', e => errors.push(e.message))
    const button = name => page.getByRole('button',{name, exact:true})
    const open = pageName => page.goto('http://127.0.0.1:'+Number(process.argv[2])+'/?page='+encodeURIComponent(pageName)+'&workspace=3')
    async function check(name, expected) {
      await button(name).click({trial:true})
      const [response, file] = await Promise.all([
        page.waitForResponse(r=>r.url().includes('/section-export')),
        page.waitForEvent('download'),
        button(name).press('Enter')
      ])
      assert(response.ok())
      assert.equal(await file.failure(),null)
      assert.match(file.suggestedFilename(),expected)
      assert(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth + 1))
      return response.request().postDataJSON()
    }
    await page.route('https://tile.openstreetmap.org/**', r => r.abort())
    await open('dashboard')
    await page.locator('[name=identifier]').fill('member')
    await page.locator('[name=password]').fill('test-password')
    await button('Sign in').click()
    await page.getByLabel('Month',{exact:true}).fill('2027-01')
    const report = await check('Download PMT monthly progress as Excel',/\.xlsx$/)
    assert.equal(report.filters.views.pmt.month,'2027-01')
    await open('Site Visits')
    await page.getByLabel('Annual tools').selectOption('list')
    await page.getByLabel('Find a visit').fill('Fixture')
    assert(await button('Download Visit history as PDF').isDisabled())
    await button('Search').click()
    const visits = await check('Download Visit history as PDF',/\.pdf$/)
    assert.equal(visits.filters.q,'Fixture')
    await page.setViewportSize({width:820,height:900})
    await open('Landscaping')
    await check('Download Full Report Excel',/\.xlsx$/)
    await page.setViewportSize({width:1440,height:900})
    await open('Areas & Maps')
    await button('All stores overview').click()
    const map = await check('Download All stores overview as PDF',/\.pdf$/)
    assert.equal(map.filters.category,'all')
    assert.deepEqual(errors,[])
  } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode=1 })
