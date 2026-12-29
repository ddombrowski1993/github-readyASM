const assert = require('node:assert/strict')
const {chromium, webkit} = require('playwright')
const origin = 'http://127.0.0.1:' + Number(process.argv[2])
const survey = 'New Site Turnover Survey'
const forms = 'Forms & Assessments'

async function verify(engine) {
  const browser = await engine.launch({executablePath:engine===webkit ? process.env.WEBKIT_EXECUTABLE : undefined})
  try {
    const p = await browser.newPage({viewport:{width:1440,height:900}})
    p.setDefaultTimeout(12000)
    await p.route('**/*', route=>new URL(route.request().url()).origin===origin ? route.continue() : route.abort())
    const button = name=>p.getByRole('button',{name,exact:true})
    const shot = async name=>{
      await p.waitForTimeout(200)
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      if(process.env.SURVEY_QA) await p.screenshot({path:process.env.SURVEY_QA+'/'+engine.name()+'-'+name+'.png'})
    }
    await p.goto(origin)
    await p.locator('[name=identifier]').fill('member')
    await p.locator('[name=password]').fill('test-password')
    await button('Sign in').click()
    const tools = button('Additional Tools')
    await tools.waitFor()
    if(await tools.getAttribute('aria-expanded')!=='true') await tools.click()
    assert.equal(await p.locator('#main-sidebar').getByTitle(survey,{exact:true}).count(),0)
    await p.locator('#main-sidebar').getByTitle(forms,{exact:true}).click()
    await button(survey).waitFor()
    await shot('forms')
    const search=p.getByLabel('Search forms',{exact:true})
    await search.fill('unrelated')
    await button(survey).waitFor({state:'hidden'})
    await search.fill('turnover')
    await button(survey).waitFor()
    await p.setViewportSize({width:375,height:812})
    await shot('forms-phone')
    await button(survey).click()
    await p.locator('.ts-landing').waitFor()
    await button('New Survey').waitFor()
    await button('My Forms').click()
    await button(survey).waitFor()
    await p.goto(origin+'/?page=Help&workspace=3')
    const row=p.locator('.training summary').filter({hasText:'Video 47 ·'})
    await row.waitFor()
    assert.equal(await row.locator('strong').innerText(),survey)
    for(const width of [1440,390,320]){
      await p.setViewportSize({width,height:850})
      await p.evaluate(d=>document.documentElement.dataset.theme=d,width===390?'dark':'light')
      await p.locator('[data-guide=videos]').filter({hasText:'Daily Operations'}).evaluate(el=>el.scrollIntoView())
      await shot('lessons-'+width)
    }
    await row.focus()
    await p.keyboard.press('Enter')
    await p.locator('video[src="/training/47.mp4"]').waitFor()
    await shot('lesson-open')
  } finally { await browser.close() }
}
;(async()=>{await verify(process.env.FORMS_WEBKIT==='1' ? webkit : chromium)})().catch(e=>{console.error(e);process.exitCode=1})
