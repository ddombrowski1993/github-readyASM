const {chromium} = require('playwright')
const assert = require('node:assert/strict')
const origin = 'http://127.0.0.1:' + Number(process.argv[2])

async function exercise(browser, user, view, modern, legacy) {
  const page = await browser.newPage({viewport:{width:user==='member'?390:1400,height:890}})
  page.setDefaultTimeout(20000)
  await page.route('**/*',r=>r.request().url().startsWith(origin + '/') ? r.continue() : r.abort())
  const button = name => page.getByRole('button',{name,exact:true})
  await page.goto(origin + '/?page=Employees&workspace=3' + (user==='member'?'&view=claims':''))
  await page.locator('[name=identifier]').fill(user)
  await page.locator('[name=password]').fill('test-password')
  await button('Sign in').click()
  await button('Employee list').waitFor()
  if (user==='member') assert.equal(await button('User accounts').count(),0)
  async function compare(name, key) {
    await page.locator('a[href*="fp_view='+key+'"]').click()
    const back=page.getByRole('link',{name:'← Return to React '+name})
    await back.waitFor({state:'attached'})
    if(name==='Employees') await page.getByRole('tab',{name:legacy,selected:true,exact:true}).waitFor()
    else await page.locator('[data-testid=stFileUploader]').first().waitFor()
    assert.equal(await page.locator('[data-testid=stException]').count(),0)
    assert.equal(new URL(await back.getAttribute('href'),origin).searchParams.get('view'),key)
    await back.click()
    assert.equal(await page.getByLabel('Workspace',{exact:true}).inputValue(),'3')
  }
  await button(modern).click()
  await compare('Employees',view)
  assert.equal(await button(modern).getAttribute('aria-pressed'),'true')
  await page.goto(origin + '/?page=Stores&workspace=3')
  await button('Review store workbook').click()
  await compare('Stores','import')
  await page.getByLabel('Store workbook',{exact:true}).waitFor({state:'attached'})
  await page.close()
}
;(async()=>{
  const browser = await chromium.launch()
  try{
    await exercise(browser,'member','teams','Teams','Teams')
    await exercise(browser,'manager','claims','User accounts','User Accounts')
    await exercise(browser,'admin','inactive','Inactive employees','Inactive Employees')
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
