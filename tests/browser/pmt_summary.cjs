const {chromium}=require('playwright')
const assert=require('node:assert/strict')
;(async()=>{
 const browser=await chromium.launch()
 try{
  for (const [user,width] of [['member',390],['manager',1440],['admin',1280]]) {
   const page=await browser.newPage({viewport:{width,height:860},isMobile:width<500})
   page.setDefaultTimeout(10000)
   await page.goto('http://127.0.0.1:'+Number(process.argv[2])+'/?page=PMT+Monthly+Scheduler&workspace=3&run=1')
   await page.locator('[name=identifier]').fill(user)
   await page.locator('[name=password]').fill('test-password')
   await page.getByRole('button',{name:'Sign in',exact:true}).click()
   await page.getByText(/1 active stop against 4 assigned stores/).waitFor()
   await page.getByText('Selected schedule summary · #1',{exact:true}).click()
   await page.locator('.import-counts span').filter({hasText:'Saved stores'}).getByText('8',{exact:true}).waitFor()
   for(const [title,note] of [['Manual completions counted','Completed on 2027-01-11'],['Other completed statuses excluded','Prior status']]){
    const summary=page.getByText(title+' · 1',{exact:true})
    await summary.click()
    const panel=summary.locator('..')
    const cell=panel.getByRole('cell',{name:note,exact:true})
    await cell.waitFor()
    const search=panel.getByPlaceholder('Find completion evidence…')
    await search.fill('no such record')
    assert.equal(await cell.count(),0)
    await search.fill(note)
    await cell.waitFor()
    await summary.click()
   }
   assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
   await page.close()
  }
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1})
