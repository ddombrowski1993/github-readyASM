const {chromium} = require('playwright')
const assert = require('node:assert/strict')
;(async () => {
  const browser = await chromium.launch()
  try {
    for (const [user, width] of [['member',390],['manager',1440],['admin',1280]]) {
      const page = await browser.newPage({viewport:{width,height:850},isMobile:width<500,hasTouch:width<500})
      const errors = []
      page.on('pageerror', e => errors.push(e.message))
      page.setDefaultTimeout(10000)
      const button = name => page.getByRole('button',{name,exact:true})
      const planned = page.getByLabel('Planned visit',{exact:true})
      async function reverse(name) {
        if (width < 500) await button('Open navigation').click()
        await button('Undo last change').click()
        await page.getByRole('heading',{name,exact:true}).waitFor()
        await page.getByLabel('Type UNDO to confirm').fill('UNDO')
        await button('Run undo').click()
        await page.getByText(/Restored the reviewed workspace/).waitFor()
        await page.reload()
        await button('Complete visit').click()
        await planned.waitFor()
      }
      await page.goto('http://127.0.0.1:'+Number(process.argv[2])+'/?page=Site+Visits&workspace=3')
      await page.locator('[name=identifier]').fill(user)
      await page.locator('[name=password]').fill('test-password')
      await button('Sign in').click()
      await button('Plan visits').click()
      await button('Create visit plan').click()
      await page.getByText(/Planned 1 site visit/).waitFor()
      await button('Complete visit').click()
      await planned.selectOption({index:1})
      await page.locator('select[name=status]').selectOption('Completed')
      await button('Save site visit').click()
      await page.getByText('Site visit saved.').waitFor()
      await reverse('Save site visit')
      assert.equal(await planned.locator('option').count(),2)
      await reverse('Create site visit plan')
      assert.equal(await planned.locator('option').count(),1)
      assert.deepEqual(errors,[])
      await page.close()
    }
  } finally { await browser.close() }
})().catch(error => {console.error(error);process.exitCode=1})
