const {chromium} = require('playwright')
const assert = require('node:assert/strict')
;(async()=>{
 const browser=await chromium.launch()
 try {
  for(const [user,width] of [['member',390],['manager',1440],['admin',1280]]){
   const page=await browser.newPage({viewport:{width,height:860},isMobile:width<500})
   page.setDefaultTimeout(10000)
   await page.goto('http://127.0.0.1:'+Number(process.argv[2])+'/?page=dashboard&workspace=3')
   await page.locator('[name=identifier]').fill(user)
   await page.locator('[name=password]').fill('test-password')
   await page.getByRole('button',{name:'Sign in',exact:true}).click()
   const panel=page.getByRole('region',{name:'Dashboard records'})
   for(const [name,expected] of [['Active PMT runs','January cycle'],['Missing home base','Field Technician'],
     ['Missing coordinates','204'],['No qualifying PMT stop','204'],['Scheduled today','In Progress'],['Completed this week','Calibration'],
     ['Needs rescheduling','PMT'],['Employees off today','Field Technician'],
     ['Available deferred work orders','WO-available'],['Open follow-ups','Item 1']]){
     await page.locator('button.stat').filter({hasText:name}).click()
     await panel.getByRole('cell',{name:expected,exact:true}).first().waitFor()
     if(name==='Open follow-ups'){
       await panel.getByText('29 matching records').waitFor()
       await panel.getByRole('button',{name:'Next',exact:true}).click()
       await panel.getByRole('cell',{name:'Item 27',exact:true}).waitFor()
       await panel.getByPlaceholder('Find dashboard records…').fill('Item 16')
       await panel.getByRole('button',{name:'Search records'}).click()
       await panel.getByText('1 matching record',{exact:true}).waitFor()
       await panel.getByRole('cell',{name:'Item 16',exact:true}).waitFor()
     }
     assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1))
     await panel.getByRole('button',{name:'Close records'}).click()
   }
   await page.getByRole('button',{name:/^Active employees 2/}).click()
   assert.equal(await page.getByLabel('Directory status',{exact:true}).inputValue(),'active')
   await page.getByText('2 results',{exact:true}).waitFor()
   await page.getByRole('button',{name:'Reset directory filters'}).click()
   await page.getByRole('cell',{name:'Retired staff',exact:true}).waitFor()
   await page.close()
  }
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1})
