const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const path = require('node:path')

;(async () => {
  const browser = await chromium.launch()
  try {
    for (const [user, width] of [['member',390], ['manager',1440], ['admin',1280]]) {
      const page = await browser.newPage({ viewport: { width, height: 860 }, isMobile: width < 500 })
      const errors = []
      page.on('pageerror', e => errors.push(e.message))
      page.setDefaultTimeout(10000)
      const label = name => page.getByLabel(name, { exact:true })
      const button = name => page.getByRole('button', { name, exact:true })
      await page.goto('http://127.0.0.1:' + Number(process.argv[2]) + '/?page=Carryover+%26+Backlog&workspace=3')
      await page.locator('[name=identifier]').fill(user)
      await page.locator('[name=password]').fill('test-password')
      await button('Sign in').click()
      await button('Review Field Technician').click()
      await page.locator('a[href*="technician=1"]').first().waitFor()
      let release
      const gate = new Promise(resolve => { release = resolve })
      const search = page.waitForRequest(r => r.url().includes('pmt-carryover?') && new URL(r.url()).searchParams.get('q') === '101')
      await page.route('**/pmt-carryover?*', async route => { await gate; await route.continue() }, {times:1})
      await label('Find store or technician…').fill('101')
      await search
      const excel = page.getByRole('link',{name:'Carryover Excel'})
      try { assert.equal(await excel.count(),0) } finally { release() }
      assert.match(await excel.getAttribute('href'),/q=101/)
      for (const [name,extension] of [['Excel','xlsx'],['PDF','pdf']]) {
        const [file] = await Promise.all([page.waitForEvent('download'),
          page.getByRole('link', {name:'Carryover ' + name}).click()])
        await file.saveAs(path.join(process.env.FIELD_PLANNER_ROTATION_DIR, user + '.' + extension))
      }
      const open = async () => {
        await button('Review status and routing priority').click()
        await label('Store and source cycle').selectOption('1')
      }
      await open()
      await label('Review status').selectOption('Resolved / Completed')
      await label('Use as routing priority while open').uncheck()
      await label('Reason or completion reference').fill('Verified by ' + user)
      assert.ok(await button('Save carryover review').isDisabled())
      await label('Confirm carryover change').check()
      await button('Save carryover review').click()
      await page.getByText('Carryover review saved.').waitFor()
      await page.reload()
      await open()
      assert.equal(await label('Review status').inputValue(),'Resolved / Completed')
      assert.ok(!await label('Use as routing priority while open').isChecked())
      await page.getByText(new RegExp('Verified by ' + user)).waitFor()
      if (width < 500) await button('Open navigation').click()
      await button('Undo last change').click()
      await page.getByText('Review imported PMT carryover',{exact:true}).waitFor()
      await label('Type UNDO to confirm').fill('UNDO')
      await button('Run undo').click()
      await page.getByText(/Restored the reviewed workspace/).waitFor()
      await page.reload()
      await open()
      assert.equal(await label('Review status').inputValue(),'Open Carryover')
      assert.ok(await label('Use as routing priority while open').isChecked())
      assert.deepEqual(errors,[])
      await page.close()
    }
  } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode = 1 })
