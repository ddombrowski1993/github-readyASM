const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const origin='http://127.0.0.1:'+Number(process.argv[2])
;(async()=>{
  const browser=await chromium.launch()
  try {
    for(const width of [1400,390]) {
      const page=await browser.newPage({viewport:{width,height:890},hasTouch:width<500,isMobile:width<500})
      const errors=[]
      page.on('pageerror',e=>{errors.push(e.message);console.error(e)})
      page.setDefaultTimeout(8500)
      const shot=async name=>{
        if(process.env.VISIT_SHOTS)await page.screenshot({path:process.env.VISIT_SHOTS+'/'+width+name+'.png'})
      }
      const button=name=>page.getByRole('button',{name,exact:true})
      const click=name=>button(name).click()
      const label=name=>page.getByLabel(name,{exact:true})
      const see=text=>page.getByText(text).first().waitFor()
      const fits=async()=>assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
      const task=async(query,name)=>{
        await click('Search Field Planner')
        await page.getByRole('combobox',{name:'Search Field Planner'}).fill(query)
        await page.getByRole('option',{name}).first().click()
      }
      await page.route('https://tile.openstreetmap.org/**',r=>r.abort())
      await page.goto(origin+'/?page=dashboard&workspace=3')
      await page.locator('[name=identifier]').fill('member')
      await page.locator('[name=password]').fill('test-password')
      await click('Sign in')
      try {
        await see('No personal route today')
        await fits()
        await shot('home')
        await click('Customize dashboard')
        await label('Open on sign-in').selectOption('Site Visits')
        await label('Pin a favorite').selectOption('Stores')
        await label('Pin a task').selectOption({label:'Visit history'})
        await click('Move Workspace totals up')
        await label('My visits').uncheck()
        await page.reload()
        await button('Customize dashboard').waitFor()
        assert.equal(await page.locator('.daily-route').count(),0)
        await page.goto(origin)
        await button('Plan Visits').waitFor()
        assert.equal(await button('Plan Visits').getAttribute('aria-pressed'),'true')
        await task("stores i haven't visited",/Task Stores I haven/)
        assert.equal(await label('Show').inputValue(),'missing')
        await task('record a visit',/Task Quick Record Visit/)
        await label('Search stores').waitFor()
        await click('Back to Site Visits')
        assert.equal(await label('Show').inputValue(),'missing')
        await page.goto(origin+'/?page=dashboard&workspace=3')
        await click('Customize dashboard')
        await click('Remove Stores')
        await click('Remove Visit history')
        await click('Reset dashboard')
        await click('Done customizing')
        await click('Record visit')
        await label('Search stores').waitFor()
        await click('Back to Dashboard')
        await see('No personal route today')
        await fits()
        assert.deepEqual(errors,[])
      } catch(error) {
        await shot('failure')
        console.error(await page.locator('main').innerText().then(s=>s.slice(0,600)))
        throw error
      }
      await page.close()
    }
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
