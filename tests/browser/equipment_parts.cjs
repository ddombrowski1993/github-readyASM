// Run through test_equipment_browser_parts with a one-row-per-file test limit.
const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const path = require('node:path')
const port = Number(process.argv[2])
assert(Number.isInteger(port) && port > 0 && port <= 65535)

;(async () => {
  const browser = await chromium.launch({ args: ['--no-sandbox'] })
  try {
    const page = await browser.newPage({ viewport: { width: 390, height: 850 }, isMobile: true, hasTouch: true })
    const button = name => page.getByRole('button', { name, exact: true })
    const label = name => page.getByLabel(name, { exact: true })
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    await page.goto('http://127.0.0.1:' + port + '/?page=equipment&workspace=3')
    await page.locator('[name=identifier]').fill('member')
    await page.locator('[name=password]').fill('test-password')
    await button('Sign in').click()
    async function check(title, count) {
      for (const [type, extension] of [['Excel', 'xlsx'], ['PDF', 'pdf']]) {
        const summary = page.getByText('Download ' + title + ' ' + type + ' · ' + count + ' parts', { exact: true })
        await summary.click()
        const links = summary.locator('..').getByRole('link')
        assert.equal(await links.count(), count)
        if (type === 'Excel') {
          const url = new URL(await links.first().getAttribute('href'), page.url())
          url.searchParams.set('review', 'outdated')
          assert.equal((await page.request.get(url.href)).status(), 409)
          url.pathname = url.pathname.replace('/3/', '/4/')
          assert.equal((await page.request.get(url.href)).status(), 403)
        }
        for (let part = 1; part <= count; part++) {
          const [download] = await Promise.all([page.waitForEvent('download'), links.nth(part - 1).click()])
          assert.ok(download.suggestedFilename().endsWith('-part-' + part + '.' + extension))
          await download.saveAs(path.join(process.env.FIELD_PLANNER_REPORT_FIXTURE, title + '-' + part + '.' + extension))
        }
      }
    }
    await page.getByText('Find a store in Equipment Reporting', { exact: true }).click()
    await label('Equipment store number').fill('101')
    await button('Find equipment store').click()
    await page.getByText('Download Store Excel · 2 parts',{exact:true}).waitFor()
    await label('Equipment store number').fill('102')
    await page.getByText(/Search for the new store number/).waitFor()
    assert.equal(await page.getByText(/Download Store Excel/).count(),0)
    await label('Equipment store number').fill('101')
    await label('Store work order status').selectOption('open')
    const single = page.getByRole('link',{name:'Download Store Excel',exact:true})
    assert.match(await single.getAttribute('href'),/review=[a-f0-9]{64}/)
    await label('Store work order status').selectOption('all')
    await check('Store', 2)
    await button('Outstanding equipment').click()
    await check('Outstanding Equipment', 3)
    await button('Generate reports').click()
    await label('Equipment report template').selectOption('Custom Report')
    await page.getByLabel('Report sections').selectOption('All Work Orders')
    await button('Preview equipment report').click()
    await check('equipment', 2)
    assert.deepEqual(errors, [])
  } finally {
    await browser.close()
  }
})().catch(error => { console.error(error); process.exitCode = 1 })
