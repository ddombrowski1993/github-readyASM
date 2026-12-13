const { chromium } = require('playwright')
const assert = require('node:assert/strict')

const pages = [
  'PMT Monthly Scheduler', 'View Schedule', 'Published schedules', 'Schedule reconciliation',
  'Carryover & Backlog', 'Brand Enhancement', 'BET Scheduler', 'Calibration', 'Landscaping',
  'Employees', 'Call-Off & PTO', 'Stores', 'Areas & Maps', 'Site Visits', 'Follow-Ups',
  'Deferred Work Orders', 'Weather', 'Equipment Reporting', 'Work Order Analytics',
  'Report generation', 'Admin controls', 'Manager tools', 'My profile',
  'Settings', 'Help', 'Dashboard',
]

;(async () => {
  const browser = await chromium.launch()
  try {
    for (const [user, width] of [['member',390], ['manager',1440], ['admin',1280]]) {
      const page = await browser.newPage({viewport:{width,height:850}, isMobile:width<500})
      page.setDefaultTimeout(15000)
      const errors = []
      page.on('pageerror', e => errors.push(e.message))
      page.on('response', r => {
        const path = new URL(r.url()).pathname
        if (path.startsWith('/api/') && r.status() >= 400 && !['/api/session','/api/me'].includes(path))
          errors.push(path + ' ' + r.status())
      })
      await page.route('https://tile.openstreetmap.org/**', r => r.abort())
      await page.goto('http://127.0.0.1:' + Number(process.argv[2]) + '/?page=dashboard&workspace=3')
      await page.locator('[name=identifier]').fill(user)
      await page.locator('[name=password]').fill('test-password')
      await page.getByRole('button',{name:'Sign in'}).click()
      const nav = page.getByRole('navigation',{name:'Main navigation'})
      const open = async () => {
        if (width < 500) await page.getByRole('button',{name:'Open navigation'}).click()
        await nav.waitFor()
        for (const group of await nav.locator('button.group-button').all()) {
          if (await group.getAttribute('aria-expanded') === 'false') await group.click()
        }
      }
      await open()
      assert.equal(await nav.getByText('Manager Playbook').count(),0)
      const visible = pages.filter(name => !(['Settings','Admin controls'].includes(name) && user !== 'admin')
        && !(name === 'Manager tools' && user === 'member'))
      assert.equal(await nav.locator('a[href*="/legacy"]').count(),0)
      for (const name of pages) {
        const item = nav.getByRole('button',{name,exact:true})
        if (!visible.includes(name)) {
          assert.equal(await item.count(),0)
          continue
        }
        await item.click()
        const id = name === 'Dashboard' ? 'dashboard' : name === 'Equipment Reporting' ? 'equipment' : name
        await page.waitForURL(url => url.pathname === '/' && url.searchParams.get('page') === id)
        try {
          await page.locator('main h1, main h2').first().waitFor()
          await page.locator('main .loading:visible').first().waitFor({state:'hidden'})
        } catch (error) {
          console.error(user, name, errors, (await page.locator('main').innerText()).slice(0,180))
          throw error
        }
        const legacy = new URL(await page.locator('.legacy-toolbar a').getAttribute('href'), page.url())
        assert.ok(legacy.pathname.startsWith('/legacy/'), name)
        assert.equal(legacy.searchParams.get('fp_page'),id,name)
        assert.equal(legacy.searchParams.get('fp_workspace'),'3',name)
        assert.deepEqual(errors,[],user + ' ' + name + ' ' + errors.join(', '))
        if (process.env.FIELD_PLANNER_SCREENSHOTS) await page.screenshot({path:process.env.FIELD_PLANNER_SCREENSHOTS+'/'+user+'-'+name+'.png'})
        if (name !== 'Dashboard') await open()
      }
      await page.close()
    }
  } finally { await browser.close() }
})().catch(error => {console.error(error); process.exitCode=1})
