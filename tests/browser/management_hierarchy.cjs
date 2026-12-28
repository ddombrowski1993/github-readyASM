const { chromium } = require('playwright')
const assert = require('node:assert/strict')

const url = 'http://127.0.0.1:' + Number(process.argv[2])
const button = (page, name) => page.getByRole('button', {name, exact: true})
const label = (page, name) => page.getByLabel(name, {exact: true})

;(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']})
  const errors = []
  async function signIn(id, width, view) {
    const page = await browser.newPage({viewport: {width, height: 850}, isMobile: width < 600, hasTouch: width < 600})
    page.setDefaultTimeout(16000)
    page.on('pageerror', e => errors.push(e.message))
    await page.route('https://**/*', r => r.abort())
    await page.goto(url + '/?' + new URLSearchParams({page:view, workspace:id}))
    await page.locator('[name=identifier]').fill('lake' + id)
    await page.locator('[name=password]').fill('test-password')
    await button(page, 'Sign in').click()
    return page
  }
  async function checkWidth(page) {
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
  }
  try {
    const director = await signIn(10, 1440, 'Manager tools')
    const rsm = await signIn(11, 390, 'Manager tools')
    const off = (page, n) => page.getByText(new RegExp('Off today · ' + n + ' active · ' + n + ' attendance events'))
    for (const [page, stores, complete] of [[director,240,'10 completed of 50'],[rsm,120,'3 completed of 23']]) {
      await off(page, 0).waitFor()
      await page.getByText(new RegExp(complete)).waitFor()
      assert.match(await page.getByRole('button',{name:/Active stores/i}).first().innerText(), new RegExp('\\b'+stores+'\\b'))
      await checkWidth(page)
    }
    for (const [id,width] of [[101,390],[103,1440]]) {
      const asm = await signIn(id,width,'Call-Off & PTO')
      await button(asm,'Add Event').click()
      await label(asm,'Employee').selectOption({label:'Alex Reed'})
      await label(asm,'Event type').selectOption('PTO')
      await label(asm,'Status').selectOption('Approved')
      const saved = asm.waitForResponse(r=>r.url().endsWith('/attendance') && r.request().method()==='POST')
      await button(asm,'Save entry').click()
      assert.ok((await saved).ok())
      await checkWidth(asm)
      await asm.close()
    }
    for (const [page,n] of [[director,2],[rsm,1]]) {
      await button(page,'Refresh totals').click()
      await off(page,n).waitFor()
      await button(page,'Compare equipment snapshots').click()
      await page.locator('.equipment-rank').first().waitFor()
      const stats = () => page.locator('.equipment-counts b').allTextContents()
      assert.deepEqual(await stats(),page===director ? ['40','10','30','25%'] : ['20','3','17','15%'])
      for (const name of ['Director 10','Region 11','Area 101','Alex Reed']) {
        await page.locator('.equipment-rank').filter({hasText:name}).click()
      }
      await page.locator('.equipment-rank').filter({hasText:'Oven'}).waitFor()
      assert.deepEqual(await stats(),['10','1','9','10%'])
      await checkWidth(page)
      await button(page,'Clear equipment scope').click()
      await page.locator('.equipment-rank').filter({hasText:'Director 10'}).waitFor()
    }
    await label(director,'Reporting manager').selectOption('11')
    await off(director,1).waitFor()
    await director.getByText(/3 completed of 23/).waitFor()
    for (const [page,action] of [[director,'Map managed stores'],[rsm,'Map all stores']]) {
      await button(page,action).click()
      const map = page.getByRole('region',{name:'Managed stores by area'})
      await map.locator('.leaflet-marker-icon[title="Store 10101"]').waitFor()
      assert.equal(await map.locator('.leaflet-marker-icon[title^="Store "]').count(),120)
      await checkWidth(page)
      await button(page,'Back to comparison').click()
    }
    await button(director,'Manager roll-up report').click()
    await button(director,'Generate report').click()
    const [file] = await Promise.all([director.waitForEvent('download'),button(director,'Download Excel').click()])
    await file.saveAs(process.env.ORG_REPORT)
    await rsm.reload()
    await off(rsm,1).waitFor()
    assert.deepEqual(errors,[])
    console.log('Two independent ASM writes, refreshed RSM and director, equipment, scoped map and export passed')
  } catch (error) {
    for (const context of browser.contexts()) for (const page of context.pages()) {
      console.log(page.url(), (await page.locator('body').innerText()).slice(-670))
    }
    throw error
  } finally {
    await browser.close()
  }
})().catch(error=>{console.error(error);process.exitCode=1})
