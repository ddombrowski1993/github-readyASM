const {chromium}=require('playwright')
const assert=require('node:assert/strict')
;(async()=>{
 const b=await chromium.launch({args:['--no-sandbox']})
 try{
 for(const [width,user] of [[390,'member'],[390,'manager'],[1450,'manager'],[1280,'admin']]){
 const p=await b.newPage({viewport:{width,height:850},isMobile:width<500,hasTouch:width<500})
 const errors=[]
 p.on('pageerror',e=>errors.push(e.message))
 p.setDefaultTimeout(8000)
 const label=s=>p.getByLabel(s,{exact:true}), button=name=>p.getByRole('button',{name,exact:true})
 await p.route('https://tile.openstreetmap.org/**',r=>r.abort())
 await p.goto('http://127.0.0.1:'+Number(process.argv[2])+'/?page=Manager+tools&workspace=3')
 await p.locator('[name=identifier]').fill(user)
 await p.locator('[name=password]').fill('test-password')
 await button('Sign in').click(); if(user!=='member')await p.getByText('Managed operations',{exact:true}).waitFor()
 if(user==='member'){
  await p.getByText('Operations overview',{exact:true}).waitFor()
  assert.equal(await button('Compare managed areas').count(),0)
  assert.equal(await p.getByText('Managed operations',{exact:true}).count(),0)
  assert.deepEqual(errors,[])
  console.log(user,width,"manager page denied"); await p.close()
  continue
 }
 const landing=async()=>{
   await button('Compare managed areas').click()
   await label('Reporting manager').waitFor()
 }
 const back=async()=>{
   await p.goto('http://127.0.0.1:'+Number(process.argv[2])+'/?page=Manager+tools&workspace=3')
   await label('Reporting manager').waitFor()
 }
 await label('Reporting manager').waitFor()
 await p.getByText(/1 remaining this week/).first().waitFor()
 assert.match(await p.getByRole('button',{name:/Active stores/i}).first().innerText(),/\b2\b/)
 await p.getByText('Managed area comparison',{exact:true}).waitFor()
 const pmt=p.locator('.weekly-service').filter({has:p.getByRole('heading',{name:'PMT this month',exact:true})})
 assert.match(await pmt.innerText(),/of scheduled stops completed/)
 assert.match(await pmt.innerText(),/Carryover in schedule backlog · \d+/)
 const explanation=pmt.getByText('How to read PMT counts',{exact:true})
 const source=pmt.getByText(/Carryover, Not Completed or Skipped/)
 assert.equal(await source.isVisible(),false)
 await explanation.press('Enter')
 await source.waitFor()
 assert.match(await pmt.innerText(),/cancelled PM orders separately/)
 await explanation.press('Enter')
 assert.equal(await source.isVisible(),false)
 await button('Find an area').click()
 const areaSearch=label('Find area or manager…')
 await areaSearch.fill('member')
 await label('Area ranking').selectOption('Most unfinished')
 await label('Comparison columns').selectOption('PMT progress')
 await p.getByRole('columnheader',{name:'PMT carryover in schedule backlog',exact:true}).waitFor()
 await button('Map all stores').click()
 const breakdown = p.getByRole('group',{name:'Active store records before filters'})
 await breakdown.waitFor()
 assert.deepEqual(await breakdown.locator('b').allTextContents(),['Unavailable',user==='admin'?'3':'2',user==='admin'?'3':'2'])
 const map = p.getByRole('region',{name:'Managed stores by area'})
 await map.locator('.leaflet-marker-icon[title="Store 101"]').first().waitFor()
 assert.ok(await map.evaluate(el=>el.clientHeight>250 && el.getBoundingClientRect().top<innerHeight))
 await p.locator('a[href*="managed-map?"][href*="include_own=1"][href*="format=xlsx"]').waitFor()
 await button('Back to comparison').click()
 assert.equal(await areaSearch.inputValue(),'member')
 assert.equal(await label('Area ranking').inputValue(),'Most unfinished')
 assert.equal(await label('Comparison columns').inputValue(),'PMT progress')
 await areaSearch.clear()
 await label('Comparison columns').selectOption('Operations')
 await p.getByText('Monthly PMT store coverage',{exact:true}).click()
 await label('Coverage through').fill('2034-04')
 await p.getByRole('button',{name:/2034-03 · 1 of 1 completed/}).click()
 await p.getByText('Stores with both completed and unfinished visits',{exact:false}).waitFor()
 await p.getByText(/Earlier months use the current reporting structure/).waitFor()
 assert.equal(await label('Coverage through').inputValue(),'2034-03')
 await p.getByText('Off today · 1 active · 2 attendance events',{exact:true}).waitFor()
 await p.getByRole('columnheader',{name:'Attendance events today'}).waitFor()
 assert.equal(await button('Open area').count(),user==='manager'?1:2)
 assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
 if(user==='admin'){
  await label('Reporting manager').selectOption('2')
  await button('Open area').waitFor()
  assert.equal(await label('Area ranking').inputValue(),'Highest completion')
  assert.equal(await button('Open area').count(),1)
  for(const [name,group,status] of [['View Brand today','Brand Enhancement','Scheduled or in progress'],
     ['View Calibration completed','Calibration','Completed'],['View monthly PMT stops','PMT','']]){
    const response=p.waitForResponse(r=>new URL(r.url()).pathname==='/api/managed-schedules')
    await button(name).click()
    const params=new URL((await response).url()).searchParams
    assert.equal(params.get('reporting_manager'),'2')
    assert.equal(params.get('work_type'),group)
    assert.equal(params.get('status'),status)
    const span=(Date.parse(params.get('end'))-Date.parse(params.get('start')))/86400000
    assert(group==='PMT'?span>=27&&span<=30:span===(status==='Completed'?6:0))
    await button('Back to comparison').click()
  }
  for (const [name, endpoint] of [[/Active stores/,'stores'],[/Active employee records/,'employees'],
      [/Off today/,'attendance'],[/Schedule problems/,'schedules'],[/Open follow-ups/,'followups'],
      [/Deferred WOs available/,'deferred']]) {
    const response=p.waitForResponse(r=>new URL(r.url()).pathname==='/api/managed-'+endpoint)
    await p.getByRole('button',{name}).first().click()
    if (endpoint==='stores') {
      await p.getByRole('region',{name:'Managed stores by area'}).waitFor()
      await p.locator('.leaflet-marker-icon[title="Store 101"]').first().waitFor()
      await p.getByText('1 of 2 matching stores mapped · 1 without usable coordinates').waitFor()
      await p.locator('a[href*="managed-map?"][href*="reporting_manager=2"][href*="format=xlsx"]').waitFor()
      assert.equal(await breakdown.count(),0)
      await button('View store directory').click()
      await p.getByText('Managed store records',{exact:true}).waitFor()
    }
    const result=await response
    assert.equal(result.status(),200)
    assert.equal(new URL(result.url()).searchParams.get('reporting_manager'),'2')
    if (endpoint==='attendance') {
      await p.getByText(/Active staff count once/).waitFor()
      await label('Managed attendance start').fill('2020-01-01')
      await p.getByText('Select a date range up to one year.').waitFor()
      await label('Managed attendance through').fill('2020-01-31')
      await p.getByText('Today is outside the selected dates.').waitFor()
      await button('Month to date').click()
      await p.getByText(/Active staff count once/).waitFor()
    }
    if (['stores','employees','attendance','schedules'].includes(endpoint)) {
      await p.locator('a[href*="managed-'+endpoint+'?"][href*="reporting_manager=2"][href*="format=xlsx"]').waitFor()
    }
    await button('Back to comparison').click()
    assert.equal(await label('Reporting manager').inputValue(),'2')
  }
  await button('Managed weather').click()
  await p.locator('a[href*="weather?"][href*="reporting_manager=2"][href*="format=xlsx"]').waitFor()
  assert(!((await p.locator('body').innerText()).includes('Outside Erie')))
  await button('Reset weather filters').click()
  await button('Back to comparison').click()
  await button('Manager roll-up report').click()
  assert.equal(await label('Report type').inputValue(),'Manager Roll-Up')
  await button('Generate report').click()
  const [nestedFile,response]=await Promise.all([p.waitForEvent('download'),
    p.waitForResponse(r=>r.url().includes('/reports/xlsx?reporting_manager=2')),button('Download Excel').click()])
  assert.equal(response.status(),200)
  assert.match(nestedFile.suggestedFilename(),/\.xlsx$/)
  await button('Back to comparison').click()
  await button('All managed areas').click()
  await button('Manager roll-up report').waitFor()
 }
 await button('Find an area').click()
 await p.locator('#managed-comparison input:focus').waitFor()
 await label('Area ranking').selectOption('Most scheduled')
 await label('Find area or manager…').fill('member')
 for (const section of ['Schedule health','PMT progress','Field teams','Store coverage','Managed area breakdown']){
  await label('Comparison columns').selectOption(section)
  assert.equal(await button('Open area').count(),1)
 }
 await p.getByRole('columnheader',{name:'Calibration Techs With Zero Stores'}).waitFor()
 assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
 await button('Open area').click()
 await p.getByText('Operations overview',{exact:true}).waitFor()
 assert.equal(await label('Workspace').inputValue(),'3')
 await landing()
 for (const [target,title] of [[/Off today/,'Managed attendance'],[/Schedule problems/,'Managed schedule'],[/Open follow-ups/,'Managed follow-ups'],[/Deferred WOs available/,'Managed deferred work'],[/Active stores/,'Stores across managed areas'],[/Active employee records/,'Employees across managed areas'],[/Manage account claims/,'User account claims']]){
  await p.getByRole('button',{name:target}).first().click()
  await p.getByText(title,{exact:true}).first().waitFor()
  assert.ok(!p.url().includes('/legacy'))
  if (title==='Stores across managed areas') {
    await p.getByRole('region',{name:'Managed stores by area'}).waitFor()
    await p.locator('.leaflet-marker-icon[title="Store 101"]').first().waitFor()
    assert.equal(await label('Workspace').inputValue(),'3')
    assert.equal(await p.getByText(/workspace (?:data is temporarily |is )?unavailable/i).count(),0)
    await button('Back to comparison').click()
    await p.getByText('Managed area comparison',{exact:true}).waitFor()
  }
  await back()
 }
 await button('Manager roll-up report').click()
 assert.equal(await label('Report scope').inputValue(),'managed')
 assert.equal(await label('Report type').inputValue(),'Manager Roll-Up')
 await button('Generate report').click()
 const [result]=await Promise.all([p.waitForEvent('download'),button('Download Excel').click()])
 assert.equal(require('fs').readFileSync(await result.path()).subarray(0,2).toString(),'PK')
 assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
 assert.deepEqual(errors,[])
 await p.goto('http://127.0.0.1:'+Number(process.argv[2])+'/?page=Stores&workspace=3')
 await button('Map all stores').click()
 await map.locator('.leaflet-marker-icon[title="Store 101"]').first().waitFor()
 await button('Close store map').click()
 assert.equal(await map.count(),0)
 console.log(user,width,'PMT manageddash passed')
 await p.close()
 }
 }finally{await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
