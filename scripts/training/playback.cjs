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
    '01','02','03','04','06','07','08','09','10','11','18','19','24','28','35','36','37','39',
    '20','21','22','23','12','13','14','05','15','16','17','30','31','32','33','25','34','26','27','38','29']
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
  await p.getByText('Start Here',{exact:true}).first().waitFor()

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
  assert.deepEqual(errors,[])
  await p.close()
}

;(async()=>{
  const browser=await chromium.launch({executablePath:process.env.FILM_CHROME})
  try{
    await Promise.all([1440,390].map(width=>verify(browser,width)))
  } finally {await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1})
