// Called by studio.py against the test fixture only. Capture the actual Chromium compositor.
const {chromium}=require('playwright')
const fs=require('node:fs')
const path=require('node:path')
const assert=require('node:assert/strict')
const dir=process.env.FILM
const cues=require(path.join(dir,'cues.json'))
const origin='http://127.0.0.1:'+Number(process.argv[2])
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms))

async function record(p){
  const q=s=>p.locator(s), b=name=>p.getByRole('button',{name,exact:true})
  const l=name=>p.getByLabel(name,{exact:true}), t=text=>p.getByText(text,{exact:true}).first()
  const field=name=>q('.employee-fields').getByLabel(name,{exact:true})
  const marker=id=>q('[title="Store '+id+'"] .field-map-dot')
  p.setDefaultTimeout(22000)
  p.on('pageerror',e=>console.error(e))
  if(process.env.LESSON==='18')await p.clock.setFixedTime(new Date('2027-01-12T14:00:00Z'))
  await p.goto(origin)
  await q('[name=identifier]').fill(process.env.FILM_ROLE||'outside')
  await q('[name=password]').fill('test-password')
  await b('Sign in').click()
  await b('Account menu').waitFor()
  if(['44','45'].includes(process.env.LESSON))await require('./published.cjs')(p,origin,process.env.LESSON)
  const lesson=process.env.LESSON && require(path.join(dir,"lesson.json"))
  await p.evaluate(lesson=>{
    const add=(id,css,html='')=>{
      const el=document.createElement('div')
      el.id=id
      el.style.cssText='position:fixed;pointer-events:none;z-index:2147483640;'+css
      el.innerHTML=html
      document.body.append(el)
      return el
    }
    add('focusRing','border:3px solid #f89509;box-shadow:0 0 0 2px #fff,0 0 0 6px #ffb81c44;border-radius:9px;opacity:0')
    add('pointerTip','top:-5px;left:-5px;filter:drop-shadow(0 2px 3px #09132466);transform:translate(1190px,545px)',
        '<svg width="27" height="34"><path d="M4 3 L5 27 L11 21 L16 31 L21 28 L16 18 L25 18 Z" fill="#0b1b32" stroke="white" stroke-width="2"/></svg>')
    add('pulse','opacity:0;border:4px solid #ff9500;border-radius:50%;width:46px;height:46px')
    add('slate','inset:0;background:radial-gradient(ellipse at 100% 0%,#164954,transparent 70%),#101b2e;display:flex;justify-content:center;flex-direction:column;padding:0 104px;color:white;transition:opacity .36s',
      '<div style="font-size:24px;font-weight:760">Field<span style="color:#60e5ae">Planner</span> &nbsp; <span style="font-weight:400;color:#b2c2d7">Operations Suite</span></div><div style="margin:50px 0 16px;height:5px;width:72px;background:#50dfaa"></div><div style="font-size:44px;letter-spacing:-1px">Getting Started with Field Planner</div><div style="font-size:68px;font-weight:750;letter-spacing:-3px">Initial Workspace Setup</div><div style="margin-top:38px;letter-spacing:3px;color:#9ce7cf;font-weight:700">TRAINING &nbsp; / &nbsp; 01 &nbsp; &nbsp; · &nbsp; &nbsp; LAKE DISTRICT</div>')
    slate.children[2].textContent=lesson?'Field Planner':'Getting Started with Field Planner'
    if(lesson){
      slate.children[3].textContent=lesson.title.split(' — ')[1]
      slate.children[3].style.cssText='font-size:54px;font-weight:750;letter-spacing:-1.5px;line-height:1.15'
      slate.lastChild.textContent='TRAINING  /  '+lesson.id+'    ·    LAKE DISTRICT'
    }
    document.addEventListener('fullscreenchange',()=>{
      const host=document.fullscreenElement||document.body
      host.append(focusRing,pointerTip,pulse)
    })
    document.addEventListener('mousedown',e=>{
      // The dock can move between sections. Do not carry a highlight onto a different control.
      if(lesson?.id==='47'){
        focusRing.getAnimations().forEach(a=>a.cancel())
        pointerTip.style.opacity=0
        return
      }
      Object.assign(pulse.style,{left:e.clientX-23+'px',top:e.clientY-23+'px'})
      pulse.animate([{opacity:1,transform:'scale(.35)'},{opacity:1,offset:.45},{opacity:0,transform:'scale(1.6)'}],480)
    },true)
  },lesson)
  const mobile=lesson?.id==='47'
  const phone=mobile && !process.env.FILM_REHEARSE ? await require('./phone.cjs')(p) : null
  const frame=phone?.stage || p
  const cdp=await frame.context().newCDPSession(frame)
  const frames=[], timeline=[]
  const folder=path.join(dir,'frames')
  fs.mkdirSync(folder,{recursive:true})
  cdp.on('Page.screencastFrame',({data,sessionId,metadata})=>{
    cdp.send('Page.screencastFrameAck',{sessionId}).catch(()=>{})
    const ms=metadata.timestamp*1000
    if(frames.length && ms-frames.at(-1)<39)return
    fs.writeFileSync(path.join(folder,frames.length+'.jpg'),Buffer.from(data,'base64'))
    frames.push(ms)
  })
  const resume=process.env.FILM_RESUME
  let fast=Boolean(resume || process.env.FILM_REHEARSE)
  if(resume){
    const prior=JSON.parse(fs.readFileSync(path.join(dir,'shot.json')))
    const start=prior.timeline.find(r=>r.key===resume)?.start??prior.timeline.at(-1).end
    frames.push(...prior.frames.filter(t=>t<start))
  }
  async function begin(){
    await cdp.send('Page.startScreencast',{format:'jpeg',quality:96,maxWidth:1920,maxHeight:960})
    await sleep(350)
  }
  if(!fast)await begin()
  async function roll(key,...steps){
    assert.equal(key,Object.keys(cues)[timeline.length])
    if(fast && key===resume){
      const prior=JSON.parse(fs.readFileSync(path.join(dir,'shot.json')))
      assert(prior.timeline.length>=timeline.length)
      timeline.splice(0,timeline.length,...prior.timeline.slice(0,timeline.length))
      fast=false
      await begin()
    }
    console.log(key,frames.length)
    const start=Date.now()
    if(phone && key!=='intro')await phone.reveal()
    for(const step of steps)await step()
    if(process.env.FILM_REHEARSE){
      await sleep(200)
      fs.writeFileSync(path.join(dir,'view.txt'),await q('main').innerText())
    }
    if(fast){timeline.push({key});return}
    await sleep(560)
    timeline.push({key,start,end:Date.now()})
    fs.writeFileSync(path.join(dir,'shot.json'),JSON.stringify({timeline,frames}))
  }
  const move=(x,y)=>async()=>{
    if(fast)return
    await p.evaluate(({x,y})=>{
      focusRing.style.opacity=0
      pointerTip.style.opacity=1
      pointerTip.style.transition='transform .48s cubic-bezier(.33,0,.24,1)'
      pointerTip.style.transform='translate('+x+'px,'+y+'px)'
    },{x,y})
    await sleep(510)
    await p.mouse.move(x,y)
  }
  const aim=(locator,action,center=false)=>async()=>{
    await locator.waitFor({timeout:process.env.LESSON==='02'?90000:15000})
    if(fast){
      if(action){
        await locator.scrollIntoViewIfNeeded().catch(()=>locator.scrollIntoViewIfNeeded())
        const r=await locator.boundingBox()
        await action(locator,r.x+r.width/2,r.y+r.height/2)
      }
      return
    }
    await p.evaluate(mobile=>{
      focusRing.style.opacity=0
      if(mobile)focusRing.getAnimations().forEach(a=>a.cancel())
    },mobile)
    let rect=await locator.boundingBox()
    // Keep the target clear of the mobile progress header and bottom action bar.
    const betweenBars=phone && await locator.evaluate(el=>!!el.closest('.ts-fields'))
    if(center || rect.y<(betweenBars?168:76) || rect.y+rect.height>(betweenBars?645:mobile?780:580)){
      await locator.evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'smooth'}))
      await sleep(870)
      rect=await locator.boundingBox()
    }
    const {x,y,width:w,height:h}=rect
    const X=x+w*(phone && w>100?.82:w>360?.22:.63), Y=y+h*.65
    assert(Y>0&&Y<p.viewportSize().height,locator.toString()+' outside frame '+Y)
    if(phone)await phone.focus(Y-28)
    await move(X,Y)()
    await p.evaluate(({x,y,w,h})=>{
      Object.assign(focusRing.style,{left:x-5+'px',top:y-5+'px',width:w+10+'px',height:h+10+'px'})
      focusRing.animate([{opacity:0},{opacity:1,offset:.12},{opacity:1,offset:.78},{opacity:0}],1350)
    },{x,y,w,h})
    await sleep(phone?470:290)
    if(action)await action(locator,X,Y)
  }
  const click=(el,center)=>aim(el,async el=>{await el.click();await sleep(fast?400:350)},center)
  const press=s=>click(b(s))
  const fill=(el,value)=>aim(el,async el=>{
    await el.click()
    if(await el.getAttribute('type')==='month')await el.fill(value)
    else {await el.press('Control+a');await el.pressSequentially(value,{delay:fast?4:74})}
  })
  const choose=(el,label)=>aim(el,async (el,x,y)=>{
    // Native select popups are outside the compositor. Commit via the native control.
    await p.mouse.click(x,y)
    await p.keyboard.press('Escape')
    await el.selectOption({label})
  })
  const upload=file=>aim(l('Store workbook'),async el=>{
    const [picker]=await Promise.all([p.waitForEvent('filechooser'),el.click({position:{x:38,y:16}})])
    await picker.setFiles(path.join(__dirname,file+'.csv'))
  })
  const nav=s=>async()=>{
    await press(s)()
    await p.waitForLoadState('domcontentloaded')
    await sleep(350)
  }
  const pause=ms=>()=>sleep(ms)
  const map=q('.leaflet-viewport:visible').first()
  const showMap=async()=>{
    await map.evaluate(el=>el.scrollIntoView({block:'center',behavior:'smooth'}))
    await sleep(fast?650:800)
    if(!fast){
      // Don't narrate a map until the visible street tiles have finished loading.
      const deadline=Date.now()+40000
      while(!await map.evaluate(el=>{
        const tiles=[...el.querySelectorAll('.leaflet-tile-pane img.leaflet-tile')]
        return tiles.length>0 && tiles.every(tile=>tile.complete && tile.naturalWidth>0)
      })){
        if(Date.now()>deadline)throw Error('Street tiles did not finish loading')
        await sleep(250)
      }
      await sleep(420)
    }
  }
  if(lesson){
    await require('./direct.cjs')({p,q,b,l,t,field,marker,aim,click,choose,fill,move,pause,roll,cues,showMap})
    if(!fast)await cdp.send('Page.stopScreencast')
    return
  }
  const recipient=choose(l('New assignment'),'Maya Reed')
  await roll('intro')
  await roll('home',()=>p.evaluate(()=>slate.style.opacity=0),pause(420),aim(t('Lake District')))
  await roll('counts',aim(t('Stores · 0 active of 0')),aim(t('Employees · 0 active of 0')))
  await roll('group',press('Set Up & Maintain'),aim(b('Stores')),aim(b('Areas & Assignments')))
  await roll('planning',aim(b('Schedule Planning')))
  await roll('reports',aim(b('Reports & Analytics')))
  await roll('guide',nav('Getting Started'))
  await roll('service',choose(l('Guide service'),'PMT'),aim(q('.setup-list button').nth(1)))
  await roll('stores',nav('Stores'),aim(b('Review store workbook')))
  await roll('review',press('Review store workbook'),aim(l('Replace active store list'),null,true))
  await roll('template',aim(t('Download store template'),async el=>{
    const [file]=await Promise.all([p.waitForEvent('download'),el.click()])
    await file.delete()
  }))
  await roll('upload',upload('Review'))
  await roll('scan',press('Scan workbook'),()=>l('Detected store sheet').waitFor())
  await roll('sheet',aim(l('Detected store sheet'),null,true))
  const detection=name=>q('tr').filter({hasText:'100%'}).filter({hasText:name}).first()
  await roll('number',aim(detection('Store Number'),null,true))
  await roll('address',aim(detection('Address')),aim(detection('Zip')))
  await roll('coords',aim(l('Latitude').first(),null,true),aim(l('Longitude').first()))
  await roll('rows',aim(q('.import-counts').first(),null,true))
  await roll('dupes',aim(q('tr').filter({hasText:'Duplicate store number'}).first(),null,true))
  await roll('replace',upload('Lake-District'),press('Scan workbook'),()=>b('Import stores').waitFor())
  await roll('clean',aim(q('.import-counts').first(),null,true),aim(q('tr').filter({hasText:'Center Market'}).first()))
  await roll('lookup',click(l('Fill missing coordinates and addresses'),true))
  await roll('validate',aim(q('tr').filter({hasText:'Center Market'}).first()))
  await roll('import',aim(l('Update mode')),press('Import stores'))
  await q('[aria-label="Import results"]').waitFor({timeout:90000})
  await roll('results',aim(q('[aria-label="Import results"] .stats'),null,true))
  await roll('details',click(t('Import details')),aim(t('Coordinates found · 1')))
  await roll('active',aim(l('Active status'),null,true))
  await roll('class',choose(l('Service type').last(),'CODO'),aim(q('tr').filter({hasText:'Center Market'}).last()))
  await roll('employees',nav('Employees & Teams'),aim(b('Employee list')))
  await roll('add',press('+ Add Employee'),aim(l('First name'),null,true))
  await roll('betname',fill(l('First name'),'Jordan'),fill(l('Last name'),'Lane'))
  await roll('bet',aim(field('Role')),choose(field('Team'),'Lakeside'))
  await roll('betsave',click(b('Save employee'),true),aim(t('Jordan Lane')))
  await roll('again',press('+ Add Employee'),fill(l('First name'),'Maya'),fill(l('Last name'),'Reed'))
  await roll('role',choose(field('Role'),'Calibration'))
  await roll('pmt',choose(field('Role'),'PMT'),fill(l('Monthly PMT store target'),'3'))
  await roll('base',fill(l('Home city'),'Cleveland'),fill(l('Home state'),'OH'))
  await roll('point',fill(l('Home latitude'),'41.49'),fill(l('Home longitude'),'-81.69'))
  await roll('save',aim(l('Active employee')),press('Save employee'))
  await roll('directory',aim(t('Maya Reed'),null,true),aim(t('Jordan Lane')))
  await roll('map',nav('Areas & Assignments'),aim(l('Assignment layer')))
  await roll('layer',choose(l('Assignment layer'),'Brand Enhancement'),pause(650),choose(l('Assignment layer'),'Calibration'))
  await roll('pmtonly',choose(l('Assignment layer'),'PMT'),()=>marker(4106).waitFor(),showMap)
  await roll('legend',aim(marker(4101)),aim(marker(4106)))
  await roll('zoom',press('Zoom out'))
  await roll('size',press('Fit stores'),pause(500),press('Increase marker size'),showMap)
  await roll('pick',click(marker(4104)))
  await roll('select',press('Add to selection'))
  await roll('recipient',recipient)
  await roll('preview',press('Preview assignment changes'),aim(b('Confirm and save assignments'),null,true))
  await roll('confirm',press('Confirm and save assignments'),()=>b('Maya Reed').first().waitFor())
  await roll('color',press('Fit stores'),pause(380),showMap,aim(marker(4104)),pause(900),click(b('Clear selection')))
  await roll('rectangle',press('Draw rectangle'),showMap)
  const corner=sign=>async()=>{
    const boxes=await Promise.all([4101,4102,4103,4105].map(n=>marker(n).boundingBox()))
    const edge=sign===1?Math.max:Math.min
    const x=edge(...boxes.map(r=>r.x+r.width/2))+sign*23
    const y=edge(...boxes.map(r=>r.y+r.height/2))+sign*23
    await move(x,y)()
    await p.mouse.click(x,y)
    await sleep(400)
  }
  await roll('draw',corner(-1),corner(1))
  await roll('multi',press('Select stores'),aim(t('4 stores selected'),null,true))
  await roll('bulk',recipient)
  await roll('rebuild',click(l('Rebuild technician boundaries with this assignment')))
  await roll('changes',press('Preview assignment changes'),aim(t('4 changes across 4 selected stores'),null,true))
  await roll('boundary',aim(t('Territory changes'),null,true),pause(1200),press('Confirm assignments and rebuild boundaries'))
  await roll('saved',press('Clear selection'),showMap,aim(marker(4104)))
  await roll('schedule',press('Schedule Planning'),nav('PMT Scheduler'))
  await roll('period',fill(l('Start month'),'2027-01'),fill(l('End month'),'2027-02'))
  await roll('target',fill(l('Default monthly target'),'3'),aim(l('Use saved technician targets')))
  await roll('tech',click(q('.planning-technicians summary').first(),true),aim(l('Include Maya Reed')))
  await roll('include',click(l('Include Maya Reed')),pause(800),click(l('Include Maya Reed')))
  await roll('override',fill(l('Monthly override'),'3'))
  await roll('released',aim(q('.planning-store-list').first(),null,true))
  await roll('capacity',aim(q('[aria-label="Cycle capacity"]').first(),null,true))
  await roll('generate',aim(b('Generate draft')))
  await roll('dashboard',nav('Dashboard'),aim(t('Stores · 6 active of 6')),aim(t('Employees · 2 active of 2')))
  await roll('check',nav('Getting Started'),aim(l('Guide service')))
  await roll('next',aim(q('.setup-list button').nth(4)))
  await roll('help',nav('Help & How To'),aim(q('input[placeholder*="Search the guide"]')))
  await roll('finish',click(t('Start Here')),move(1140,490))
  if(!fast)await cdp.send('Page.stopScreencast')
}
;(async()=>{
  const mobile=process.env.LESSON==='47'
  const browser=await chromium.launch({args:['--force-device-scale-factor='+(mobile?3:1.5)]})
  const page=await browser.newPage(mobile
    ? {viewport:{width:390,height:780},deviceScaleFactor:3,isMobile:true,hasTouch:true}
    : {viewport:{width:1280,height:640},deviceScaleFactor:1.5})
  // Native fullscreen changes the capture dimensions. Record the app's in-page expansion.
  if(process.env.LESSON==='14')await page.addInitScript(()=>Object.defineProperty(Element.prototype,'requestFullscreen',{value:undefined}))
  try {await record(page)}
  catch(error){
    console.error(error,(await page.locator('body').innerText()).slice(-1800))
    await page.screenshot({path:path.join(dir,'failure.png')})
    throw error
  } finally {await browser.close()}
})().catch(()=>process.exitCode=1)
