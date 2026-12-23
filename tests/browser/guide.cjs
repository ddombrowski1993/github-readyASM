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
 const content=require('../../prototype/src/helpContent.json')
 for(const page of ['Help','Manager Playbook']){
   const url=origin+'/?page='+encodeURIComponent(page)+'&workspace=3'
   await p.goto(url)
   if(page==='Help'){
     await p.locator('[name=identifier]').fill(user)
     await p.locator('[name=password]').fill('test-password')
     await button('Sign in').click()
   }
   const search=label('Search the guide…')
   await search.waitFor()
   await p.waitForURL(current => current.searchParams.get('page') === 'Help')
   await p.getByRole('heading',{name:'Help & How To'}).waitFor()
   const sections=p.locator('details.help-section')
   const allowed=content.sections.filter(section=>!(user==='member' && section.module==='Manager tools') &&
     !(user!=='admin' && ['Admin controls','Settings'].includes(section.module)))
   assert.equal(await sections.count(),allowed.length)
   if(page==='Help'){
     await label('Written guides').selectOption({label:'Assignments'})
     assert.equal(await p.locator('details.help-section[open] summary:focus').innerText(),'Assignments')
     await label('Training videos').selectOption({label:'Getting Started'})
     assert.equal(await p.locator('h3:focus').innerText(),'Getting Started')
   }
   if(page==='Manager Playbook' && user!=='member') await p.getByText(/Managers compare authorized workspaces/).waitFor()
   for(const [index,source] of allowed.entries()){
     const section=sections.nth(index)
     if(!await section.evaluate(el=>el.open)) await section.locator('summary').click()
     const rendered=await section.locator('p,h3').allInnerTexts()
     assert.deepEqual(rendered,source.items.map(row=>(row.heading||[row.title,row.text].filter(Boolean).join(' · ')).replaceAll('**','')))
   }
   await search.fill('No such fixture')
   await p.getByText('No instructions match your search.').waitFor()
   await search.fill('Use BET Scheduler')
   assert.equal(await sections.count(),1)
   for(const [title,destination] of Object.entries({Assignments:'Areas & Maps','PMT Changes':'Employees',
       Schedules:'View Schedule',Reports:'Report generation',Imports:'Stores','Schedule Changes':'BET Scheduler','Follow-Ups':'Follow-Ups'})){
     await search.fill(title)
     await sections.filter({has:p.getByText(title,{exact:true}).and(p.locator('summary'))}).getByRole('button',{name:/^Open /}).click()
     await p.waitForURL(current=>current.searchParams.get('page')===destination&&current.searchParams.get('workspace')==='3')
     await p.goto(url)
   }
 }
 await p.goto(origin+'/?workspace=3&page=Employees&view=add')
 await label('First name').fill('Keep this')
 await button('Help on this page').click()
 await p.getByRole('dialog',{name:'Help for Employees & Teams'}).waitFor()
 await p.keyboard.press('Escape')
 await p.getByRole('dialog').waitFor({state:'hidden'})
 assert.equal(await label('First name').inputValue(),'Keep this')
 assert(await button('Help on this page').evaluate(el=>document.activeElement===el))
 assert.deepEqual(errors,[])
 await p.close()
 }
 }finally{await b.close()}
})().catch(error=>{console.error(error); process.exitCode=1})
