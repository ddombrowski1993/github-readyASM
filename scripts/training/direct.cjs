// One cue per line. Prefixes choose a locator, then a native browser interaction.
const path=require('node:path')
module.exports=async({p,q,b,l,t,field,marker,aim,click,choose,fill,move,pause,roll,cues,showMap})=>{
  p.on('dialog',d=>d.accept())
  function step(code){
    if(code==='pan')return async()=>{
      const box=await q('.leaflet-viewport').first().boundingBox()
      const x=box.x+box.width*.34,y=box.y+box.height*.38
      await move(x,y)()
      await p.mouse.down()
      await Promise.all([move(x+84,y+42)(),p.mouse.move(x+84,y+42,{steps:20})])
      await p.mouse.up()
    }
    if(code.startsWith('draw:'))return async()=>{
      const boxes=await Promise.all([4101,4102,4103,4105].map(n=>marker(n).boundingBox()))
      const edge=(axis,size,sign)=>(sign===1?Math.max:Math.min)(...boxes.map(r=>r[axis]+r[size]/2))+sign*22
      for(const corner of code.slice(5).split(',')){
        const x=edge('x','width',corner[0]==='l'?-1:1)
        const y=edge('y','height',corner[1]==='t'?-1:1)
        await move(x,y)()
        await p.mouse.click(x,y)
        await pause(350)()
      }
    }
    if(code==='recipient')return async()=>{
      // Keep authentication entirely behind the opaque title between the two accounts.
      await p.evaluate(()=>{slate.style.transition='none';slate.style.opacity=1})
      await b('Account menu').click()
      await b('Sign out').click()
      await q('[name=identifier]').fill('member')
      await q('[name=password]').fill('test-password')
      await b('Sign in').click()
      await b('Account menu').waitFor()
      await p.evaluate(()=>{slate.style.opacity=0})
    }
    if(code==='privateSignup')return async()=>{
      const secret=require('node:crypto').randomUUID()
      await q('[name=secret_question]').selectOption({index:1})
      for(const key of ['password','confirmation','secret_answer']){
        const input=q('input[type=password][name='+key+']')
        await input.fill(key==='secret_answer'?require('node:crypto').randomUUID():secret)
      }
    }
    if(code==='map')return showMap
    if(code==='reveal')return ()=>p.evaluate(()=>slate.style.opacity=0)
    if(code.startsWith('~'))return pause(Number(code.slice(1)))
    const [target,value]=code.slice(1).split('=>')
    const [kind,...parts]=target.split(':')
    const name=parts.join(':')
    const loc=({b,l,h:s=>p.getByRole('heading',{name:s,exact:true}).first(),u:s=>p.getByRole('button',{name:s}).first(),v:s=>p.getByLabel(s,{exact:false}).first(),t:s=>p.getByText(s,{exact:true}).and(q(':visible')).first(),f:field,m:marker,c:s=>q(s).first(),r:s=>p.getByText(s,{exact:false}).and(q(':visible')).first(),
      a:s=>p.getByRole('link',{name:s,exact:true}).first(),e:s=>q('tr:visible').filter({hasText:s}).first().getByRole('button',{name:'Edit',exact:true})})[kind](name)
    return async()=>{ console.log(code); await perform()() }
    function perform(){switch(code[0]){
      case '?':return aim(loc)
      case '+':return click(loc)
      case '=':return aim(loc,async el=>{
        await el.locator('option').filter({hasText:value}).first().waitFor({state:'attached',timeout:6000})
        const label=await el.evaluate((el,value)=>Array.from(el.options).find(o=>o.label.includes(value))?.label,value)
        if(!label)throw Error('No option matching '+value+' on '+code)
        await el.selectOption({label})
      })
      case '>':return choose(loc,value)
      case '#':return fill(loc,value)
      case '%':return aim(loc,async el=>{await el.click();await el.fill(value);await el.blur()})
      case '@':return aim(loc,async el=>{
        const [chooser]=await Promise.all([p.waitForEvent('filechooser'),el.click({position:{x:32,y:15}})])
        await chooser.setFiles(path.join(/\.(xlsx|xls|pdf|png)$/.test(value)?process.env.FILM:__dirname,value))
      })
      case '$':return aim(loc,async el=>{
        const [download]=await Promise.all([p.waitForEvent('download',{timeout:120000}),el.click({timeout:120000})])
        if(await download.failure())throw Error(await download.failure())
        await download.saveAs(path.join(process.env.FILM,value||download.suggestedFilename()))
      })
      default:throw Error(code)}
    }
  }
  for(const [key,cue] of Object.entries(cues))await roll(key,...cue.steps.map(step))
}
