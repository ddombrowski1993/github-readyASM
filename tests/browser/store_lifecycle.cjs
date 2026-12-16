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
 await p.goto(origin + '/?page=Stores&workspace=3')
 await p.locator('[name=identifier]').fill(user)
 await p.locator('[name=password]').fill('test-password')
 await button('Sign in').click()

 const download=async(control,file)=>{
   const [result]=await Promise.all([p.waitForEvent('download'),control.click()])
   await result.saveAs(require('node:path').join(process.env.FIELD_PLANNER_STORE_FIXTURE,user+'-'+file))
 }
 const number={member:'3001',manager:'3002',admin:'3003'}[user]
 const row=number+',Sample '+user+',Dallas,TX,32.9,-96.8\n'
 async function scan(header='Store Number'){
   await button('Import Stores').click()
   await label('Store workbook').setInputFiles({name:'fixture.csv',mimeType:'text/csv',buffer:Buffer.from(header+',Store Name,City,State,Latitude,Longitude\n'+row+row)})
   const advanced=p.getByText('Advanced column mapping',{exact:true})
   await advanced.waitFor()
   if(!await label('Mapping name').isVisible()) await advanced.click()
   await label('Mapping name').waitFor()
 }
 await button('ASM Ownership').click()
 await p.getByText(/Send a direct transfer/).waitFor()
 if(user==='member') assert.equal(await p.getByRole('combobox',{name:'Store scope',exact:true}).count(),0)
 else {
   await p.getByRole('combobox',{name:'Store scope',exact:true}).selectOption('all')
   await p.getByRole('heading',{name:'Stores across managed areas'}).waitFor()
   await label('Search store number').fill('101')
   await p.getByRole('cell',{name:'Field Technician',exact:true}).first().waitFor()
   assert.equal(await button('+ Add Store').count(),0)
   const owner=await p.getByRole('combobox',{name:'Store scope',exact:true}).locator('option[value^="area:"]').first().getAttribute('value')
   await p.getByRole('combobox',{name:'Store scope',exact:true}).selectOption(owner)
   assert.equal(await p.getByRole('combobox',{name:'Store scope',exact:true}).inputValue(),owner)
   await p.getByRole('combobox',{name:'Store scope',exact:true}).selectOption('local')
 }
 await scan()
 await label('Mapping name').fill('Vendor '+user)
 if(process.env.FIELD_PLANNER_MAPPING_UNAVAILABLE==='1'){
   await p.getByRole('link',{name:'Open remaining legacy workflow'}).waitFor()
   await p.getByText(/Database mappings are unavailable/).waitFor()
   assert(await button('Save workbook mapping').isDisabled())
   await button('Import stores').click()
   await p.getByRole('region',{name:'Import results'}).waitFor()
   await p.reload()
   await button('Import Stores').waitFor()
   assert.deepEqual(errors,[])
   await p.close()
   continue
 }
 await button('Save workbook mapping').click()
 const temporary=process.env.FIELD_PLANNER_TEMPORARY_MAPPING_FIXTURE==='1'
 await p.getByRole('link',{name:temporary?'Open remaining legacy workflow':'View Legacy Interface'}).waitFor()
 await p.getByText(temporary?/Mapping saved on this server only/:'Workbook mapping saved for this workspace.').waitFor()
 await p.reload()
 await scan('Site Number')
 await require('./mapping_backup.cjs')(p,user,'store')
 await label('Saved mapping').selectOption('Vendor '+user)
 await button('Apply saved mapping').click()
 await p.getByText(/Some saved columns are missing/).waitFor()
 assert.ok(await button('Import stores').isDisabled())
 assert.ok(await button('Download review CSV').isDisabled())
 await label('Store number').selectOption('Site Number')
 await button('Update preview').click()
 await p.getByText(/Some saved columns are missing/).waitFor({state:'hidden'})
 await download(button('Download review CSV'),'review.csv')
 await label('Replace active store list').check()
 const impact=p.getByRole('region',{name:'Active stores absent from workbook'})
 await impact.getByRole('cell',{name:'101',exact:true}).waitFor()
 await impact.getByRole('cell',{name:'PMT, BET',exact:true}).waitFor()
 await download(button('Download all affected stores'),'deactivation.xlsx')
 assert.ok(await button('Import stores').isDisabled())
 await label('Replace active store list').uncheck()
 if(user==='member' && !temporary) {
   await p.route('**/store-import/apply?*',async route=>{
     const response=await route.fetch()
     assert(response.ok())
     await route.abort()
   },{times:1})
   await button('Import stores').click()
   await p.getByText(/Import outcome unknown/).waitFor()
   assert(await button('Import stores').isDisabled())
   await p.reload()
   await p.goto(new URL('/?workspace=3&page=dashboard',p.url()).toString())
   await button('Check store import').click()
   await button('Check import result').click()
   await p.getByText(/Import confirmed · 1 created/).waitFor()
 } else {
   await button('Import stores').click()
   const report=p.getByRole('region',{name:'Import results'})
   await report.getByText('Import details').click()
   await report.getByText('Duplicates').waitFor()
   assert.equal(await button('Import stores').count(),0)
 }
 await p.reload()
 await p.getByRole('row').filter({hasText:'Sample '+user}).getByRole('button',{name:'Edit'}).click()
 await label('Store name').fill('Edited '+user)
 await button('Save store').click()
 const cell=p.getByRole('cell',{name:'Edited '+user,exact:true})
 await cell.waitFor()
 await p.reload()
 await cell.waitFor()
 await require('./open_tools.cjs')(p,'More filters')
 await label('City').selectOption('Dallas')
 await label('Search stores…').fill(number)
 await p.getByText('1 results',{exact:true}).waitFor()
 for(const [name,ext] of [['Download Excel','xlsx'],['Download CSV','csv']]){
   await download(p.getByRole('link',{name,exact:true}),'list.'+ext)
 }
 await label('Search stores…').fill('no matching fixture')
 await p.getByText('No matching records.').waitFor()
 await button('Reset directory filters').click()
 await cell.waitFor()
 assert.equal(await label('City').inputValue(),'')
 assert.equal(await label('Search stores…').inputValue(),'')
 assert.deepEqual(errors,[])
 await p.close()
 }
 }finally{await b.close()}
})().catch(error=>{console.error(error); process.exitCode=1})
