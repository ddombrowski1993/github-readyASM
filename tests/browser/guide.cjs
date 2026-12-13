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
   await p.getByRole('heading',{name:'Help / How To'}).waitFor()
   const sections=p.locator('details.help-section')
   assert.equal(await sections.count(),content.sections.length)
   for(const [index,source] of content.sections.entries()){
     const section=sections.nth(index)
     await section.locator('summary').click()
     const rendered=await section.locator('p,h3').allInnerTexts()
     assert.deepEqual(rendered,source.items.map(row=>(row.heading||[row.title,row.text].filter(Boolean).join(' · ')).replaceAll('**','')))
   }
   await search.fill('No such fixture')
   await p.getByText('No instructions match your search.').waitFor()
   await search.fill('Use Brand Enhancement Scheduler')
   assert.equal(await sections.count(),1)
   for(const [title,destination] of Object.entries({Assignments:'Areas & Maps','PMT Changes':'PMT Monthly Scheduler',
       Schedules:'View Schedule',Reports:'Report generation',Imports:'Stores','Schedule Changes':'BET Scheduler','Follow-Ups':'Follow-Ups'})){
     await search.fill(title)
     await sections.filter({has:p.getByText(title,{exact:true}).and(p.locator('summary'))}).getByRole('button',{name:'Open workflow'}).click()
     await p.waitForURL(current=>current.searchParams.get('page')===destination&&current.searchParams.get('workspace')==='3')
     await p.goto(url)
   }
 }
 assert.deepEqual(errors,[])
 await p.close()
 }
 }finally{await b.close()}
})().catch(error=>{console.error(error); process.exitCode=1})
