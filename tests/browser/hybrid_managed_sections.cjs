const {chromium} = require('playwright')
const assert = require('node:assert/strict')
const origin = 'http://127.0.0.1:' + Number(process.argv[2])
const sections = [
  ['Site Visits', 'Managed site visits', /Manager roll-up view of site visits/],
  ['Deferred Work Orders', 'Managed deferred work', /Manager roll-up view of deferred work orders/],
  ['Follow-Ups', 'Managed follow-ups', /Review Managed Follow-Ups/],
  ['Areas & Maps', 'Managed area assignments', /Manager roll-up view of store assignments/],
  ['View Schedule', 'Managed schedule', /Manager roll-up schedule view/],
  ['Weather', null, /Manager roll-up weather outlook/, 'Weather scope'],
  ['Report generation', null, /Choose Scope/, 'Report scope'],
]

;(async () => {
  const browser = await chromium.launch()
  try {
    for (const user of ['manager', 'member', 'admin']) {
      const page = await browser.newPage({viewport:{width:user === 'member' ? 390 : 1420, height:880}})
      page.setDefaultTimeout(45000)
      const errors = []
      page.on('pageerror', error => errors.push(error.message))
      await page.route('**/*', r => r.request().url().startsWith(origin + '/') ? r.continue() : r.abort())
      const button = name => page.getByRole('button',{name,exact:true})
      const workspace = page.getByLabel('Workspace',{exact:true})
      for (const [name, heading, legacy, scope] of sections) {
        const url = origin + '/?page=' + encodeURIComponent(name) + '&workspace=3'
        await page.goto(url + (user === 'manager' ? '' : '&view=managed'))
        if (name === 'Site Visits') {
          await page.locator('[name=identifier]').fill(user)
          await page.locator('[name=password]').fill('test-password')
          await button('Sign in').click()
        }
        const field = scope && page.getByLabel(scope,{exact:true})
        const managed = heading && page.getByRole('heading',{name:heading,exact:true})
        if (user === 'member') {
          await page.getByRole('link',{name:'View Legacy Interface'}).waitFor()
          await page.waitForURL(url => !url.searchParams.has('view') || url.searchParams.get('view') !== 'managed')
          assert.equal(await (field || managed).count(),0)
          continue
        }
        if (user === 'manager') {
          if (field) await field.selectOption('managed')
          else if(name==='Site Visits') await page.getByLabel('Annual tools').selectOption('managed')
          else await button('Managed areas').first().click()
        }
        async function check() {
          if (field) assert.equal(await field.inputValue(), 'managed')
          else await managed.waitFor()
          assert.equal(await workspace.inputValue(),'3')
          await page.locator('a[href*="fp_view=managed"]').waitFor()
        }
        await check()
        if (user === 'admin') {
          await page.getByText(/legacy comparison opens the individual workspace/).waitFor()
          continue
        }
        await page.locator('a[href*="fp_view=managed"]').click()
        await page.getByText(legacy).first().waitFor()
        if (name === 'Follow-Ups') {
          const metric = title => page.locator('[data-testid=stMetric]').filter({hasText:title})
            .locator('[data-testid=stMetricValue]')
          assert.equal(await metric('Open Follow-Ups').innerText(),'2')
          assert.equal(await metric('Overdue Follow-Ups').innerText(),'0')
          const filter = page.getByText('Overdue only',{exact:true})
          await filter.click()
          await page.getByText('No rows to show.',{exact:true}).waitFor()
        }
        if (scope === 'Report scope') {
          const selector = page.locator('[data-testid=stSelectbox]').filter({hasText:/Scope/}).first()
          const input = selector.locator('input').first()
          await input.waitFor()
          assert.match([await selector.innerText(), await input.inputValue(), await input.getAttribute('aria-valuetext'),
            await selector.locator('[title]').evaluateAll(nodes => nodes.map(node => node.title).join())].join(' '),
            /All Managed Users/)
        }
        assert.equal(await page.locator('[data-testid=stException]').count(),0)
        await page.getByRole('link',{name:'← Return to React '+name, exact:true}).click()
        await check()
      }
      assert.deepEqual(errors, [])
      await page.close()
    }
  } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode = 1 })
