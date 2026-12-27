const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const fs = require('node:fs')

;(async () => {
  const browser = await chromium.launch()
  try {
    for (const [user,width] of [['member',390], ['manager',1440], ['admin',1280]]) {
      const page = await browser.newPage({viewport:{width,height:850},isMobile:width<500})
      page.setDefaultTimeout(15000)
      const button = name => page.getByRole('button',{name,exact:true})
      const open = name => page.goto('http://127.0.0.1:' + Number(process.argv[2]) + '/?workspace=3&page=' + encodeURIComponent(name))
      await open('Site Visits')
      await page.locator('[name=identifier]').fill(user)
      await page.locator('[name=password]').fill('test-password')
      await button('Sign in').click()
      await page.getByLabel('Annual tools').selectOption('list')
      async function verify(column, last, download=true) {
        const heading = button('Sort by ' + column)
        await heading.click()
        const table = page.locator('table').filter({has:heading})
        await table.locator('th[aria-sort=ascending]').waitFor()
        await table.locator('tbody tr').first().getByText('Fixture-101',{exact:true}).waitFor()
        await button('Next').click()
        await table.locator('tbody tr').first().getByText('Fixture-126',{exact:true}).waitFor()
        await heading.click()
        await table.locator('th[aria-sort=descending]').waitFor()
        await table.locator('tbody tr').first().getByText('Fixture-' + last,{exact:true}).waitFor()
        if (download) {
          const [file] = await Promise.all([page.waitForEvent('download'),page.getByRole('link',{name:'CSV',exact:true}).click()])
          const csv = fs.readFileSync(await file.path(),'utf8')
          assert.ok(csv.includes('Fixture-' + last) && csv.indexOf('Fixture-' + last) < csv.indexOf('Fixture-101'))
        }
        await heading.click()
        await heading.waitFor()
        assert.equal(await table.locator('th[aria-sort]').count(),0)
      }
      await verify('Comments',131)
      if (user !== 'member') {
        await page.getByLabel('Annual tools').selectOption('managed')
        await verify('Comments',131)
      }
      await open('Follow-Ups')
      await page.getByPlaceholder('Search records…').fill('Fixture-')
      await page.getByText('31 results',{exact:true}).waitFor()
      await verify('Issue',131)
      await open('Deferred Work Orders')
      await verify('Title',162,false)
      await page.close()
    }
  } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode=1 })
