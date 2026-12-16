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
 await p.goto(origin + '/?page=Calibration&workspace=3')
 await p.locator('[name=identifier]').fill(user)
 await p.locator('[name=password]').fill('test-password')
 await button('Sign in').click()

 const download=async(control,file)=>{
   const [result]=await Promise.all([p.waitForEvent('download'),control.click()])
   await result.saveAs(require('node:path').join(process.env.FIELD_PLANNER_CAL_FIXTURE,user+'-'+file))
 }
 await p.getByRole('link',{name:'View Legacy Interface'}).waitFor()
 await label('Start date').fill('2027-01-11')
 await label('Schedule period').selectOption('custom')
 await label('End date').fill('2027-01-15')
 await label('Stores per day').fill('2')
 await require('./open_tools.cjs')(p,'Advanced Calibration options')
 await label('Routing start').selectOption('Assigned Base City')
 await label('Route direction').selectOption('closest to start')
 await button('Generate Calibration draft').click()
 await button('Show Calibration map').click()
 await p.locator('.leaflet-container').waitFor()
 await p.getByText(/Dashed lines show stop order/).waitFor()
 await p.locator('.leaflet-marker-pane').getByText('2',{exact:true}).waitFor()
 await button('Edit Calibration draft').click()
 await label('Date for store 101').fill('2027-01-12')
 await button('Close editor').click()
 assert.ok(await button('Draft Excel').isDisabled())
 if(user!=='member'){
   await button('Managed Calibration').click()
   await button('Workspace Calibration').click()
 }
 await p.getByText('Calibration settings',{exact:true}).click()
 assert.ok(await label('Start date').isHidden())
 await p.getByText('Calibration settings',{exact:true}).click()
 await button('Edit Calibration draft').click()
 assert.equal(await label('Date for store 101').inputValue(),'2027-01-12')
 p.once('dialog',d=>d.dismiss())
 await button('Discard stop changes').click()
 assert.equal(await label('Date for store 101').inputValue(),'2027-01-12')
 await label('Order for store 101').fill('1')
 await label('Status for store 101').selectOption('Rescheduled')
 await button('Apply Calibration draft edits').click()
 await p.getByRole('cell',{name:'Rescheduled',exact:true}).waitFor()
 for(const [name,file] of [['Draft Excel','draft.xlsx'],['Draft PDF','draft.pdf'],['Draft CSV','draft.csv'],
    ['Export Calibration route map','route.html'],['Export Calibration route CSV','route.csv']]){
   await download(button(name),file)
 }
 const name='Review '+user
 await label('Calibration schedule name').fill(name)
 assert.ok(await button('Publish Calibration schedule').isDisabled())
 await label('Confirm publishing the reviewed Calibration draft').check()
 await button('Publish Calibration schedule').click()
 await p.getByText(/Published Calibration schedule #/).waitFor()
 const run=label('Calibration schedule run')
 assert.ok((await run.locator('option:checked').innerText()).includes(name))
 if (user==='member') {
   const missing=new URL(p.url())
   missing.searchParams.set('run','123456789')
   await p.goto(missing.toString())
   await p.getByText(/The requested schedule is unavailable/).waitFor()
   assert.equal(await run.count(),0)
   await button('Browse available runs').click()
   await run.waitFor()
 }
 await p.reload()
 await p.getByText(/Calibration schedule history/).click()
 await label('Search Calibration history').fill('no-such-schedule')
 await p.getByText('No records match this view.').first().waitFor()
 await label('Search Calibration history').fill(name)
 await p.getByRole('button',{name:/Review run #/}).click()
 await label('Edit published Calibration stop').selectOption({index:2})
 assert.equal(await label('Published stop date').inputValue(),'2027-01-12')
 await label('Published stop date').fill('2027-01-13')
 await label('Published stop notes').fill(name)
 await button('Save published Calibration stop').click()
 await p.getByText('Published Calibration stop saved.').waitFor()
 await p.reload()
 await p.getByRole('cell',{name,exact:true}).waitFor()
 await p.getByText(/Last listed stop 2027-01-13/).waitFor()
 for(const [title,file] of [['Published Excel','published.xlsx'],['Published PDF','published.pdf']]){
   await download(p.getByRole('link',{name:title,exact:true}),file)
 }
 for(const kind of ['stop','schedule']){
   if(kind==='stop') await label('Edit published Calibration stop').selectOption({index:1})
   const title='Delete Calibration '+kind
   await p.locator('summary').filter({hasText:title}).click()
   assert.ok(await button(title).isDisabled())
   await label('Type DELETE to confirm '+title.toLowerCase()).fill('DELETE')
   await button(title).click()
   await p.getByText(new RegExp('Calibration '+kind+' deleted')).waitFor()
 }
 await p.reload()
 await p.getByText('No Calibration schedules have been published yet.').waitFor()
 assert.deepEqual(errors,[])
 await p.close()
 }
 }finally{await b.close()}
})().catch(error=>{console.error(error); process.exitCode=1})
