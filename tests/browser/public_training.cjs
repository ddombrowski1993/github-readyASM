// Exercise ordinary navigation only. Restrict requests to the disposable server.
const assert = require('node:assert/strict')
const {chromium} = require('playwright')
const setup = require('../../prototype/src/setupVideo.json')
const port = Number(process.argv[2])
assert(Number.isInteger(port) && port>0 && port<65536 && process.env.FP_TEMP_TEST_LOGIN)
const origin = 'http:' + '//' + '127.0.0.1:' + port

async function inspect(browser,width,height) {
  const mobile = width < 500
  const context = await browser.newContext({viewport:{width,height},isMobile:mobile,hasTouch:mobile,serviceWorkers:'block'})
  const p = await context.newPage()
  p.setDefaultTimeout(18000)
  let errors=0, external=0, workspaces=0, media=0
  p.on('pageerror',()=>errors++)
  await context.route('**/*', route=>{
    const url = new URL(route.request().url())
    if (url.origin!==origin) {external++;return route.abort()}
    if (url.pathname.startsWith('/api/workspaces/')) workspaces++
    if (url.pathname.endsWith('.mp4')) media++
    return route.continue()
  })
  const button=name=>p.getByRole('button',{name,exact:true})
  const press=element=>mobile ? element.tap() : element.click()
  const signIn=button('Sign in')
  const publicPlayer=p.getByRole('button',{name:/^Play Discover Field Planner/})
  const menu=button('Account menu')
  const root=origin+'/?page=Help&workspace=3'
  const visible=async()=>assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  const response=path=>p.waitForResponse(res=>new URL(res.url()).pathname==='/api/'+path)
  const publicCheck=async()=>{
    await signIn.waitFor()
    assert.equal(await menu.count(),0)
    assert.equal(await p.locator('details.training').count(),0)
    assert.equal(await p.locator('video').count(),0)
    await visible()
  }
  const noStore=res=>assert.equal(res.headers()['cache-control'],'no-store')
  const login=async(user,role)=>{
    await p.locator('[name=identifier]').fill(user)
    await p.locator('[name=password]').fill(process.env.FP_TEMP_TEST_LOGIN)
    const [loginResponse,session]=await Promise.all([response('login'),response('session'),press(signIn)])
    noStore(loginResponse)
    noStore(session)
    assert.deepEqual(await loginResponse.json(),{ok:true})
    const data=await session.json()
    assert.deepEqual(Object.keys(data).sort(),['hiddenModules','modules','user','workspaces'])
    assert.deepEqual(Object.keys(data.user).sort(),['id','name','role'])
    assert.equal(data.user.role,role)
    for(const area of data.workspaces) assert.deepEqual(Object.keys(area).sort(),['id','name'])
    assert.equal(data.workspaces.length,role==='User'?1:2)
    await menu.waitFor()
    const flags=(await context.cookies()).map(row=>[row.httpOnly,row.sameSite])
    assert.deepEqual(flags,[[true,'Strict']])
  }
  const storageCheck=async()=>{
    // Inspect only key categories in this fresh, single-purpose synthetic context.
    const categories=await p.evaluate(()=>({
      accountPreferences:Object.keys(localStorage).every(name=>
        name==='field-planner-preview-theme' || /^field-planner:\d+:(sidebar|daily\/\d+)$/.test(name)),
      temporaryCount:sessionStorage.length
    }))
    assert.deepEqual(categories,{accountPreferences:true,temporaryCount:0})
  }
  const logout=async()=>{
    await press(menu)
    const [reply]=await Promise.all([response('logout'),press(button('Sign out'))])
    assert(reply.ok())
    noStore(reply)
    await publicCheck()
    assert.equal((await context.cookies()).length,0)
    await storageCheck()
  }
  const play=async(video,training)=>{
    assert(await video.evaluate(v=>v.controls && v.playsInline && v.preload==='none'))
    if(training) {
      assert(await video.evaluate(v=>v.paused))
      await video.evaluate(async v=>{ v.textTracks[0].mode='showing'; await v.play() })
    }
    for(let i=0;i<150;i++){
      if(await video.evaluate(v=>v.currentTime>.1 && v.videoWidth>0 && !v.paused && v.textTracks[0]?.cues?.length>0)) {
        await video.evaluate(v=>v.pause())
        return
      }
      await p.waitForTimeout(100)
    }
    assert.fail('Playback or captions not ready')
  }
  const [anonymous,html]=await Promise.all([response('session'),p.goto(root)])
  const headers=html.headers()
  assert.equal(headers['referrer-policy'],'strict-origin')
  assert.equal(headers['x-frame-options'],'DENY')
  assert.equal(headers['x-content-type-options'],'nosniff')
  assert.ok(headers['content-security-policy'].includes("frame-ancestors 'none'"))
  assert.equal(anonymous.status(),401)
  noStore(anonymous)
  await publicCheck()
  for(const action of ['Create an account','Recover an account']){
    await press(button(action))
    await press(button('Back to sign in'))
    await publicCheck()
  }
  assert.equal(workspaces,0)
  assert.equal(media,0)
  await login('member','User')
  const library=p.locator('details.training')
  await library.first().waitFor()
  assert.equal(await library.filter({hasNotText:/Video (47|48) ·/}).count(),41)
  assert.equal(await library.filter({hasText:/Video 47 ·/}).count(),1)
  assert.equal(await library.filter({hasText:/Video 48 ·/}).count(),1)
  assert.equal(await library.count(),43)
  await storageCheck()
  assert.equal(await p.locator('video').count(),0)
  assert.equal(media,0)
  await press(button('Add to favorites'))
  await button('Remove from favorites').waitFor()
  const intro=library.first()
  await press(intro.locator('summary'))
  const video=intro.locator('video')
  await video.waitFor()
  await play(video,true)
  assert.ok(Math.abs((await video.evaluate(v=>v.duration))-setup.duration)<1)
  await intro.getByLabel('Playback speed').selectOption('1.25')
  assert.equal(await video.evaluate(v=>v.playbackRate),1.25)
  await press(intro.locator('ol button').nth(1))
  assert(await video.evaluate((v,target)=>v.paused && Math.abs(v.currentTime-target)<.15,setup.chapters[1].start))
  await visible()
  await press(intro.locator('summary'))
  await video.waitFor({state:'detached'})
  await press(button('Switch to dark mode'))
  await button('Switch to light mode').waitFor()
  await press(library.last().locator('summary'))
  await play(library.last().locator('video'),true)
  await logout()
  assert(await p.evaluate(()=>document.documentElement.dataset.theme==='dark'))
  await press(publicPlayer)
  await play(p.locator('dialog video'),false)
  await press(button('Close video'))
  await p.locator('dialog video').waitFor({state:'detached'})
  await publicCheck()
  await p.goto(root)
  await login('manager','Manager')
  await library.first().waitFor()
  assert.equal(await library.filter({hasNotText:/Video (47|48) ·/}).count(),43)
  assert.equal(await library.filter({hasText:/Video 47 ·/}).count(),1)
  assert.equal(await library.filter({hasText:/Video 48 ·/}).count(),1)
  assert.equal(await library.count(),45)
  await button('Add to favorites').waitFor()
  await button('Switch to light mode').waitFor()
  await visible()
  await logout()
  await p.goto(root)
  await login('member','User')
  await button('Remove from favorites').waitFor()
  await logout()
  await p.reload()
  await publicCheck()
  assert.equal(errors,0)
  assert.equal(external,0)
  console.log('Passed member and manager training, preferences and sign-out at width',width)
  await context.close()
}
;(async()=>{
  const b=await chromium.launch({executablePath:process.env.FILM_CHROME,args:['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']})
  try { for(const [w,h] of [[1440,900],[390,844]]) await inspect(b,w,h) }
  finally { await b.close() }
})().catch(err=>{
  const line=err.stack?.match(/public_training\.cjs:(\d+)/)?.[1]
  console.error('Browser assertion or action failed at script line',line)
  process.exitCode=1
})
