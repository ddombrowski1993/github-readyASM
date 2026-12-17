const {chromium} = require('playwright')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const output = process.env.CYCLE_RESULT
const baseline = path.basename(output) === 'baseline'

;(async () => {
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage({viewport:{width:1280,height:720}})
    const field = name => page.getByLabel(name, {exact:true})
    const click = name => page.getByRole('button',{name,exact:true}).click()
    await page.route('https://**', route => route.abort())
    await page.goto('http://127.0.0.1:'+Number(process.argv[2])+'/?page=PMT+Monthly+Scheduler&workspace=4')
    await page.locator('[name=identifier]').fill('outside')
    await page.locator('[name=password]').fill('test-password')
    await click('Sign in')
    await field('Start month').fill('2027-01')
    const saved = field('Use saved technician targets')
    assert.equal(await saved.isChecked(), !baseline)
    if (baseline) await saved.check()
    const cycles = []
    for (const end of ['2027-02','2027-01']) {
      await field('End month').fill(end)
      if (!baseline) assert.equal(await page.locator('details.extra-tools[open]').count(),0)
      const [response] = await Promise.all([
        page.waitForResponse(r => r.url().endsWith('/draft') && r.request().method()==='POST'),
        click('Generate draft')
      ])
      assert.equal(response.status(),200)
      const {draft,targets,routes,unscheduled,conflicts} = await response.json()
      cycles.push({inputs:response.request().postDataJSON(),draft,targets,routes,unscheduled,conflicts})
      await page.getByText(/Draft preview ·/).first().waitFor()
      if (!baseline) await field('Generated draft summary').waitFor()
    }
    fs.writeFileSync(output, JSON.stringify(cycles))
  } finally { await browser.close() }
})().catch(error => {console.error(error); process.exitCode=1})
