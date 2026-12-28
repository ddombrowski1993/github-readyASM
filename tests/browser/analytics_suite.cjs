const { chromium } = require('playwright')
const assert = require('node:assert/strict')
const url = 'http://127.0.0.1:' + Number(process.argv[2]) + '/?workspace=3&page='
;(async()=>{
  const browser = await chromium.launch()
  const errors = []
  try {
    for(const width of [1440,390,1180,820]) {
      const page=await browser.newPage({viewport:{width,height:900},isMobile:width<500,hasTouch:width<900})
      page.setDefaultTimeout(25000)
      await page.clock.setFixedTime(new Date('2026-12-28T17:00:00Z'))
      page.on('pageerror',e=>{errors.push(e.message);console.error(e)})
      await page.route('https://**/*',r=>r.abort())
      const button=name=>page.getByRole('button',{name,exact:true})
      for(const [key,name,selector] of [
        ['equipment','equipment','#equipment-results .stats'],
        ['orders','Work Order Analytics','#order-overview'],
        ['gps','GPS Activity & Store Visits','.gps-key']
      ]) {
        console.log('Analytics walkthrough',width,key)
        await page.goto(url+encodeURIComponent(name))
        if(key==='equipment') {
          await page.locator('[name=identifier]').fill('manager')
          await page.locator('[name=password]').fill('test-password')
          await button('Sign in').click()
        }
        await page.locator(selector).first().waitFor()
        await page.evaluate(()=>window.scrollTo(0,0))
        for (const theme of ['light','dark']) {
          if (await page.locator('html').getAttribute('data-theme')!==theme) await button('Switch to '+theme+' mode').click()
          await page.waitForTimeout(320)
          const size=await page.evaluate(()=>[document.documentElement.scrollWidth,innerWidth])
          assert.ok(size[0]<=size[1]+1,key+' '+size)
          const rowSizes=await page.locator('.bi-measures').first().evaluate(grid=>{
            const rows=new Map()
            for(const cell of grid.children) {
              const top=cell.getBoundingClientRect().top
              rows.set(top,(rows.get(top)||0)+1)
            }
            return [...rows.values()]
          })
          assert.equal(new Set(rowSizes).size,1,key+' unbalanced metric rows at '+width)
          if(process.env.ANALYTICS_SHOTS)await page.screenshot({path:process.env.ANALYTICS_SHOTS+'/'+key+'-'+width+'-'+theme+'.png'})
        }
        const label=name=>page.getByLabel(name,{exact:true})
        const metric=title=>page.locator('.bi-cell').filter({hasText:title}).first().locator('button').first()
        const check=async(selector,n)=>{
          const rows=page.locator(selector+' tbody tr')
          const deadline=Date.now()+14000
          while(await rows.count()!==n && Date.now()<deadline)await page.waitForTimeout(80)
          assert.equal(await rows.count(),n,selector+' expected '+n+' rows')
        }
        const fit=async()=>assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),key+' drill overflow at '+width)
        if (key==='equipment') {
          assert.match(await metric('Completion').innerText(),/61.8%/)
          if(width===1440) {
            await metric('Excluded from rate').click()
            await check('#equipment-records',2)
            assert.match(await page.locator('#equipment-records').innerText(),/EQ-33/)
            await button('Back to results').click()
          }
          await page.locator('.bi-bar').filter({hasText:'Store 101'}).first().click()
          await check('#equipment-records',2)
          assert.equal(await label('Outstanding only').isChecked(),true)
          await label('Add store').selectOption('104')
          await check('#equipment-records',4)
          assert.match(await page.locator('#equipment-records').innerText(),/EQ-27/)
          await fit()
          await button('Back to results').click()
          await label('Overview technician').selectOption('Avery Bell')
          await page.locator('#equipment-results .bi-measures').getByText('23',{exact:true}).waitFor()
          await metric('Outstanding').click()
          await check('#equipment-records',8)
          await button('Back to results').click()
          assert.equal(await label('Overview technician').inputValue(),'Avery Bell')
        }
        if (key==='orders') {
          const rows='#order-explorer'
          await check(rows,40)
          assert.match(await metric('Completion').innerText(),/55%/)
          if(width===1180) {
            await label('Workload grouping').selectOption('Categories')
            await page.locator('.bi-bar').filter({hasText:'Cooling'}).click()
            await check(rows,20)
            await button('Undo drill-down').click()
            await check(rows,40)
            assert.equal(await label('Workload grouping').inputValue(),'Categories')
            await label('Workload grouping').selectOption('Stores')
          }
          if(width===1440){
            await label('Creation period').selectOption({label:'Yesterday'})
            await check(rows,0)
            await label('Creation period').selectOption({label:'All dates'})
            await check(rows,40)
            await page.locator('.bi-link').filter({hasText:'Oldest outstanding'}).click()
            await check(rows,1)
            assert.match(await page.locator(rows).innerText(),/WO-3/)
            await button('Undo drill-down').click()
            await check(rows,40)
          }
          await button('See outstanding').click()
          await check(rows,14)
          await label('Add technician').selectOption('Maya Reed')
          await check(rows,10)
          await label('Add technician').selectOption('Avery Bell')
          await check(rows,14)
          await button('Remove PM technician · Avery Bell').click()
          await check(rows,10)
          await fit()
          await page.locator('.bi-bar').filter({hasText:'Store 101'}).first().click()
          await check(rows,4)
          await button('View WO-1').click()
          await page.locator('#order-selected').waitFor()
          await button('Close work order').click()
          if(width===390){
            const [download]=await Promise.all([page.waitForEvent('download'),page.getByRole('link',{name:'Export filtered Excel detail',exact:true}).click()])
            assert.equal(await download.failure(),null)
            if(process.env.ANALYTICS_EXPORT)await download.saveAs(process.env.ANALYTICS_EXPORT)
          }
          await button('Undo drill-down').click()
          await check(rows,10)
          await label('Record source').selectOption('retained')
          await page.getByText(/No work orders match this selection/).waitFor()
          await button('Reset all').click()
          await check(rows,41)
          await page.locator('.bi-bar').filter({hasText:'2026-10'}).click()
          await check(rows,14)
        }
        if (key==='gps') {
          const rows='[aria-label="Individual Store Visits records"]'
          assert.match(await metric('Repeat visits').innerText(),/5/)
          await metric('Repeat visits').click()
          await check(rows,5)
          await fit()
          await button('Return to previous results').click()
          await label('Technician').selectOption('1')
          await page.locator('.bi-bar').filter({hasText:'Store 101'}).click()
          await check(rows,3)
          assert.equal(await label('Technician').inputValue(),'1')
          await page.locator(rows+' tbody button').first().click()
          await page.getByRole('heading',{name:'Events supporting this visit'}).waitFor()
          await button('Close detail').click()
          await button('Back to Overview').click()
          await metric('Stores visited').click()
          await check(rows,9)
          await page.locator('.leaflet-container [title="Store 102"]').first().press('Enter')
          await check(rows,2)
          await fit()
        }
      }
      await page.close()
    }
    assert.deepEqual(errors,[])
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
