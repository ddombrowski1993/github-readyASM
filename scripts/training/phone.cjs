// Compose a portrait walkthrough and a readable close-up on the standard training frame.
// Both views come from the same live test page. No credentials pass to the compositor.
module.exports=async function phoneStage(page) {
  const {width,height}=page.viewportSize()
  const stage=await page.context().browser().newPage({viewport:{width:1280,height:640},deviceScaleFactor:1.5})
  const title=await page.locator('#slate').evaluate(el=>el.outerHTML)
  await stage.setContent(`<!doctype html><style>
    body{margin:0;background:radial-gradient(ellipse at left,#164954,#101b2e 78%);
      font:16px Arial,sans-serif;color:white;display:flex;align-items:center;height:640px;gap:66px;padding:0 65px}
    .phone{height:576px;width:288px;border-radius:20px;border:7px solid #091324;
      box-shadow:0 0 0 1px #91baa9,0 12px 32px #06132180;overflow:hidden}
    .detail{height:414px;width:780px;border-radius:14px;overflow:hidden;background:#0e1c31}
    header{color:#60e5ae;font-weight:bold;letter-spacing:2px;font-size:14px}
    h1{margin:12px 0 24px;font-size:32px}
    img{display:block;width:100%;transition:transform .25s ease-out}
    #slate{box-sizing:border-box}
  </style>
  <div class="phone"><img></div>
  <section><header>FIELD PLANNER &nbsp; / &nbsp; MOBILE WALKTHROUGH</header>
  <h1>New Site Turnover Survey</h1><div class="detail"><img></div></section>${title}`)
  await page.locator('#slate').evaluate(el=>{el.style.transition='none';el.style.opacity=0})
  const feed=await page.context().newCDPSession(page)
  let failure
  feed.on('Page.screencastFrame',async({data,sessionId})=>{
    try {
      await stage.evaluate(jpeg=>{
        for(const img of document.images)img.src='data:image/jpeg;base64,'+jpeg
      },data)
      await feed.send('Page.screencastFrameAck',{sessionId})
    } catch(error) { failure=error }
  })
  await feed.send('Page.startScreencast',{format:'jpeg',quality:92,maxWidth:width*3,maxHeight:height*3})
  await stage.waitForFunction(()=>document.images[0].naturalWidth>0)
  return {
    stage,
    reveal:()=>stage.locator('#slate').evaluate(el=>el.style.opacity=0),
    focus:async y=>{
      if(failure)throw failure
      await stage.evaluate(({y,width,height})=>{
        const view=document.querySelector('.detail')
        const scale=view.clientWidth/width
        const top=Math.min(height*scale-view.clientHeight,Math.max(0,y*scale-view.clientHeight/2))
        view.firstElementChild.style.transform='translateY(-'+top+'px)'
      },{y,width,height})
    },
  }
}
