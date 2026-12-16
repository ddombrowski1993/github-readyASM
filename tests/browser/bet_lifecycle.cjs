const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const port = Number(process.argv[2])
assert.ok(Number.isInteger(port) && port > 0 && port <= 65535)
const origin = 'http://127.0.0.1:' + port
;(async()=>{
 const b=await chromium.launch()
 try{
 for(const [width,user,day] of [[390,'member','2027-01-11'],[1440,'manager','2027-01-19'],[1280,'admin','2027-01-25']]){
 const p=await b.newPage({viewport:{width,height:850},isMobile:width<500,hasTouch:width<500})
 const errors=[]
 p.on('pageerror',e=>errors.push(e.message))
 p.setDefaultTimeout(20000)
 const label=s=>p.getByLabel(s,{exact:true}), button=name=>p.getByRole('button',{name,exact:true})
 await p.route('https://tile.openstreetmap.org/**',r=>r.abort())
 await p.goto(origin + '/?page=BET+Scheduler&workspace=3')
 await p.locator('[name=identifier]').fill(user)
 await p.locator('[name=password]').fill('test-password')
 await button('Sign in').click()

 const download=async(control,file)=>{
   const [result]=await Promise.all([p.waitForEvent('download'),control.click()])
   await result.saveAs(require('node:path').join(process.env.FIELD_PLANNER_BET_FIXTURE,user+'-'+file))
 }
 if(user!=='member') await label('Brand Enhancement team').selectOption({label:user})
 if(user==='member'){
   await label('Brand Enhancement team').selectOption({label:'manager'})
   await require('./open_tools.cjs')(p,'Advanced BET options')
   await label('Build a manual map route').check()
   await button('Load eligible stores').click()
   await button('Clear manual route').waitFor()
   p.once('dialog',d=>d.dismiss())
   await button('Clear manual route').click()
   assert.ok(await button('Clear manual route').isEnabled())
   await label('Build a manual map route').uncheck()
   await label('Brand Enhancement team').selectOption({index:0})
 }
 await label('First work day').fill(day)
 await label('Last work day').fill(day)
 await p.getByText('BET settings',{exact:true}).click()
 assert.ok(await label('First work day').isHidden())
 await p.getByText('BET settings',{exact:true}).click()
 assert.equal(await label('First work day').inputValue(),day)
 await button('Generate BET draft').click()
 await button('Show BET draft map').click()
 await p.locator('.leaflet-marker-pane').getByText('2',{exact:true}).waitFor()
 for(const [name,file] of [['Draft Excel','draft.xlsx'],['Draft PDF','draft.pdf'],['Full draft CSV','draft.csv'],
    ['Draft map HTML','route.html'],['Draft route CSV','route.csv']]){
   await download(button(name),file)
 }
 await label('Schedule name').fill('BET '+user)
 await label('Confirm publishing the reviewed BET draft').check()
 await button('Publish BET schedule').click()
 await p.getByText(/Published 2 Brand Enhancement/).waitFor()
 if(user==='member'){
   await label('Brand Enhancement team').selectOption({label:'manager'})
   await require('./open_tools.cjs')(p,'Advanced BET options')
   await label('Build a manual map route').check()
   await button('Clear manual route').waitFor()
   assert.ok(await button('Clear manual route').isEnabled())
   p.once('dialog',d=>d.accept())
   await button('Clear manual route').click()
   await label('Build a manual map route').uncheck()
   await label('Brand Enhancement team').selectOption({index:0})
 }
 await p.getByText('Weather, call-off or manual adjustment').click()
 const deferredReason = label('BET adjustment reason').locator('option',{hasText:'Deferred Work Orders Completed Instead'})
 await label('BET adjustment reason').waitFor()
 assert.equal(await deferredReason.count(),1)
 if(user==='admin'){
   const endpoint=origin+'/api/modules'
   let previous=(await (await p.request.get(endpoint)).json()).choices
   for(const enabled of [false,true]){
     const changed=await p.request.post(endpoint,{headers:{Origin:origin},data:{module:'Deferred Work Orders',enabled,previous}})
     assert.equal(changed.status(),200)
     previous=(await changed.json()).choices
     await p.reload()
     await p.getByText('Weather, call-off or manual adjustment').click()
     await label('BET adjustment reason').waitFor()
     assert.equal(await deferredReason.count(),Number(enabled))
   }
 }
 await label('Affected BET date').fill(day)
 const mark='Mark selected stops Not Completed'
 await label('BET adjustment reason').selectOption(mark)
 await p.getByRole('checkbox',{name:/Stop 1 · Store/}).check()
 await p.getByRole('checkbox',{name:/Stop 2 · Store/}).check()
 assert.equal(await label('Target BET date').count(),0)
 assert(await button(mark).isDisabled())
 await p.getByRole('textbox',{name:'Schedule adjustment notes'}).fill('Road closure')
 await label('Confirm adjust for BET '+user).check()
 await button(mark).click()
 await p.getByText('2 stops marked Not Completed. Dates unchanged.').waitFor()
 await p.reload()
 await p.getByText('Edit a saved BET stop').click()
 await label('Filter stop date').fill(day)
 await label('Filter stop status').selectOption('Scheduled')
 await p.getByText('0 of 2 stops').waitFor()
 await label('Filter stop status').selectOption('Not Completed')
 await p.getByText('2 of 2 stops').waitFor()
 await label('BET stop to edit').selectOption({index:1})
 assert.equal(await p.getByRole('textbox',{name:'BET stop notes'}).inputValue(),'Road closure')
 assert.equal(await label('BET stop date').inputValue(),day)
 await label('BET stop status').selectOption('Completed')
 await button('Save BET stop').click()
 await p.getByText('BET stop saved.').waitFor()
 await p.reload()
 await p.getByText('Edit a saved BET stop').click()
 await label('Filter stop status').selectOption('Completed')
 await p.getByText('1 of 2 stops').waitFor()
 for(const [title,file] of [['Schedule Excel','published.xlsx'],['Change Log Excel','history.xlsx'],['Daily Summary Excel','daily.xlsx']]){
   await download(p.getByRole('link',{name:title,exact:true}),file)
 }
 if(width<500) await button('Open navigation').click()
 await button('Undo last change').click()
 await p.getByText(/Only records changed by this action will be restored/).waitFor()
 await label('Type UNDO to confirm').fill('UNDO')
 await button('Run undo').click()
 await p.getByText(/Restored the reviewed workspace/).waitFor()
 await p.reload()
 await p.getByText('Edit a saved BET stop').click()
 await label('Filter stop status').selectOption('Not Completed')
 await p.getByText('2 of 2 stops').waitFor()
 assert.deepEqual(errors,[])
 await p.close()
 }
 }finally{await b.close()}
})().catch(error=>{console.error(error); process.exitCode=1})
