const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const path = require('node:path')
const origin = 'http://127.0.0.1:' + Number(process.argv[2])
const saving = process.env.FIELD_PLANNER_MAPPING_PHASE === 'save'

;(async () => {
  const browser = await chromium.launch()
  try {
    const p = await browser.newPage({ viewport: { width: saving ? 1440 : 390, height: 850 } })
    const button = name => p.getByRole('button', { name, exact: true })
    const label = name => p.getByLabel(name, { exact: true })
    const errors = []
    p.on('pageerror', error => errors.push(error.message))
    await p.route('**/*', route => route.request().url().startsWith(origin + '/') ? route.continue() : route.abort())
    for (const [kind, field, original, replacement] of [
      ['Employee', 'Full name', 'Employee Name', 'Roster label'],
      ['Store', 'Store number', 'Store Number', 'Location reference'],
    ]) {
      await p.goto(origin + '/?page=' + kind + 's&workspace=3')
      if (kind === 'Employee') {
        await p.locator('[name=identifier]').fill(saving ? 'member' : 'manager')
        await p.locator('[name=password]').fill('test-password')
        await button('Sign in').click()
      }
      await button('Review ' + kind.toLowerCase() + ' workbook').click()
      await label(kind + ' workbook').setInputFiles(path.join(process.env.FIELD_PLANNER_MAPPING_FILES, kind + '.xlsx'))
      await button('Scan workbook').click()
      const advanced = p.locator('details').filter({ has: p.locator('summary', { hasText: 'Advanced column mapping' }) })
      await advanced.waitFor()
      if (!await advanced.evaluate(node => node.open)) await advanced.locator(':scope > summary').click()
      await p.getByRole('link', { name: 'View Legacy Interface' }).waitFor()
      await label('Saved mapping').locator('option[value="Original"]').waitFor({ state: 'attached' })
      assert.equal(await label(field).inputValue(), original)
      if (saving) {
        await label(field).selectOption(replacement)
        await button('Update preview').click()
        await label('Mapping name').fill('Reviewed')
        await button('Save workbook mapping').click()
        await p.getByText('Workbook mapping saved for this workspace.').waitFor()
      } else {
        await label('Saved mapping').selectOption('Reviewed')
        await button('Apply saved mapping').click()
        await label(field).locator('option:checked').filter({ hasText: replacement }).waitFor({ state: 'attached' })
        assert.equal(await label(field).inputValue(), replacement)
      }
    }
    assert.deepEqual(errors, [])
  } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode = 1 })
