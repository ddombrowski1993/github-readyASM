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
 await p.goto(origin + '/?page=View+Schedule&workspace=3')
 await p.locator('[name=identifier]').fill(user)
 await p.locator('[name=password]').fill('test-password')
 await button('Sign in').click()

 const download=async(control,file)=>{
   const [result]=await Promise.all([p.waitForEvent('download'),control.click()])
   await result.saveAs(require('node:path').join(process.env.FIELD_PLANNER_VIEW_FIXTURE,user+'-'+file))
 }
 await label('End date').fill('2027-01-31')
 await p.getByRole('link',{name:'View Legacy Interface'}).waitFor()
 await label('Start date').fill('2027-01-01')
 await label('Keep dates across services').check()
 await label('Include all active stores').check()
 await p.getByRole('cell',{name:'202',exact:true}).waitFor()
 await label('Sort agenda').selectOption('store')
 await label('Descending').check()
 await label('Search agenda').fill('101')
 await p.getByText(/Apply or reset the agenda search/).waitFor()
 assert.equal(await p.locator('a[href*="schedule-view?"][href*="format="]').count(),0)
 await button('Search agenda').click()
 await p.getByRole('cell',{name:'202',exact:true}).waitFor({state:'detached'})
 await p.getByText('01/10/2027: Brand Enhancement, Calibration, PMT',{exact:true}).waitFor()
 await button('Show schedule map').click()
 for(const [group,title] of [['all','All-in-One'],['bet','Brand Enhancement'],['calibration','Calibration'],['pmt','PMT']]){
   if(group!=='all') await label('Schedule group').selectOption(group)
   assert.equal(await label('Start date').inputValue(),'2027-01-01')
   assert.equal(await label('End date').inputValue(),'2027-01-31')
   const panel=p.locator('section.panel').filter({has:p.getByRole('heading',{name:title+' schedule',exact:true})})
   await panel.getByRole('cell',{name:'101',exact:true}).waitFor()
   if (group === 'all') assert.match(await panel.getByRole('link',{name:'Excel',exact:true}).getAttribute('href'),/search=101/)
   if(group==='bet') await label('Schedule problems only').check()
   if(group==='calibration') await label('Status').selectOption('Completed')
   await panel.getByRole('cell',{name:'101',exact:true}).waitFor()
   await p.locator('.leaflet-marker-pane .field-map-dot').first().waitFor()
   for(const [name,ext] of [['Excel','xlsx'],['CSV','csv'],['PDF','pdf']]){
     if(group!=='all'||ext!=='pdf') await download(panel.getByRole('link',{name,exact:true}),group+'.'+ext)
   }
 }
 await button('Manage run #1').click()
 await label('Published PMT plan').waitFor()
 assert.equal(await label('Published PMT plan').inputValue(),'1')
 await p.goBack()
 await button('Manage run #1').waitFor()
 assert.equal(await label('Schedule group').inputValue(),'pmt')
 assert.equal(await label('Start date').inputValue(),'2027-01-01')
 await button('Open PMT Scheduler').click()
 await p.getByRole('heading',{name:'PMT Scheduler',exact:true}).first().waitFor()
 assert.deepEqual(errors,[])
 await p.close()
 }
 }finally{await b.close()}
})().catch(error=>{console.error(error); process.exitCode=1})
