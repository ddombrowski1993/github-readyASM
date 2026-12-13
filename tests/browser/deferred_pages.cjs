const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const fs = require('node:fs')

;(async () => {
  const browser = await chromium.launch()
  try {
    for (const [user, width] of [['member', 390], ['manager', 1440], ['admin', 1280]]) {
      const page = await browser.newPage({ viewport: { width, height: 850 }, isMobile: width < 500 })
      page.setDefaultTimeout(12000)
      await page.goto('http://127.0.0.1:' + Number(process.argv[2]) + '/?page=Deferred%20Work%20Orders&workspace=3')
      await page.locator('[name=identifier]').fill(user)
      await page.locator('[name=password]').fill('test-password')
      const button = name => page.getByRole('button', { name, exact: true })
      await button('Sign in').click()
      for (const [name, target] of [['Available work', 'Order-28'], ['Completed work', 'Order-56'], ['Reports', 'Order-56']]) {
        await button(name).click()
        const search = page.getByLabel('Search deferred work…')
        const panel = page.locator('section.panel').filter({ has: search }).last()
        const jump = panel.getByRole('spinbutton', { name: 'Page' })
        await jump.fill(name === 'Reports' ? '3' : '2')
        await panel.getByRole('button', { name: 'Go to page' }).click()
        await panel.getByText(target, { exact: true }).waitFor()
        await search.fill(target)
        await panel.getByText('1 results', { exact: true }).waitFor()
        await panel.getByText(target, { exact: true }).waitFor()
        if (name === 'Reports') {
          const [csv] = await Promise.all([page.waitForEvent('download'), panel.getByRole('link', { name: 'CSV' }).click()])
          const rows = fs.readFileSync(await csv.path(), 'utf8').trim().split(/\r?\n/)
          assert.equal(rows.length, 2)
          assert.ok(rows[1].includes(target))
        }
        await panel.getByRole('button', { name: 'Clear search' }).click()
        await panel.getByText('Order-' + (name === 'Completed work' ? 29 : 1), { exact: true }).waitFor()
      }
      await page.close()
    }
  } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode = 1 })
