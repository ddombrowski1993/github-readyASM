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
 await p.goto(origin + '/?page=Employees&workspace=3')
 await p.locator('[name=identifier]').fill(user)
 await p.locator('[name=password]').fill('test-password')
 await button('Sign in').click()

 const download=async(control,file)=>{
   const [result]=await Promise.all([p.waitForEvent('download'),control.click()])
   await result.saveAs(require('node:path').join(process.env.FIELD_PLANNER_EMPLOYEE_FIXTURE,user+'-'+file))
 }
 const name='Imported '+user
 async function scan(header='Employee Name'){
   await button('Review employee workbook').click()
   await label('Employee workbook').setInputFiles({name:'fixture.csv',mimeType:'text/csv',
     buffer:Buffer.from(header+',Employee Number,Phone\n'+name+',E'+width+',555-0141\n')})
   await button('Scan workbook').click()
   const mapping=p.locator('details').filter({has:p.locator('summary',{hasText:'Advanced column mapping'})})
   await mapping.waitFor()
   if(!await mapping.evaluate(d=>d.open))await mapping.locator(':scope > summary').click()
 }
 await scan()
 const temporary=process.env.FIELD_PLANNER_TEMPORARY_MAPPING_FIXTURE==='1'
 await p.getByRole('link',{name:temporary?'Open remaining legacy workflow':'View Legacy Interface'}).waitFor()
 await label('Mapping name').fill('Vendor '+user)
 await button('Save workbook mapping').click()
 await p.getByText(temporary?/Mapping saved on this server only/:'Workbook mapping saved for this workspace.').waitFor()
 await p.reload()
 await scan('Full Name')
 await require('./mapping_backup.cjs')(p,user,'employee')
 await label('Saved mapping').selectOption('Vendor '+user)
 await button('Apply saved mapping').click()
 await p.getByText(/Some saved columns are missing/).waitFor()
 assert.ok(await button('Import employees').isDisabled())
 assert.equal(await label('Full name').inputValue(),'')
 await label('Full name').selectOption('Full Name')
 await button('Update preview').click()
 await p.getByText(/Some saved columns are missing/).waitFor({state:'hidden'})
 await label('Default role when blank').selectOption('Calibration')
 await button('Import employees').click()
 await p.getByText(/1 created, 0 updated/).waitFor()
 await p.reload()
 await label('Search employees…').fill(name)
 await p.getByText('1 results',{exact:true}).waitFor()
 await p.getByRole('cell',{name,exact:true}).waitFor()
 await download(p.getByRole('link',{name:'Download Excel',exact:true}),'employees.xlsx')
 await button('Reset directory filters').click()
 assert.equal(await label('Search employees…').inputValue(),'')
 assert.deepEqual(errors,[])
 await p.close()
 }
 }finally{await b.close()}
})().catch(error=>{console.error(error); process.exitCode=1})
