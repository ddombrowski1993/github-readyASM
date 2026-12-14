const {chromium} = require('playwright')
const assert = require('node:assert/strict')
const origin = 'http://127.0.0.1:' + Number(process.argv[2])

;(async()=>{
  const browser = await chromium.launch()
  try {
    const page = await browser.newPage({viewport:{width:1440,height:900}})
    page.setDefaultTimeout(60000)
    await page.route('**/*',r=>r.request().url().startsWith(origin + '/') ? r.continue() : r.abort())
    await page.goto(origin+'/?page=dashboard&workspace=3')
    await page.locator('[name=identifier]').fill('member')
    await page.locator('[name=password]').fill('test-password')
    await page.getByRole('button',{name:'Sign in'}).click()
    await page.getByRole('heading',{name:'Operations overview'}).waitFor()
    await page.locator('main .loading:visible').first().waitFor({state:'hidden'})
    assert.doesNotMatch(await page.locator('main').innerText(),/Open follow-ups|Available deferred work orders/i)
    for (const pathname of ['Follow_Ups','Deferred_Work_Orders']) {
      await page.goto(origin+'/legacy/'+pathname+'?fp_page=Stores&fp_workspace=3')
      await page.getByText('This module is currently disabled by an administrator.').waitFor()
      assert.equal(await page.locator('[data-testid=stException]').count(),0)
    }
    await page.goto(origin+'/legacy/?fp_page=dashboard&fp_workspace=3')
    await page.getByRole('tab',{name:'Today',exact:true}).waitFor()
    assert.equal(await page.locator('[data-testid=stException]').count(),0)
    assert.equal(await page.getByRole('tab',{name:'Follow-Ups'}).count(),0)
    assert.equal(await page.getByRole('link',{name:/Follow-Ups|Deferred Work Orders/i}).count(),0)
    await page.getByRole('link',{name:'← Return to React Dashboard'}).click()
    await page.getByRole('heading',{name:'Operations overview'}).waitFor()
    await page.goto(origin+'/legacy/PMT_Monthly_Scheduler?fp_page=PMT+Monthly+Scheduler&fp_workspace=3')
    await page.getByRole('tab',{name:/Export/}).last().click()
    await page.getByText('Generate a PMT draft to export it here.').waitFor()
    assert.equal(await page.getByText('Reconciliation Schedule Exports',{exact:true}).count(),0)
    assert.equal(await page.getByRole('tab',{name:/History & Revisions|Territory Reconciliation/}).count(),0)
    assert.equal(await page.locator('[data-testid=stException]').count(),0)
    await page.goto(origin+'/legacy/Scheduler?fp_page=BET+Scheduler&fp_workspace=3')
    await page.getByText('Advanced Routing Options',{exact:true}).first().waitFor()
    assert.equal(await page.getByText('Deferred Work Order Options',{exact:true}).count(),0)
    assert.equal(await page.locator('[data-testid=stException]').count(),0)
  } catch(error) {
    for (const context of browser.contexts()) for(const page of context.pages()) {
      console.error(new URL(page.url()).pathname, (await page.locator('[data-testid=stException]').allTextContents()).map(t=>t.slice(0,150)))
    }
    throw error
  } finally { await browser.close() }
})().catch(error=>{console.error(error);process.exitCode=1})
