const {chromium}=require('playwright')
const assert=require('node:assert/strict')

;(async()=>{
  const browser=await chromium.launch()
  try {
    const page=await browser.newPage({viewport:{width:390,height:850}})
    const errors=[]
    page.on('pageerror',e=>errors.push(e.message))
    page.on('response',async response=>{
      if(response.url().endsWith('/section-export')&&!response.ok()) console.error(await response.text())
    })
    const button=name=>page.getByRole('button',{name,exact:true})
    const download=async name=>{
      const [file]=await Promise.all([page.waitForEvent('download'),button(name).click()])
      assert.equal(await file.failure(),null)
      return file
    }
    await page.goto('http://127.0.0.1:'+Number(process.argv[2])+'/?page=equipment&workspace=3')
    await page.locator('[name=identifier]').fill('member')
    await page.locator('[name=password]').fill('test-password')
    await button('Sign in').click()
    const title='Work order completion by release month'
    const workbook=await download('Download '+title+' as Excel')
    assert.match(workbook.suggestedFilename(),/release_month.*xlsx/)
    const dialog=page.getByRole('dialog')
    for(const width of [390,820,1440]){
      await page.setViewportSize({width,height:850})
      await button('Customize Report').press('Enter')
      await dialog.waitFor()
      assert(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth+1))
      await button('Clear All').click()
      assert(await button('Download selected reports as PDF').isDisabled())
      await dialog.getByLabel(title,{exact:true}).check()
      await dialog.getByLabel('Remember My Selection').check()
      const file=await download('Download selected reports as PDF')
      if(width===390) await file.saveAs(process.env.FIELD_PLANNER_SECTION_PDF)
      await button('Cancel').click()
      await button('Customize Report').click()
      assert.equal(await dialog.locator('fieldset input:checked').count(),1)
      await button('Restore Default').click()
      assert((await dialog.locator('fieldset input:checked').count())>20)
      await page.keyboard.press('Escape')
    }
    // Simulate a successful late response even if the browser ignores AbortController.
    await page.evaluate(()=>{
      const original=window.fetch
      window.scopes=[]
      window.oldResultClicked=false
      const click=HTMLAnchorElement.prototype.click
      HTMLAnchorElement.prototype.click=function(){
        if(this.download==='previous.xlsx') window.oldResultClicked=true
        else click.call(this)
      }
      window.fetch=(url,options)=>{
        if(!String(url).endsWith('/section-export')) return original(url,options)
        window.scopes.push(JSON.parse(options.body))
        if(window.scopes.length===1) return new Promise(resolve=>{
          window.finishOld=()=>resolve(new Response('old',{headers:{'Content-Disposition':'attachment; filename="previous.xlsx"'}}))
        })
        if(window.scopes.length===2) return Promise.resolve(new Response('{"error":"Please retry"}',{status:503}))
        return original(url,options)
      }
    })
    const excel=button('Download '+title+' as Excel')
    await excel.click()
    assert(await excel.isDisabled())
    await page.getByLabel('Overview technician',{exact:true}).selectOption({index:1})
    await excel.waitFor()
    await page.evaluate(()=>window.finishOld())
    await excel.click()
    await download('Retry')
    const {scopes,stale}=await page.evaluate(()=>({scopes:window.scopes,stale:window.oldResultClicked}))
    assert.equal(stale,false)
    assert.notDeepEqual(scopes[0].filters,scopes[1].filters)
    assert.deepEqual(scopes[1],scopes[2])
    assert.deepEqual(errors,[])
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
