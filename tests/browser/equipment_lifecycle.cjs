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
 await p.goto(origin + '/?page=equipment&workspace=3')
 await p.locator('[name=identifier]').fill(user)
 await p.locator('[name=password]').fill('test-password')
 await button('Sign in').click()

 const panel=name=>p.locator('section.panel').filter({has:p.getByRole('heading',{name,exact:true})}).last()
 const upload=panel('Import equipment workbook')
 await upload.locator('summary').first().click()
 const base={member:5000,manager:6000,admin:7000}[user]
 for(const i of [1,2]){
   const csv='7-11 ID,Work Order,WO Description,Assigned Tech,ASM,RSM,Director,Functional Status\n101,'+(base+i)+',2027 1st half bean-to-cup PM,Field Technician,Area '+user+',Regional Manager,Director,Accepted\n'
   await upload.locator('input[type=file]').setInputFiles({name:'schedule.csv',mimeType:'text/csv',buffer:Buffer.from(csv)})
   await button('Validate workbook').click()
   await upload.getByText(/Detected cycle 2027 H1/).waitFor()
   await upload.getByRole('columnheader',{name:'Directors'}).waitFor()
   await label('As-of date').fill('2027-02-0'+i)
   await button('Import snapshot').click()
   await p.getByRole('cell',{name:String(base+i),exact:true}).waitFor()
 }
 await button('Import snapshot').click()
 await p.getByText(/This snapshot was already imported/).waitFor()
 await label('Snapshot').selectOption({index:1})
 await p.getByRole('cell',{name:String(base+1),exact:true}).waitFor()
 await button('Return to active snapshot').click()
 await button('About Completion').click()
 await p.locator('.fp-tip').getByText(/Cancelled and other statuses/).waitFor()
 await button('Watch tutorial · Video 30').click()
 await p.locator('dialog video').waitFor()
 await button('Close Help').click()
 await p.getByRole('cell',{name:String(base+2),exact:true}).waitFor()
 await label('Reporting cycle').selectOption('2027-H1')
 await p.getByText('WO-open',{exact:true}).waitFor()
 const stale=p.getByText('WO-open',{exact:true})
 let release
 const gate=new Promise(resolve=>{release=resolve})
 const next=p.waitForRequest(r=>r.url().includes('/equipment/') && new URL(r.url()).searchParams.has('asm'))
 await p.route('**/equipment/*?*asm=*',async r=>{await gate;await r.continue()},{times:1})
 await label('ASM').selectOption({index:1})
 await next
 try {
   await p.getByText('Updating reporting scope…',{exact:true}).waitFor()
   assert.ok(!await stale.isVisible())
 } finally { release() }
 await stale.waitFor()
 await button('Back to all teams').click()
 await stale.waitFor()
 await p.reload()
 await p.getByText('WO-open',{exact:true}).waitFor()
 assert.equal(await label('Reporting cycle').inputValue(),'2027-H1')
 await button('Open latest dataset').click()
 await p.getByRole('cell',{name:String(base+2),exact:true}).waitFor()
 await p.reload()
 await p.getByRole('cell',{name:String(base+2),exact:true}).waitFor()
 assert.equal(await label('Dataset scope').inputValue(),JSON.stringify(['ASM-only report','area '+user]))
 const menu=p.getByRole('navigation',{name:'Equipment reporting sections'})
 const jump=name=>menu.getByRole('button',{name,exact:true}).click()
 const legacy=p.getByRole('link',{name:'View Legacy Interface'})
 const target=new URL(await legacy.getAttribute('href'),origin)
 assert.equal(target.pathname,'/legacy/PM_Work_Order_Analytics')
 assert.deepEqual(Object.fromEntries(target.searchParams),{fp_page:'equipment',fp_workspace:'3',
   fp_snapshot:await label('Snapshot').inputValue(),fp_view:'overview'})
 await jump('Snapshot comparison')
 await label('Comparison snapshot').selectOption({index:1})
 const history=p.locator('#equipment-history')
 await history.getByRole('columnheader',{name:'Eligible',exact:true}).waitFor()
 assert.equal(await history.getByRole('cell',{name:'0.0%',exact:true}).count() >= 2,true)
 await history.getByRole('heading',{name:'Since last report'}).waitFor()
 await label('Compare by').selectOption('Stores')
 await label('Credit perspective').selectOption('Completed by')
 await history.getByText(/Completed by unknown/).waitFor()
 await label('Credit perspective').selectOption('Assigned workload')
 await button('More columns').click()
 await history.getByRole('button',{name:'Sort by Transferred in'}).click()
 await label('Comparison technician').selectOption('Field Technician')
 await history.getByText('ASM rank changes').waitFor()
 await jump('Help & build')
 await p.getByText('Field Planner build: abcdef123456',{exact:true}).waitFor()
 for(const [section,endpoint] of [
   ['Team & technician analysis','team'],['Performance comparison','performance'],
   ['Schedule & store progress','planned'],['Incomplete stores & work orders','incomplete'],
   ['Outstanding equipment','outstanding'],['Generate reports','report']
 ]){
   const [response]=await Promise.all([
     p.waitForResponse(r=>new URL(r.url()).pathname.endsWith('/'+endpoint)),
     jump(section)
   ])
   assert.equal(response.status(),200,section)
   assert.equal(await p.evaluate(()=>document.activeElement.tagName),'SUMMARY')
 }
 for(const [section,target] of [['Snapshot comparison','history'],['Schedule references','references'],
   ['Import workbook','import'],['Work orders','orders'],['Overview','overview']]){
   await jump(section)
   assert.equal(await p.evaluate(()=>document.activeElement.closest('[id^=equipment-]')?.id),'equipment-'+target)
 }
 const sourceLabels=['Reporting schedule','Technician analysis schedule','Incomplete store schedule source',
   'Outstanding schedule source','Equipment report schedule source','Schedule source']
 const selected=async value=>{
   for(const name of sourceLabels){
     const select=label(name)
     try { await select.waitFor({timeout:45000}) }
     catch (error) {
       console.error(user,name,value,await p.getByRole('alert').allTextContents(),errors)
       throw error
     }
     assert.equal(await select.inputValue(),value,name)
   }
 }
 await selected('1')
 await label('Schedule source').selectOption('none')
 await selected('none')
 await button('Use recommended schedule').click()
 await selected('1')
 await label('Reporting schedule').selectOption('none')
 await selected('none')
 await label('Snapshot').selectOption({index:1})
 await p.getByRole('cell',{name:String(base+1),exact:true}).first().waitFor()
 await label('Reporting schedule').waitFor()
 assert.equal(await label('Reporting schedule').inputValue(),'none')
 await button('Back to all teams').click()
 assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth))
 assert.deepEqual(errors,[])
 console.error(user,width,'import and schedule switching passed')
 await p.close()
 }
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
