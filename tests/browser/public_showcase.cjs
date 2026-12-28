// Exercise the public sign-in page only on the disposable React test server.
const assert = require('node:assert/strict')
const {chromium} = require('playwright')
const port = Number(process.argv[2])
assert(Number.isInteger(port) && port > 0 && port < 65536)
const origin = 'http://127.0.0.1:' + port

async function check(browser, width, height) {
  const mobile = width < 500
  const page = await browser.newPage({viewport: {width, height}, isMobile: mobile, hasTouch: mobile})
  const errors = [], media = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('request', request => {
    if (request.url().includes('/showcase/')) media.push(new URL(request.url()))
  })
  const button = name => page.getByRole('button', {name})
  const start = button(/Play Discover Field Planner/)
  const activate = target => mobile ? target.tap() : target.click()
  const player = page.getByRole('dialog', {name: 'Discover Field Planner'})
  const video = player.locator('video')
  const checkWidth = async () => assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  async function waitForMedia(ready) {
    // Use page.evaluate so this check works with the application's strict CSP.
    for (let attempt = 0; attempt < 200; attempt++) {
      if (await page.evaluate(ready)) return
      await page.waitForTimeout(100)
    }
    assert.fail('Video or caption did not load at ' + width + 'px')
  }
  await page.goto(origin)
  await start.waitFor()
  await page.locator('.showcase-preview img').evaluate(image => image.decode())
  assert.deepEqual(media.map(url => url.pathname), ['/showcase/preview.webp'])
  const version = media[0].searchParams.get('v')
  assert(version)
  assert((await start.innerText()).includes('5:55'))
  assert.equal(await page.locator('video').count(), 0)
  await checkWidth()
  for (const name of ['Sign in', 'Create an account', 'Recover an account']) assert(await button(name).isVisible())
  const identifier = page.locator('[name=identifier]')
  await identifier.fill('outside')
  await activate(start)
  await player.waitFor()
  await waitForMedia(() => {
    const v = document.querySelector('video')
    return v.currentTime > .1 && !v.paused && v.textTracks[0]?.cues?.length
  })
  assert(await video.evaluate(v => v.controls && v.playsInline && v.videoWidth === 1920
    && Math.abs(v.duration - 355) < .1 && v.textTracks[0].mode === 'showing'))
  assert(await player.evaluate(d => d.scrollWidth <= d.clientWidth))
  const assets = await player.locator('video, track, a').evaluateAll(elements =>
    elements.flatMap(el => [el.src || el.href, el.poster].filter(Boolean)))
  assert.equal(assets.length, 6)
  assert(assets.every(url => new URL(url).searchParams.get('v') === version))
  for (const [seconds, expected] of [[4, 'Designed for the managers of maintenance.'],
    [260, 'regional service manager'], [350, 'One platform.']]) {
    await video.evaluate((v, time) => { v.pause(); v.currentTime = time }, seconds)
    await waitForMedia(() => {
      const v = document.querySelector('video')
      return !v.seeking && v.readyState >= 2 && v.textTracks[0].activeCues.length > 0
    })
    const caption = await video.evaluate(v => v.textTracks[0].activeCues[0].text)
    assert(caption.replace(/\s+/g, ' ').includes(expected), caption)
  }
  assert.equal((await page.request.get(origin + '/api/session')).status(), 401)
  assert.equal((await page.request.get(origin + '/api/workspaces/3/profile')).status(), 401)
  await video.evaluate(v => v.requestFullscreen())
  assert(await video.evaluate(v => document.fullscreenElement === v))
  await page.evaluate(() => document.exitFullscreen())
  const filename = mobile ? 'field-planner-720p.mp4' : 'field-planner.mp4'
  const link = player.getByRole('link', {name: mobile ? 'Smaller MP4' : 'Download MP4'})
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    activate(link),
  ])
  assert.equal(download.suggestedFilename(), filename)
  assert.equal(await download.failure(), null)
  const {readFileSync} = require('node:fs')
  const {join} = require('node:path')
  const actual = readFileSync(await download.path())
  const original = readFileSync(join(process.env.FIELD_PLANNER_BROWSER_DIST, 'showcase', filename))
  assert(actual.equals(original))
  assert((await link.getAttribute('title')).includes((original.length / 1e6).toFixed(1) + ' MB'))
  if (mobile) {
    // Decode the separate download too. The inline player uses the full HD source.
    await video.evaluate(async (v, url) => {
      v.src = url
      await v.play()
    }, await link.getAttribute('href'))
    await waitForMedia(() => {
      const v = document.querySelector('video')
      return v.currentTime > .1 && v.videoWidth === 1280 && Math.abs(v.duration - 355) < .1
    })
  }
  if (mobile) await activate(button('Close video'))
  else await page.keyboard.press('Escape')
  await player.waitFor({state: 'detached'})
  assert.equal(await identifier.inputValue(), 'outside')
  await page.route(/\/showcase\/[^?]+\.mp4(?:\?.*)?$/, route => route.abort())
  await activate(start)
  await player.getByRole('alert').waitFor()
  await activate(button('Close video'))
  await page.locator('[name=password]').fill('test-password')
  await activate(button(/^Sign in$/))
  await button('Account menu').waitFor()
  await checkWidth()
  assert.deepEqual(errors, [])
  await page.close()
}

;(async () => {
  const browser = await chromium.launch({executablePath: process.env.FILM_CHROME})
  try {
    await check(browser, 1440, 900)
    await check(browser, 390, 844)
  } finally {
    await browser.close()
  }
})().catch(error => { console.error(error); process.exitCode = 1 })
