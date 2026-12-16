const { chromium } = require('playwright')
const assert = require('node:assert/strict')

const responsive = process.env.FIELD_PLANNER_LAYOUT_CHECK === '1'
const issues = []
async function checkLayout(page, name) {
  for (const width of [390,820,1440]) {
    await page.setViewportSize({width,height:850})
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))))
    const problems = await page.evaluate(()=>{
      const errors=[]
      const root=document.documentElement
      for (const summary of document.querySelectorAll('main .compact-summary')) {
        if (!summary.checkVisibility()) continue
        const cards = [...summary.querySelectorAll('.stat')]
        const rows = new Set(cards.map(card=>card.getBoundingClientRect().top))
        if (cards.length!==4 || rows.size!==(innerWidth<=960 ? 2 : 1)) errors.push('summary card rows')
        for (const label of summary.querySelectorAll('.stat-label')) {
          if (label.scrollWidth>label.clientWidth+1) errors.push('summary label clipped '+label.textContent)
        }
      }
      if (root.scrollWidth>innerWidth+1) errors.push('document width '+root.scrollWidth)
      for (const item of document.querySelectorAll('main button, main select, main input, main textarea, main summary, main h1, main h2')) {
        const rect=item.getBoundingClientRect()
        if (!item.checkVisibility() || !rect.width || !rect.height || item.closest('.leaflet-container')) continue
        const title=(item.innerText||item.getAttribute('aria-label')||item.name||item.outerHTML).slice(0,60)
        if (rect.right > innerWidth+1 || rect.left < -1) {
          let node=item.parentElement
          while (node && !['auto','scroll'].includes(getComputedStyle(node).overflowX)) node=node.parentElement
          if (!node || node.getBoundingClientRect().right>innerWidth+1) errors.push('outside viewport '+title)
        }
        if (item.matches('.form-fields .select-control :is(select,input:not([type=checkbox]),textarea)') &&
            rect.height < 40) errors.push('short field '+title)
        if (item.matches('input:not([type=hidden]),select,textarea') &&
            !item.getAttribute('aria-label')?.trim() && !item.title &&
            !item.getAttribute('aria-labelledby')?.split(/\s+/).some(id=>document.getElementById(id)?.textContent.trim()) &&
            ![...(item.labels || [])].some(label=>label.textContent.trim())) {
          errors.push('form control needs a label '+title)
        }
        if (item.matches('button') && item.scrollWidth>item.clientWidth+2 &&
            ['clip','hidden'].includes(getComputedStyle(item).overflowX)) errors.push('button text clipped '+title)
        if(item.matches('button') && !item.textContent.trim() && !item.getAttribute('aria-label') &&
           !item.title && !item.getAttribute('aria-labelledby')) errors.push('button needs name '+title)
      }
      return [...new Set(errors)].slice(0,8)
    })
    if (problems.length) {
      const issue={name,width,problems}
      issues.push(issue)
      console.error(JSON.stringify(issue))
    }
    if (process.env.FIELD_PLANNER_SCREENSHOTS) {
      await page.screenshot({path:process.env.FIELD_PLANNER_SCREENSHOTS+'/'+width+'-'+name+'.png'})
    }
  }
}

const labels = {
  'PMT Monthly Scheduler':'PMT Scheduler', 'View Schedule':'All Schedules', 'Areas & Maps':'Areas & Assignments',
  'Brand Enhancement':'BET Service Tracker', Calibration:'Calibration Scheduler', Employees:'Employees & Teams',
  Weather:'Weather Outlook', 'Report generation':'Generate Reports','Admin controls':'Admin Controls',
  'Manager tools':'Manager Tools','My profile':'My Profile',Help:'Help & How To',
}
const pages = [
  'Getting Started','PMT Monthly Scheduler', 'View Schedule', 'Brand Enhancement', 'BET Scheduler', 'Calibration', 'Landscaping',
  'Employees', 'Call-Off & PTO', 'Stores', 'Areas & Maps', 'Site Visits', 'Follow-Ups',
  'Deferred Work Orders', 'Weather', 'Equipment Reporting', 'Work Order Analytics',
  'Report generation', 'Admin controls', 'Manager tools', 'My profile',
  'Settings', 'Help', 'Dashboard',
]

;(async () => {
  const browser = await chromium.launch()
  try {
    for (const [user, width] of responsive ? [['admin',1440]] : [['member',390], ['manager',1440], ['admin',1280]]) {
      const page = await browser.newPage({viewport:{width,height:850}, isMobile:width<500})
      page.setDefaultTimeout(responsive ? 45000 : 15000)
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
        const item = nav.getByRole('button',{name:labels[name] || name,exact:true})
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
          console.error(user, name, errors, await page.locator('main .loading:visible').evaluateAll(nodes=>nodes.map(n=>[n.previousElementSibling?.outerHTML.slice(0,150),n.nextElementSibling?.outerHTML.slice(0,150),n.closest("details")?.id])))
          throw error
        }
        if(name==='Getting Started'){
          await page.getByLabel('Guide service',{exact:true}).waitFor()
          if(responsive) await checkLayout(page,name)
          await open()
          continue
        }
        const legacy = new URL(await page.locator('.legacy-toolbar a').getAttribute('href'), page.url())
        assert.ok(legacy.pathname.startsWith('/legacy/'), name)
        assert.equal(legacy.searchParams.get('fp_page'),id,name)
        assert.equal(legacy.searchParams.get('fp_workspace'),'3',name)
        assert.deepEqual(errors,[],user + ' ' + name + ' ' + errors.join(', '))
        if (responsive && name==='Landscaping') {
          await page.getByText('No assigned vendor',{exact:true}).waitFor()
        }
        if (responsive && name==='Brand Enhancement') {
          const tabs=page.getByRole('group',{name:'BET service views'})
          assert.equal(await tabs.locator('button[aria-pressed=true]').innerText(),'Overview')
        }
        if (responsive) await checkLayout(page,name)
        else if (process.env.FIELD_PLANNER_SCREENSHOTS) await page.screenshot({path:process.env.FIELD_PLANNER_SCREENSHOTS+'/'+user+'-'+name+'.png'})
        if (name !== 'Dashboard') await open()
      }
      // Independent PMT switches now own local destinations inside Schedule Planning.
      for (const [source,action,id] of [
        ['PMT Monthly Scheduler','Published schedules','Published schedules'],
        ['Published schedules','Review Schedule Changes','Schedule reconciliation'],
        ['PMT Monthly Scheduler','Carryover & Backlog','Carryover & Backlog'],
      ]){
        await page.goto('http://127.0.0.1:'+Number(process.argv[2])+'/?workspace=3&page='+encodeURIComponent(source))
        if(source==='Published schedules') await require('./open_tools.cjs')(page,'Manage schedule ·')
        await page.locator('main').getByRole('button',{name:action,exact:true}).first().click()
        await page.waitForURL(url=>url.searchParams.get('page')===id)
        await page.locator('main h1,main h2').first().waitFor()
        await page.locator('main .loading:visible').first().waitFor({state:'hidden'})
        const legacy = new URL(await page.locator('.legacy-toolbar a').getAttribute('href'), page.url())
        assert.equal(legacy.searchParams.get('fp_page'),id)
        assert.equal(legacy.searchParams.get('fp_workspace'),'3')
        if(responsive) await checkLayout(page,id)
        assert.deepEqual(errors,[])
      }
      await page.close()
    }
    assert.deepEqual(issues,[])
  } finally { await browser.close() }
})().catch(error => {console.error(error); process.exitCode=1})
