const {chromium} = require('playwright')
const assert = require('node:assert/strict')

;(async () => {
  const browser = await chromium.launch()
  try {
    for (const [user, width] of [['member',390], ['manager',1440], ['admin',1280]]) {
      const page = await browser.newPage({viewport:{width,height:850}, isMobile:width<500})
      page.setDefaultTimeout(15000)
      await page.route('https://tile.openstreetmap.org/**', route => route.abort())
      await page.goto('http://127.0.0.1:' + Number(process.argv[2]) + '/?page=Areas+%26+Maps&workspace=3')
      await page.locator('[name=identifier]').fill(user)
      await page.locator('[name=password]').fill('test-password')
      await page.getByRole('button',{name:'Sign in'}).click()
      await require('./open_tools.cjs')(page,'Advanced territory tools')
      const history = page.getByRole('button',{name:'Territory and assignment history',exact:true})
      await history.click()
      const area = page.getByRole('region',{name:'Map audit history'})
      await area.getByText('105 results').waitFor()
      await area.getByRole('spinbutton',{name:'Page'}).fill('5')
      await area.getByRole('button',{name:'Go to page'}).click()
      await area.getByText('Boundary 1',{exact:true}).waitFor()
      await area.getByPlaceholder('Search map actions and details…').fill('review')
      await area.getByText('4 results').waitFor()
      await area.getByText('Review old transfer').waitFor()
      assert.equal(await area.getByText('Review private settings').count(),0)
      await area.getByRole('button',{name:'Clear search'}).click()
      await area.getByText('105 results').waitFor()
      await history.click()
      await area.waitFor({state:'detached'})
      await page.close()
    }
  } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode=1 })
