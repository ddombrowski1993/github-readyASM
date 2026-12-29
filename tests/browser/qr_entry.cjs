const assert = require('node:assert/strict')
const fs = require('node:fs')
const {execFileSync} = require('node:child_process')
const {chromium, webkit} = require('playwright')
const base = 'http://127.0.0.1:' + Number(process.argv[2])
const engine = process.env.FORMS_WEBKIT === '1' ? webkit : chromium
const decode = input => execFileSync(process.env.QR_TEST_PYTHON, ['-c', `
import sys, io, zxingcpp
from PIL import Image
image = Image.open(io.BytesIO(sys.stdin.buffer.read())).convert("RGB")
print(zxingcpp.read_barcode(image).text)
`], {input,encoding:'utf8'}).trim()
const button = (p,name)=>p.getByRole('button',{name,exact:true}).first()

async function page(browser) {
  const p = await browser.newPage({viewport:{width:375,height:812}, isMobile:true,hasTouch:true})
  p.setDefaultTimeout(15000)
  await p.route('**/*',r=>new URL(r.request().url()).origin===base ? r.continue() : r.abort())
  return p
}
async function scan(browser,owner,audience) {
  if (audience==='anyone') await button(owner,'Switch to anyone with the link').click()
  const selector=owner.getByLabel('Who can open this link?')
  assert.equal(await selector.inputValue(),audience)
  await button(owner,'Create link').click()
  const expected = await owner.getByLabel('Shareable link',{exact:true}).inputValue()
  const qr = owner.getByAltText('Scan to open the response form')
  await qr.waitFor()
  const screen = decode(await qr.screenshot())
  const [download] = await Promise.all([owner.waitForEvent('download'),button(owner,'Download QR code').click()])
  const suffix=audience==='anyone' ? 'no-sign-in' : 'sign-in-required'
  assert(download.suggestedFilename().startsWith('Form-'+suffix+'-'))
  const label=audience==='anyone' ? 'No sign-in required' : 'Sign-in required'
  assert((await owner.locator('.fd-qr-access').innerText()).includes(label))
  const address = decode(fs.readFileSync(await download.path()))
  assert(address===screen && address===expected && new URL(address).origin===base, 'QR address mismatch')
  if(audience==='anyone'){
    const broken=await page(browser)
    const path=new URL(address)
    path.hash=''
    await broken.goto(path.href)
    await broken.getByText('Incomplete form link',{exact:true}).waitFor()
    assert.equal(await broken.locator('input[type=password]').count(),0)
    await broken.close()
  }
  const guest = await page(browser)
  const [res] = await Promise.all([
    guest.waitForResponse(r=>r.url()===base+'/api/forms/start'),
    guest.goto(address)
  ])
  console.log(audience,'signed-out start',res.status())
  if(audience==='anyone') {
    assert.equal(res.status(),200)
    await guest.getByText('Item 0',{exact:false}).first().waitFor()
    const [encoded] = await Promise.all([
      guest.waitForResponse(r=>r.url()===base+'/api/forms/start'),
      guest.goto(address.replace('#collect=','#collect%3D')+'?source=scan')
    ])
    assert.equal(encoded.status(),200)
    await guest.getByText('Item 0',{exact:false}).first().waitFor()
    assert.equal(await guest.locator('input[type=password],.sidebar,.topbar').count(),0)
    for(const input of await guest.getByPlaceholder('Your answer',{exact:true}).all()) await input.fill('Sample')
    await button(guest,'Review answers').click()
    await button(guest,'Submit').click()
    await guest.getByText('Response submitted',{exact:true}).waitFor()
  } else {
    assert.equal(res.status(),401)
    await guest.getByText('Sign in to respond',{exact:true}).waitFor()
    await guest.goto(address.replace('/#','/?respond=1#'))
    await guest.getByText('Sign in to respond',{exact:true}).waitFor()
    assert.equal(await guest.getByPlaceholder('Your answer').count(),0)
  }
  await guest.close()
  await button(owner,'Done').click()
}
;(async()=>{
  const browser = await engine.launch({executablePath:engine===webkit ? process.env.WEBKIT_EXECUTABLE : undefined})
  try {
    const owner=await page(browser)
    owner.on('dialog',d=>d.accept())
    await owner.goto(base+'/?page=Forms%20%26%20Assessments&workspace=3')
    await owner.locator('[name=identifier]').fill('member')
    await owner.locator('[name=password]').fill('test-password')
    await button(owner,'Sign in').click()
    await button(owner,'Collect Responses').click()
    await scan(browser,owner,'authenticated')
    await scan(browser,owner,'anyone')
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
