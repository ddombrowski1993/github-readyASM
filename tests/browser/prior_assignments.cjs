const {chromium} = require('playwright')
const assert = require('node:assert/strict')
;(async () => {
  const browser = await chromium.launch()
  try {
    for (const [user,width] of [['member',390],['manager',1440],['admin',1280]]) {
      const page = await browser.newPage({viewport:{width,height:850},isMobile:width<500,hasTouch:width<500})
      page.setDefaultTimeout(10000)
      const button = name => page.getByRole('button',{name,exact:true})
      await page.goto('http://127.0.0.1:'+Number(process.argv[2])+'/?page=Site+Visits&workspace=3')
      await page.locator('[name=identifier]').fill(user)
      await page.locator('[name=password]').fill('test-password')
      await button('Sign in').click()
      if (width < 500) await button('Open navigation').click()
      await button('Undo last change').click()
      await page.getByText('1 changed',{exact:true}).waitFor()
      assert.equal(await button('Run undo').count(),0)
      const [download] = await Promise.all([page.waitForEvent('download'),page.getByText('Download all PMT comparisons · Excel').click()])
      assert.equal(download.suggestedFilename(),'prior_assignments_1.xlsx')
      assert.equal(await download.failure(),null)
      await button('Close review').click()
      await page.close()
    }
  } finally { await browser.close() }
})().catch(error => {console.error(error); process.exitCode=1})
