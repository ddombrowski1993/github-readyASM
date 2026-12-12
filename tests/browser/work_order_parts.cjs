// Exercise both sides of the production workbook size boundary in the disposable test schema.
const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const path = require('node:path')
const port = Number(process.argv[2])
assert(Number.isInteger(port) && port > 0 && port <= 65535)

;(async () => {
  const browser = await chromium.launch({ args: ['--no-sandbox'] })
  try {
    const page = await browser.newPage()
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    await page.goto('http://127.0.0.1:' + port + '/?page=Work+Order+Analytics&workspace=3')
    await page.locator('[name=identifier]').fill('manager')
    await page.locator('[name=password]').fill('test-password')
    await page.getByRole('button', { name: 'Sign in', exact: true }).click()
    await page.getByText('Export filtered Excel detail · 2 Excel files').click()
    for (const index of [1, 2]) {
      const [result] = await Promise.all([
        page.waitForEvent('download', { timeout: 180000 }),
        page.getByRole('link', { name: new RegExp('^Part ' + index + ' ·') }).click({ timeout: 180000 })
      ])
      assert.equal(result.suggestedFilename(), 'pm_work_order_filtered_detail_part_' + index + '.xlsx')
      await result.saveAs(path.join(process.env.FIELD_PLANNER_ORDER_FIXTURE, 'part-' + index + '.xlsx'))
    }
    assert.deepEqual(errors, [])
  } finally {
    await browser.close()
  }
})().catch(error => { console.error(error); process.exitCode = 1 })
