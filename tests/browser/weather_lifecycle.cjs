const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const port = Number(process.argv[2])
assert.ok(Number.isInteger(port) && port > 0 && port <= 65535)
const origin = 'http://127.0.0.1:' + port
;(async()=>{
 const b=await chromium.launch()
 try{
 for(const [width,user] of [[390,'member'],[1440,'manager'],[1280,'admin']]){
 const p=await b.newPage({viewport:{width,height:850},isMobile:width<500,hasTouch:width<500})
 const errors=[]
 p.on('pageerror',e=>errors.push(e.message))
 p.setDefaultTimeout(20000)
 const label=s=>p.getByLabel(s,{exact:true}), button=name=>p.getByRole('button',{name,exact:true})
 await p.route('https://tile.openstreetmap.org/**',r=>r.abort())
 await p.goto(origin + '/?page=Weather&workspace=3')
 await p.locator('[name=identifier]').fill(user)
 await p.locator('[name=password]').fill('test-password')
 await button('Sign in').click()

 const download=async(control,file)=>{
   const [result]=await Promise.all([p.waitForEvent('download'),control.click()])
   await result.saveAs(require('node:path').join(process.env.FIELD_PLANNER_WEATHER_FIXTURE,user+'-'+file))
 }
 const legacy=p.getByRole('link',{name:'View Legacy Interface'})
 await legacy.waitFor()
 assert.ok((await legacy.getAttribute('href')).startsWith('/legacy/Weather?'))
 if(user!=='member') await label('Weather scope').selectOption('managed')
 await label('City').selectOption('Fixture Columbus, Ohio')
 await p.locator('.weather-options summary').click()
 await label('Sort by').selectOption('Date')
 await p.getByRole('cell',{name:'Severe / Major Weather'}).first().waitFor()
 await label('Day of week').selectOption({index:1})
 await label('Weather through date').fill('2026-12-04')
 await label('Day of week').locator('option').nth(2).waitFor({state:'detached'})
 assert.equal(await label('Day of week').locator('option').count(),2)
 assert.equal(await label('Day of week').inputValue(),'')
 assert.equal(await label('City').inputValue(),'Fixture Columbus, Ohio')
 await label('Weather through date').fill('')
 await label('Day of week').locator('option').nth(2).waitFor({state:'attached'})
 const storm=p.locator('.weather-cards button').filter({hasText:'2026-12-04'})
 assert.match(await storm.innerText(),/Gusts 42 mph/)
 assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth))
 await storm.click()
 assert.equal(await label('State').inputValue(),'OH')
 await label('Show hourly conditions').check()
 await p.getByRole('heading',{name:'Hourly forecast'}).waitFor()
 assert.equal(await p.locator('tbody tr').count(),2)
 for(const [name,ext] of [['Daily forecast Excel','xlsx'],['Daily forecast CSV','csv']]){
   await download(p.getByRole('link',{name,exact:true}),'weather.'+ext)
 }
 await button('Reset weather filters').click()
 await p.locator('.weather-cards button').filter({hasText:'2026-12-05'}).click()
 await label('Show hourly conditions').check()
 await p.getByText(/Hourly details unavailable/).waitFor()
 await p.getByText('No hourly forecast is available for the selected dates.').waitFor()
 await button('Reset weather filters').click()
 await p.getByRole('heading',{name:'Forecast details'}).waitFor()
 const calendar=p.locator('.weather-cards')
 await calendar.locator('button').nth(6).waitFor()
 const layout=await calendar.evaluate(el=>({
   rows:new Set([...el.children].map(card=>card.getBoundingClientRect().top)).size,
   scrolling:el.scrollWidth>el.clientWidth,
   dates:[...el.querySelectorAll('.stat-label')].map(card=>card.innerText.slice(0,10))
 }))
 assert.deepEqual(layout.dates,Array.from({length:7},(_,i)=>'2026-12-'+String(i+4).padStart(2,'0')))
 assert.equal(layout.scrolling,width<500)
 if(width===1440 || width===390) assert.equal(layout.rows,1)
 if (user==='member') {
   await label('Sort direction').selectOption('Lowest Risk First')
   await p.locator('tbody tr').first().getByText('Good / Low Concern',{exact:true}).waitFor()
   const days=p.locator('.weather-cards button')
   assert.match(await days.first().innerText(),/2026-12-04/)
   assert.match(await days.last().innerText(),/2026-12-10/)
   const boxes=await p.locator('.compact-summary .stat').evaluateAll(cards=>cards.map(card=>card.getBoundingClientRect().top))
   assert.equal(boxes.length,4)
   assert.equal(new Set(boxes).size,2)
   await label('Weather from date').fill('2037-02-01')
   await p.getByRole('heading',{name:'No matching forecast'}).waitFor()
   assert.equal(await p.locator('.compact-summary .stat strong').first().innerText(),'—')
   await button('Reset weather filters').click()
   await p.getByRole('heading',{name:'Forecast details'}).waitFor()
 }
 if (user!=='member') {
   assert.equal(await button('Open BET Scheduler').count(),0)
   await label('Weather scope').selectOption('workspace')
 }
 await button('Open BET Scheduler').click()
 await button('Generate BET draft').waitFor()
 assert.ok((await legacy.getAttribute('href')).startsWith('/legacy/Scheduler?'))
 assert.deepEqual(errors,[])
 await p.close()
 }
 }finally{await b.close()}
})().catch(error=>{console.error(error); process.exitCode=1})
