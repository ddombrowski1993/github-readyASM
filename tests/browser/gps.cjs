const {chromium} = require('playwright')
const assert = require('node:assert/strict')

;(async()=>{
  const browser=await chromium.launch()
  const page=await browser.newPage({viewport:{width:1440,height:920}})
  page.setDefaultTimeout(12000)
  const errors=[]
  page.on('pageerror',e=>{errors.push(e.message);console.error(e.message)})
  page.on('response',async r=>{if(r.status()>=400 && r.url().includes('/gps/'))console.error(await r.text())})
  await page.route('https://**/*',route=>route.abort())
  const button=name=>page.getByRole('button',{name,exact:true})
  const panel=title=>page.locator('.gps section.panel').filter({has:page.getByRole('heading',{name:title,exact:true})})
  async function fit(){
    const size=await page.evaluate(()=>[document.documentElement.scrollWidth,window.innerWidth])
    assert.ok(size[0]<=size[1]+1,'Horizontal overflow '+size)
  }
  try{
    await page.goto('http://127.0.0.1:'+Number(process.argv[2])+'/?workspace=3&page='+encodeURIComponent('GPS Activity & Store Visits'))
    await page.locator('[name=identifier]').fill('manager')
    await page.locator('[name=password]').fill('test-password')
    await button('Sign in').click()
    await panel('GPS Overview Summary').waitFor()
    await fit()
    await page.getByLabel('Technician',{exact:true}).selectOption('1')
    await panel('Historical Trends and Period Comparison').getByText('Month',{exact:true}).first().click()
    await panel('Weekly comparison').getByRole('row').filter({hasText:'2026-11-19'}).getByText('Week',{exact:true}).click()
    await panel('Daily Activity').getByRole('row').filter({hasText:'2026-11-20'}).getByText('Day',{exact:true}).click()
    await panel('Activity timeline').getByText('View',{exact:true}).first().click()
    await page.getByText('Supporting record',{exact:true}).waitFor()
    assert.equal(await page.getByLabel('Technician',{exact:true}).inputValue(),'1')
    assert.equal(await panel('Activity timeline').locator('.leaflet-container').count(),1)
    const [download]=await Promise.all([page.waitForEvent('download'),button('Download Selected activity as Excel').click()])
    assert.match(download.suggestedFilename(),/2026-11-20/)
    await button('Close detail').click()
    await panel('Individual Store Visits').getByText('View',{exact:true}).first().click()
    await panel('Events supporting this visit').getByText('travel',{exact:true}).first().waitFor()
    await button('Back to Overview').click()
    await panel('GPS Overview Summary').waitFor()
    await page.setViewportSize({width:820,height:950})
    await fit()
    await page.locator('.gps-period >button').click()
    const mode=page.getByLabel('Reporting period',{exact:true})
    for (const [name,range] of [
      ['Week','2026-11-16 – 2026-11-22'],
      ['Month','2026-11-01 – 2026-11-30'],
      ['Quarter','2026-10-01 – 2026-12-31'],
      ['All Available Data','2026-11-19 – 2026-12-18']
    ]) {
      await mode.selectOption(name)
      await page.locator('.gps-calendar').getByText(range,{exact:true}).waitFor()
    }
    await mode.selectOption('Multiple Months')
    await page.locator('button[aria-label^="2026-11-19"]').click()
    await button('Next month').click()
    await page.locator('button[aria-label^="2026-12-18 · Activity · uncertain coverage"]').click()
    await page.locator('.gps-calendar').getByText('2026-11-01 – 2026-12-31',{exact:true}).waitFor()
    await mode.selectOption('Custom Date Range')
    await button('Apply period').click()
    await page.locator('.gps-warning').filter({hasText:'25 dates outside coverage'}).waitFor()
    await page.locator('.gps-period >button').click()
    await button('Previous month').click()
    await mode.selectOption('Single Day')
    assert.ok(await page.locator('button[aria-label^="2026-11-10"]').isDisabled())
    assert.ok(await page.locator('button[aria-label^="2026-11-19 · No recorded activity"]').isEnabled())
    await page.locator('button[aria-label^="2026-11-20"]').press('Enter')
    await button('Apply period').click()
    await page.setViewportSize({width:390,height:844})
    for(const name of ['Overview','Daily Activity','Store Visits','Other Stops','Schedule & Assignment Comparison','Mileage & Route Analysis','Review Flags & Exceptions','Reports & Exports','Imports & Settings']){
      await page.locator('.gps-nav').getByText(name,{exact:true}).click()
      await page.locator(name==='Imports & Settings'?'.gps-form input[type=file]':'.gps-warning').waitFor()
      await fit()
    }
    await page.locator('input[type=file]').setInputFiles({name:'week.csv',mimeType:'text/csv',buffer:Buffer.from(
      'Vehicle Number,Driver Name,Date,Start Time,Start Time Zone,Arrival Time,Arrival Time Zone,Departure Time,Travel Time Seconds,Time There (Seconds),Time There,Idle Time (Seconds),Distance,Start Location,Stop Location,Store Number\n004,Field Technician,12/20/2026,7:00 AM,EST,8:00 AM,EST,9:00 AM,3600,3600,1h,900,10,Base,Shop,101\n')})
    await button('Preview GPS report').click()
    await button('Confirm import').click()
    await button('Open imported period').click()
    await panel('GPS Overview Summary').waitFor()
    await fit()
    assert.deepEqual(errors,[])
  }catch(e){
    console.error((await page.locator('main').innerText({timeout:1000}).catch(()=>'' )).slice(0,500))
    throw e
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
