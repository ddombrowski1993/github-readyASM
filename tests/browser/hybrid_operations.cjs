const {chromium} = require('playwright')
const assert = require('node:assert/strict')
const origin = 'http://127.0.0.1:' + Number(process.argv[2])
;(async()=>{
  const browser = await chromium.launch()
  try {
    for (const user of ['member','manager','admin']) {
      const page = await browser.newPage({viewport:{width:user==='member'?390:1400,height:890}})
      page.setDefaultTimeout(15000)
      await page.route('**/*',r=>r.request().url().startsWith(origin + '/') ? r.continue() : r.abort())
      const button=name=>page.getByRole('button',{name,exact:true})
      for(const [name,key,tab,legacy] of [
        ['Site Visits','list','Visit list','Visit List'],
        ['Deferred Work Orders','available','Available work','Available Work'],
        ['Brand Enhancement','history','Completion history','Completed Stores / History']]) {
        await page.goto(origin+'/?page='+encodeURIComponent(name)+'&workspace=3')
        if(key==='list') {
          await page.locator('[name=identifier]').fill(user)
          await page.locator('[name=password]').fill('test-password')
          await button('Sign in').click()
        }
        if(key==='history') {
          await page.getByLabel('Service year').fill('2025')
          await button('Load service year').click()
        }
        if(key==='list') await page.getByLabel('Annual tools').selectOption(key)
        else await button(tab).click()
        const compare=page.locator('a[href*="fp_view='+key+'"]')
        if(key==='history') assert.ok((await compare.getAttribute('href')).includes('fp_year=2025'))
        await compare.click()
        await page.getByRole('tab',{name:legacy,selected:true,exact:true}).waitFor()
        assert.equal(await page.locator('[data-testid=stException]').count(),0)
        if(key==='history') assert.equal(await page.getByRole('spinbutton',{name:'Service Year'}).inputValue(),'2025')
        await page.getByRole('link',{name:'← Return to React '+name}).click()
        if(key==='list') assert.equal(await page.getByLabel('Annual tools').inputValue(),key)
        else assert.equal(await button(tab).getAttribute('aria-pressed'),'true')
        assert.equal(await page.getByLabel('Workspace',{exact:true}).inputValue(),'3')
      }
      assert.equal(await page.getByLabel('Service year').inputValue(),'2025')
      await button('BET territories').click()
      assert.equal(await page.getByLabel('Assignment layer').inputValue(),'bet')
      await page.goto(origin+'/?page=Work+Order+Analytics&workspace=3')
      const nav=page.getByRole('navigation',{name:'Work order sections'})
      for(const section of ['Overview','Daily changes','Technician performance','Work categories',
          'Duration review','Cancellations','Upload history','Duration settings','Work order explorer']) {
        const control=nav.getByRole('button',{name:section,exact:true})
        await control.click()
        assert.equal(await control.getAttribute('aria-pressed'),'true')
        assert.ok(await page.evaluate(()=>document.activeElement.closest('[id^=order-]')!==null))
      }
      await button('View WO-member').waitFor()
      await page.locator('a[href*="fp_view=explorer"]').click()
      await page.getByRole('tab',{name:'Work Order Explorer',selected:true,exact:true}).waitFor()
      assert.equal(await page.locator('[data-testid=stException]').count(),0)
      await page.getByRole('link',{name:'← Return to React Work Order Analytics'}).click()
      await page.locator('#order-explorer h2:focus').waitFor()
      await button('View WO-member').waitFor()
      await page.close()
    }
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
