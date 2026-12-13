const {chromium} = require('playwright')
const assert = require('node:assert/strict')
;(async () => {
  const browser = await chromium.launch()
  try {
    for (const [user,width,stop] of [['member',390,1],['manager',1440,2],['admin',1280,3]]) {
      const page = await browser.newPage({viewport:{width,height:860},isMobile:width<500})
      page.setDefaultTimeout(10000)
      const button = name => page.getByRole('button',{name,exact:true})
      await page.goto('http://127.0.0.1:'+Number(process.argv[2])+'/?page=View+Schedule&workspace=3')
      await page.locator('[name=identifier]').fill(user)
      await page.locator('[name=password]').fill('test-password')
      await button('Sign in').click()
      for (const group of ['bet','calibration']) {
        await page.getByLabel('Schedule group',{exact:true}).selectOption(group)
        await page.getByText(/^Review past .* stops$/).click()
        await button('Check past stops').click()
        const check = page.getByLabel('Complete stop '+stop+' at 101')
        await check.check()
        assert.ok(await button('Complete selected stops').isDisabled())
        await page.getByLabel('I verified the selected work was completed').check()
        await button('Complete selected stops').click()
        await page.getByText('1 stop marked completed.').waitFor()
        await button('Check past stops').click()
        await button('Previous stops').waitFor()
        assert.equal(await check.count(),0)
      }
      await page.close()
    }
  } finally { await browser.close() }
})().catch(e=>{console.error(e);process.exitCode=1})
