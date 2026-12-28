// Run via the same local pytest server as the recording.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const origin='http://127.0.0.1:'+Number(process.argv[2])

async function verify(browser,width){
  const phone=width<600
  const p=await browser.newPage({viewport:{width,height:820},isMobile:phone,hasTouch:phone})
  p.setDefaultTimeout(35000)
  async function until(predicate,arg) {
    for(let i=0;i<280;i++){
      if(await p.evaluate(predicate,arg))return
      await p.waitForTimeout(100)
    }
    throw Error('Timed out '+predicate+' '+await p.locator('video').evaluate(v=>JSON.stringify([v.currentTime,v.duration,v.readyState,v.error?.message,v.textTracks[0]?.mode])))
  }
  const requests=[], errors=[]
  p.on('pageerror',e=>errors.push(e.message))
  p.on('request',r=>{if(r.url().includes('/training/'))requests.push(r.url())})
  await p.goto(origin+'/?page=Help&workspace=4')
  await p.locator('[name=identifier]').fill('admin')
  await p.locator('[name=password]').fill('test-password')
  await p.getByRole('button',{name:'Sign in'}).click()
  const list=p.locator('.training summary')
  await list.first().waitFor()
  assert.deepEqual(requests,[])
  const total=await list.count()
  const order=process.env.FILM_ORDER?.split(',') || [
    '01','02','03','04','06','07','08','09','10','11','18','19','24','47','48','28','35','36','37','39','46',
    '20','21','22','23','12','41','40','13','14','05','15','16','17','42','43','44','45','30','31','32','33','25','34','26','27','38','29']
  assert.equal(total,order.length)
  for(let lesson=0;lesson<total;lesson++){
    const summary=list.nth(lesson)
    const title=await summary.innerText()
    const [,minutes,seconds]=title.match(/(\d+):(\d+)/)
    assert(title.includes('Video '+order[lesson]))
    assert(!title.includes('2.0'))
    if(process.env.FILM_ONLY && !process.env.FILM_ONLY.split(",").includes(order[lesson]))continue
    console.log(width,title)
    requests.length=0
    const open=el=>phone?el.tap():el.click()
    await open(summary)
    const video=p.locator('video')
    await video.waitFor()
    assert(await video.evaluate(el=>el.paused && el.controls && el.playsInline && !el.autoplay))
    assert.equal(requests.filter(s=>s.endsWith('.mp4')).length,0)
    const asset=await video.evaluate(v=>v.currentSrc || v.src)
    const part=await p.request.get(asset,{headers:{Range:'bytes=1024-2047'}})
    assert.equal(part.status(),206)
    assert.equal((await part.body()).length,1024)
    const chapters=p.locator('.training li button')
    const count=await chapters.count()
    assert(count>=3)
    await open(chapters.nth(2))
    const expected=await chapters.nth(2).locator('b').innerText()
    const [m,s]=expected.split(':').map(Number)
    await until(time=>Math.abs(document.querySelector('video').currentTime-time)<1.1,m*60+s)
    await p.getByLabel('Playback speed').selectOption('1.5')
    await video.evaluate(el=>{el.textTracks[0].mode='showing';el.volume=.4;el.muted=true;return el.play()})
    await until(()=>{const v=document.querySelector('video');return v.textTracks[0].activeCues?.length && !v.paused})
    if(process.env.FILM)await p.screenshot({path:process.env.FILM+'/help-'+lesson+'-'+width+'.png'})
    const state=await video.evaluate(el=>{
      el.pause()
      return [el.paused,el.playbackRate,el.volume,el.muted,el.textTracks[0].cues.length,el.duration,el.currentTime,el.videoWidth,el.videoHeight]
    })
    console.log(width,state,expected)
    assert.deepEqual(state.slice(0,4),[true,1.5,.4,true])
    assert(state[4]>0 && Math.abs(state[5]-Number(minutes)*60-Number(seconds))<1.1 && Math.abs(state[6]-m*60-s)<5)
    const track=await video.locator('track').getAttribute('src')
    const expectedCues=(await (await p.request.get(origin+track)).text()).split('-->').length-1
    assert.equal(state[4],expectedCues)
    assert.deepEqual(state.slice(7),[1920,1080])
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
    await video.evaluate(el=>{el.muted=false;el.textTracks[0].mode='disabled';return el.requestFullscreen()})
    assert(await p.evaluate(()=>document.fullscreenElement===document.querySelector('video')))
    await p.evaluate(()=>document.exitFullscreen())
    for(let i=0;i<count;i++){
      await open(chapters.nth(i))
      const [min,sec]=(await chapters.nth(i).locator('b').innerText()).split(':').map(Number)
      await until(n=>{
        const v=document.querySelector('video')
        return v.readyState>=2 && !v.seeking && Math.abs(v.currentTime-n)<1.1
      },min*60+sec)
    }
    if(!phone && process.env.FILM_FULL){
      await video.evaluate(el=>{el.currentTime=0;el.playbackRate=8;return el.play()})
      for(let i=0;i<120 && !(await video.evaluate(el=>el.ended));i++)await p.waitForTimeout(1000)
      assert(await video.evaluate(el=>el.ended && !el.error))
    } else {
      await video.evaluate(el=>{el.currentTime=el.duration-2;return el.play()})
    }
    await until(()=>document.querySelector('video').ended)
    await open(summary)
    await video.waitFor({state:'detached'})
  }
  await p.getByLabel('Search the guide…').fill('video training')
  await list.first().waitFor()
  await p.getByLabel('Search the guide…').fill('Start Here')
  await p.locator('summary[data-guide=article]').filter({hasText:/^Start Here$/}).waitFor()

  await p.getByLabel('Search the guide…').fill('Video 02')
  await p.getByText(/Importing and Managing/).first().waitFor()
  assert.equal(await list.count(),1)
  if(!phone){
    await p.getByRole('button',{name:'Set Up & Maintain',exact:true}).click()
    await p.locator('button.nav-link[title="Stores"]').click()
    await p.getByRole('button',{name:'Help on this page'}).click()
    const context=p.getByRole('dialog').locator('.training summary')
    await context.first().waitFor()
    assert.match(await context.first().innerText(),/Video 02/)
    await p.getByRole('button',{name:'Close Help'}).click()
  }
  if(!process.env.FILM_ONLY || process.env.FILM_ONLY.split(',').includes('48')){
    const button=name=>p.getByRole('button',{name,exact:true})
    await p.goto(origin+'/?page=Forms+%26+Assessments&workspace=4')
    await button('About Forms & Assessments page').click()
    await button('Watch tutorial · Video 48').click()
    const video=p.locator('dialog video')
    await video.waitFor()
    assert.equal(await video.getAttribute('src'),'/training/48.mp4')
    assert(await video.evaluate(el=>el.paused))
    await button('Close Help').click()
  }
  if(!process.env.FILM_ONLY || process.env.FILM_ONLY.split(',').includes('47')){
    const button=name=>p.getByRole('button',{name,exact:true})
    await p.goto(origin+'/?page=New+Site+Turnover+Survey&workspace=4')
    await button('About New Site Turnover Survey page').click()
    await button('Watch tutorial · Video 47').click()
    const video=p.locator('dialog video')
    await video.waitFor()
    assert.equal(await video.getAttribute('src'),'/training/47.mp4')
    assert(await video.evaluate(el=>el.paused))
    await button('Close Help').click()
  }
  if(!process.env.FILM_ONLY || process.env.FILM_ONLY.split(',').includes('46')){
    const button=name=>p.getByRole('button',{name,exact:true})
    await p.goto(origin+'/?page=dashboard&workspace=4')
    await button('About Dashboard page').click()
    await button('Watch tutorial · Video 46').click()
    const video=p.locator('dialog video')
    await video.waitFor()
    assert.equal(await video.getAttribute('src'),'/training/46.mp4')
    assert(await video.evaluate(el=>el.paused))
    await button('Close Help').click()
  }
  if(!process.env.FILM_ONLY || process.env.FILM_ONLY.split(',').includes('24')){
    const button=name=>p.getByRole('button',{name,exact:true})
    await p.goto(origin+'/?page=Site+Visits&workspace=4')
    await button('Plan My Route').click()
    await button('About Plan My Route').click()
    await button('Watch tutorial · Video 24').click()
    const lesson=p.locator('dialog video')
    await lesson.waitFor()
    assert.equal(await lesson.getAttribute('src'),'/training/24.mp4')
    assert(await lesson.evaluate(el=>el.paused))
    await button('Close Help').click()
  }
  if(!phone && (!process.env.FILM_ONLY || process.env.FILM_ONLY.split(',').includes('42'))){
    const button=name=>p.getByRole('button',{name,exact:true})
    await p.goto(origin+'/?page=PMT+Monthly+Scheduler&workspace=4')
    await p.locator('summary').filter({hasText:'Advanced tools ·'}).click()
    await button('Manage published routes').click()
    await button('About Manage published PMT schedules').click()
    await button('Watch tutorial · Video 42').click()
    const lesson=p.locator('dialog video')
    await lesson.waitFor()
    assert.equal(await lesson.getAttribute('src'),'/training/42.mp4')
    assert(await lesson.evaluate(el=>el.paused))
    await button('Close Help').click()
  }
  if(!phone && (!process.env.FILM_ONLY || process.env.FILM_ONLY.split(',').includes('43'))){
    const button=name=>p.getByRole('button',{name,exact:true})
    for(const [page,open,title,number] of [
      ['PMT Monthly Scheduler','Import existing schedule','Import an existing PMT schedule','43'],
      ['BET Scheduler','Published Schedules','Saved BET schedules','44'],
      ['Calibration','Published Schedules','Published Calibration schedules','45'],
    ]){
      await p.goto(origin+'/?page='+encodeURIComponent(page)+'&workspace=4')
      if(number==='43')await p.locator('summary').filter({hasText:'Advanced tools ·'}).click()
      await button(open).click()
      await button('About '+title).click()
      await button('Watch tutorial · Video '+number).click()
      const video=p.locator('dialog video')
      await video.waitFor()
      assert.equal(await video.getAttribute('src'),'/training/'+number+'.mp4')
      assert(await video.evaluate(el=>el.paused))
      await button('Close Help').click()
    }
  }
  assert.deepEqual(errors,[])
  await p.close()
}

// The fixture grants only the member workspace to a User, and exposes optional
// tools explicitly. Exercise module filtering through the real admin switch.
async function checkAccess(browser) {
  async function login(user, page='Help') {
    const p=await browser.newPage()
    await p.goto(origin+'/?page='+encodeURIComponent(page)+'&workspace=3')
    await p.locator('[name=identifier]').fill(user)
    await p.locator('[name=password]').fill('test-password')
    await p.getByRole('button',{name:'Sign in'}).click()
    await p.getByRole('button',{name:'Account menu'}).waitFor()
    return p
  }
  const user=await login('member')
  const manager=await login('manager')
  const titles=async p=>{
    const lessons=p.locator('.training summary')
    await lessons.first().waitFor()
    return (await lessons.allInnerTexts()).map(text=>text.match(/Video (\d+)/)[1])
  }
  const own=await titles(user), managed=await titles(manager)
  for(const n of ['26','27','38'])assert(!own.includes(n)&&!managed.includes(n))
  for(const n of ['25','34'])assert(!own.includes(n)&&managed.includes(n))
  for(const n of ['29','35','36','39','43','44','45','46','47','48'])assert(own.includes(n))
  const admin=await login('admin','Admin controls')
  await admin.getByRole('button',{name:'Manage modules',exact:true}).click()
  for(const name of ['Follow-Ups','Deferred Work Orders','Undo last change','PMT schedule import','New Site Turnover Survey','Forms & Assessments']){
    const toggle=admin.getByRole('switch',{name,exact:true})
    await toggle.click()
    await admin.locator('[role=switch][aria-label="'+name+'"][aria-checked=false]').waitFor()
  }
  await user.reload()
  const reduced=await titles(user)
  assert.deepEqual(reduced,own.filter(n=>!['35','36','39','43','47','48'].includes(n)))
  await user.getByLabel('Search the guide…').fill('Video 35')
  await user.locator('.training summary').first().waitFor({state:'detached'})
  console.log('Role and availability checks passed')
}

;(async()=>{
  const browser=await chromium.launch({executablePath:process.env.FILM_CHROME})
  try{
    if(!process.env.FILM_ACCESS_ONLY)await Promise.all([1440,390].map(width=>verify(browser,width)))
    if(!process.env.FILM_ONLY)await checkAccess(browser)
  } finally {await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1})
