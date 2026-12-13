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
 await label('Sort by').selectOption('Date')
 await p.getByRole('cell',{name:'Severe / Major Weather'}).first().waitFor()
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
 await button('Open BET Scheduler').click()
 await button('Generate BET draft').waitFor()
 assert.ok((await legacy.getAttribute('href')).startsWith('/legacy/Scheduler?'))
 assert.deepEqual(errors,[])
 await p.close()
 }
 }finally{await b.close()}
})().catch(error=>{console.error(error); process.exitCode=1})
