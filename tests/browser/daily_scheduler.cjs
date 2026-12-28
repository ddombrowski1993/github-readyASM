// Reuse only a preference. No draft generation or publication is necessary here.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const open=require('./open_tools.cjs')
const origin='http://127.0.0.1:'+Number(process.argv[2])
;(async()=>{
  const browser=await chromium.launch()
  try {
    const page=await browser.newPage({viewport:{width:390,height:860},isMobile:true,hasTouch:true})
    page.setDefaultTimeout(12000)
    await page.route('https://**',r=>r.abort())
    const button=name=>page.getByRole('button',{name,exact:true})
    await page.goto(origin+'/?page=PMT+Monthly+Scheduler&workspace=3')
    await page.locator('[name=identifier]').fill('member')
    await page.locator('[name=password]').fill('test-password')
    await button('Sign in').click()
    await button('Account menu').waitFor()
    const writes=[]
    page.on('request', r => {
      const path = new URL(r.url()).pathname
      // BET computes the visible capacity estimate via a read-only POST.
      if (r.method()==='POST' && path==='/api/workspaces/3/bet-planning/check') return
      if (!['GET','HEAD','OPTIONS'].includes(r.method()) && path.includes('/workspaces/')) writes.push(path)
    })
    for(const [key,section] of [['PMT Monthly Scheduler','scheduling'],['BET Scheduler','BET'],['Calibration','Calibration']]){
      await page.goto(origin+'/?page='+encodeURIComponent(key)+'&workspace=3')
      const options='Advanced '+section+' options'
      await open(page,options)
      const direction=page.getByLabel(section==='scheduling'?'Default route direction':'Route direction',{exact:true}).first()
      const [second]=await direction.selectOption({index:1})
      await button('Remember options').click()
      await button('Apply remembered options').waitFor()
      await page.reload()
      await open(page,options)
      await direction.selectOption({index:0})
      await button('Apply remembered options').click()
      assert.equal(await direction.inputValue(),second)
      await button('Forget options').click()
      assert.equal(await button('Apply remembered options').count(),0)
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
    }
    assert.deepEqual(writes,[])
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
