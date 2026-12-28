// Invoked by browser.py with an ephemeral local port and synthetic cases.
const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { cases, output, port, date, baseline, password } = JSON.parse(fs.readFileSync(0, 'utf8'))
const server = 'http://127.0.0.1:' + Number(port)
const results = []
const clock = () => performance.now()

async function journey(browser, scenario) {
  const { width, height, role, user, id, stores, employees, sample, dark } = scenario
  const trace = { user, width, height, stores, employees, dark, externalBlocked: 0, errors: [] }
  const prefix = user + '-' + width
  const page = await browser.newPage({
    viewport: { width, height }, isMobile: width < 600, hasTouch: width <= 900,
    timezoneId: 'America/New_York', serviceWorkers: 'block',
  })
  const button = name => page.getByRole('button', { name, exact: true })
  const label = name => page.getByLabel(name, { exact: true })
  const settle = () => page.evaluate(() => new Promise(ok => requestAnimationFrame(() => requestAnimationFrame(() => ok()))))
  const measure = async (name, action) => {
    const start = clock()
    await action()
    await settle()
    trace[name + 'Ms'] = Math.round(clock() - start)
  }
  const shot = async name => {
    await page.screenshot({ path: path.join(output, prefix + '-' + name + '.png'), animations: 'disabled' })
    const extra = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
    if (extra > 1) trace.errors.push(name + ' overflows viewport by ' + extra + 'px')
  }
  page.setDefaultTimeout(45000)
  page.on('pageerror', error => trace.errors.push(error.message))
  page.on('response', r => {
    if (r.url() === server + '/api/session' && r.status() === 401 && !trace.initialMs) return
    if (r.status() >= 400 && r.url().startsWith(server + '/api/')) trace.errors.push(new URL(r.url()).pathname + ' ' + r.status())
  })
  await page.route('**/*', route => {
    if (new URL(route.request().url()).origin === server) return route.continue()
    trace.externalBlocked++
    return route.abort()
  })
  try {
    await page.clock.setFixedTime(new Date(date + 'T16:00:00Z'))
    const manager = role === 'Manager'
    await measure('initial', async () => {
      await page.goto(server + '/?' + new URLSearchParams({page:manager?'Manager tools':'dashboard', workspace:id}))
      await page.locator('[name=identifier]').waitFor()
    })
    await page.locator('[name=identifier]').fill(user)
    await page.locator('[name=password]').fill(password)
    const inventory = page.getByRole('button', { name:/Active stores/i }).first()
    const staff = page.getByRole('button', { name:/Active employee/i }).first()
    await measure('signInToTotals', async () => {
      await button('Sign in').click()
      await inventory.waitFor()
      await staff.waitFor()
    })
    for (const [card, expected] of [[inventory,stores],[staff,employees]]) {
      const value = (await card.innerText()).replaceAll(',', '').match(/\d+/)
      assert.equal(Number(value?.[0]), expected, await card.innerText())
    }
    if (dark) await button('Switch to dark mode').click()
    await settle()
    trace.pageHeight = await page.evaluate(() => document.documentElement.scrollHeight)
    trace.totalsY = await inventory.evaluate(el => el.getBoundingClientRect().top + scrollY)
    await shot('overview')
    if (manager) {
      await measure('refresh', async () => {
        const request = page.waitForResponse(r => new URL(r.url()).pathname === '/api/managed-dashboard')
        await button('Refresh totals').click()
        const data = await (await request).json()
        assert.deepEqual(data.unavailable, [])
        trace.areas = data.rows.length
        await label('Reporting manager').waitFor()
        const scheduled = data.rows.reduce((n,r) => n + r['PMT Scheduled This Month'],0)
        const completed = data.rows.reduce((n,r) => n + r['PMT Completed This Month'],0)
        await page.getByText(new RegExp(completed + ' completed of ' + scheduled + ' scheduled')).waitFor()
        trace.pmt = { completed, scheduled }
        assert.deepEqual(trace.pmt,scenario.pmt)
      })
      await button('Find an area').click()
      await page.locator('#managed-comparison input:focus').waitFor()
      const area = await page.locator('.pmt-rank b').first().innerText()
      const comparison = [label('Find area or manager…'),label('Area ranking'),label('Comparison columns')]
      const expected = [area,'Most unfinished','PMT progress']
      await comparison[0].fill(area)
      await comparison[1].selectOption(expected[1])
      await comparison[2].selectOption(expected[2])
      await measure('map', async () => {
        await button('Map all stores').click()
        const map = page.getByRole('region',{name:'Managed stores by area'})
        await map.locator('.leaflet-marker-icon').first().waitFor()
        await page.getByText(stores + ' of ' + stores + ' matching stores mapped · 0 without usable coordinates',{exact:true}).waitFor()
      })
      trace.markerTotal = await page.locator('.leaflet-marker-icon').evaluateAll(items =>
        items.reduce((n,el) => n + Number(el.querySelector('.store-cluster')?.textContent || el.title.startsWith('Store ')), 0))
      assert.equal(trace.markerTotal, stores)
      await shot('map')
      await button('Back to comparison').click()
      const actual = await Promise.all(comparison.map(input => input.inputValue()))
      trace.lostFilters = actual.filter((value,i) => value !== expected[i]).length
      await page.locator('#managed-comparison').evaluate(el => el.scrollIntoView({ block:'start' }))
      await shot('return')
      if (!baseline) assert.deepEqual(actual, expected)
      if (width > 1000) {
        await measure('report', async () => {
          await button('Manager roll-up report').click()
          await button('Generate report').click()
          await button('Download Excel').waitFor()
        })
        await measure('excel', async () => {
          const [file] = await Promise.all([page.waitForEvent('download'),button('Download Excel').click()])
          assert.equal(await file.failure(),null)
          const bytes = fs.readFileSync(await file.path())
          assert.equal(bytes.subarray(0,2).toString(),'PK')
          trace.reportBytes = bytes.length
          await file.saveAs(path.join(output,prefix+'.xlsx'))
        })
      }
    } else {
      assert.equal(await button('Compare managed areas').count(),0)
      await measure('directory', async () => {
        await button('Browse stores').click()
        await page.locator('#directory-results tbody tr').first().waitFor()
      })
      await measure('search', async () => {
        await label('Search stores…').fill(sample)
        await button('Show results · 1').waitFor()
        await page.locator('#directory-results tbody tr').getByText(sample,{ exact:true }).waitFor()
      })
      await button('Show results · 1').press('Enter')
      await page.locator('#directory-results h2:focus').waitFor()
      await shot('search')
      const search = page.getByRole('combobox',{name:'Search Field Planner'})
      for (const [name,query,option,ready] of [
        ['absence','time off',/Task Record a call-off/,page.getByRole('heading',{name:'Record attendance'})],
        ['hire','add employee',/Task Add employee/,label('First name')],
        ['reconciliation','reconciliation',/Page Review Schedule Changes/,button('Scan for conflicts')],
      ]) {
        await measure(name, async () => {
          await page.keyboard.press('Control+k')
          await search.fill(query)
          await page.getByRole('option',{name:option}).click()
          await ready.waitFor()
        })
        await shot(name)
      }
      if (scenario.draft) {
        const {run, name, month, stops} = scenario.draft
        const dialog = page.locator('dialog.schedule-mail')
        await page.goto(server + '/?' + new URLSearchParams({page:'PMT Monthly Scheduler',workspace:id}))
        await button('Download Schedule').click()
        await label('New or updated schedule').selectOption(run)
        await button('Draft Schedule Email').click()
        await dialog.getByText('Full team',{exact:true}).click()
        await label(name).check()
        await dialog.getByText('Full cycle',{exact:true}).click()
        await label(month).check()
        await measure('emailPreview', async () => {
          await button('Preview Email').click()
          await dialog.locator('.mail-paper').waitFor()
        })
        const preview = await dialog.locator('.mail-paper').innerText()
        assert.ok(preview.includes(name))
        assert.deepEqual([...preview.matchAll(/Store (\d{5})/g)].map(m => m[1]),stops)
        trace.emailStops = stops.length
        await shot('email')
        const [file] = await Promise.all([page.waitForEvent('download'),button('Download Email Draft (.eml)').click()])
        await file.saveAs(path.join(output,prefix+'.eml'))
      }
    }
  } catch (error) {
    trace.errors.push(error.message)
    await shot('failure').catch(() => {})
  } finally {
    await page.close()
    results.push(trace)
    console.log(JSON.stringify(trace))
    fs.writeFileSync(path.join(output,'browser.json'), JSON.stringify(results,null,2))
  }
}

;(async () => {
  const browser = await chromium.launch({args:['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']})
  try {
    for (const scenario of cases) await journey(browser,scenario)
  } finally { await browser.close() }
  assert.ok(results.length && results.every(row => !row.errors.length), 'See browser.json')
})().catch(error => { console.error(error); process.exitCode=1 })
