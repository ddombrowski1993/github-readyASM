const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const path = require('node:path')

;(async () => {
  const browser = await chromium.launch()
  try {
    for (const [user, width] of [['member',390], ['manager',1440], ['admin',1280]]) {
      const page = await browser.newPage({ viewport: { width, height: 850 }, isMobile: width < 500, hasTouch: width < 500 })
      const errors = []
      page.on('pageerror', e => errors.push(e.message))
      const label = name => page.getByLabel(name, {exact:true})
      const button = name => page.getByRole('button', {name, exact:true})
      await page.goto('http://127.0.0.1:' + Number(process.argv[2]) + '/?page=Report+generation&workspace=3')
      await page.locator('[name=identifier]').fill(user)
      await page.locator('[name=password]').fill('test-password')
      await button('Sign in').click()
      if (user === 'member') {
        await label('Report type').waitFor()
        assert.equal(await label('Report scope').count(), 0)
      } else {
        await label('Report scope').selectOption('managed')
        await label('Report type').locator('option[value="Manager Roll-Up"]').waitFor({state:'attached'})
      }
      await label('Report template').selectOption('Leadership Weekly Summary')
      const guide = page.getByRole('group',{name:'Report guide'})
      await guide.getByText(/Best for a quick leadership update/).waitFor()
      await guide.getByText(/Suggested date range for Leadership Weekly Summary · This Week/).waitFor()
      await label('Date range').selectOption('Custom Date Range')
      await label('Start').fill('2027-01-01')
      await label('End').fill('2027-01-31')
      let release
      const gate = new Promise(resolve => { release = resolve })
      await page.route('**/reports/preview', async route => { await gate; await route.continue() })
      await button('Generate report').click()
      await button('Working…').waitFor()
      assert.ok(await label('Date range').isDisabled())
      assert.ok(await label('Report type').isDisabled())
      if (user !== 'member') assert.ok(await label('Report scope').isDisabled())
      release()
      await label('Detail table').selectOption('Schedule Detail')
      await page.getByRole('cell', {name:'101', exact:true}).first().waitFor()
      await label('Chart breakdown').selectOption('Schedule By Owner')
      await page.getByText('Groups 1–25 of 26', {exact:true}).waitFor()
      await button('Next groups').click()
      await page.getByText('Groups 26–26 of 26', {exact:true}).waitFor()
      await page.locator('.recharts-bar-rectangle').first().waitFor()
      assert.equal(await label('Detail table').inputValue(), 'Schedule Detail')
      await button('Previous groups').click()
      await page.getByText('Groups 1–25 of 26', {exact:true}).waitFor()
      for (const [name, ext] of [['Download Excel','xlsx'], ['Download PDF','pdf'], ['Download detail CSV','csv']]) {
        const [file, request] = await Promise.all([page.waitForEvent('download'),
          page.waitForRequest(r => r.url().endsWith('/reports/'+ext)), button(name).click()])
        assert.match(request.postDataJSON().revision,/^[a-f0-9]{64}$/)
        await file.saveAs(path.join(process.env.FIELD_PLANNER_REPORT_FIXTURE, user + '.' + ext))
        await page.getByText('Download started for ' + file.suggestedFilename(), {exact:true}).waitFor()
      }
      await label('End').fill('2027-01-30')
      assert.equal(await button('Download Excel').count(), 0)
      assert.deepEqual(errors, [])
      await page.close()
    }
  } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode = 1 })
