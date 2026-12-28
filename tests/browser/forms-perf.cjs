// Bounded builder-only measurements. No HTTP, database, application server or disk bundle.
const assert = require('node:assert/strict')
const { createRequire } = require('node:module')
const { resolve } = require('node:path')
const { chromium } = require('playwright')
const prototype = resolve(__dirname, '../../prototype')
const esbuild = createRequire(resolve(prototype, 'package.json'))('esbuild')

const fixture = `
import React from 'react'
import {createRoot} from 'react-dom/client'
import './src/styles.css'
import Builder from './src/forms/Builder'
import './src/forms/workspace.css'
import {question,match,section} from './src/forms/builderModel'

const root=createRoot(document.getElementById('root'))
function Fixture({initial}){
  const [doc,setDoc]=React.useState(initial)
  React.useLayoutEffect(()=>{window.current=doc},[doc])
  return <div className="fa"><Builder doc={doc} onChange={setDoc} role="User"/></div>
}

// React must have committed the expected state before measuring the second frame.
// Ignore scrolling, hit testing, automation overhead and Playwright's actionability wait.
function measure(ready){
  const start=performance.now()
  window.measurement=new Promise((done,fail)=>{
    const frame=()=>{
      if(performance.now()-start>10000)return fail(Error('Expected update did not commit'))
      if(!ready())return requestAnimationFrame(frame)
      requestAnimationFrame(()=>done(Math.round((performance.now()-start)*10)/10))
    }
    requestAnimationFrame(frame)
  })
}
window.openForm=(n,chain)=>{
  const questions=[]
  for(let i=0;i<n;i++){
    const condition=chain&&i?{when:match(questions.at(-1))}:{}
    questions.push(question('yesno','Inspect unit '+(i+1)+'?',condition))
  }
  const doc={title:'Example visit',category:'Inspection',sections:[section('Walkthrough',...questions)]}
  measure(()=>window.current===doc)
  root.render(<Fixture key={doc.sections[0].id} initial={doc}/>)
  return window.measurement
}
window.arm=({kind,i,value})=>{
  const ready={
    select:()=>document.querySelector('article.fb-edit')?.id==='fb-'+window.current.sections[0].questions[i].id,
    edit:()=>window.current.sections[0].questions[i].text===value,
    tree:()=>document.querySelector('.fb-tree'),
    list:()=>document.querySelector('.fb:not(.fb-tree)')
  }
  window.measurement=null
  document.addEventListener(kind==='edit'?'input':'click',e=>{
    if(!e.isTrusted)throw Error('Expected native browser input')
    measure(ready[kind])
  },{capture:true,once:true})
}
`
const median = (a) => [...a].sort((a, b) => a - b)[Math.floor(a.length / 2)]

async function verifyTree(page) {
  await page.evaluate(() => window.openForm(200, true))
  const tab = (name) => page.getByRole('button', { name, exact: true })
  await tab('Tree').click()
  const cards = page.locator('.fb-select')
  const item = cards.nth(99)
  // Keyboard and search must still reach initially offscreen cards.
  await item.focus()
  await page.keyboard.press('Enter')
  const prompt = page.getByLabel('Question text', { exact: true })
  assert.equal(await prompt.inputValue(), 'Inspect unit 100?')
  await prompt.fill('Updated inspection')
  await page.locator('article.fb-edit [aria-label="Collapse"]').click()
  assert.equal(await cards.count(), 100)
  await tab('Expand').click()
  assert.equal(await cards.count(), 200)
  await page.locator('article.fb-edit [aria-label="Focus on branch"]').click()
  assert.equal(await cards.count(), 101)
  await tab('Show full form').click()
  const search = page.getByLabel('Find question')
  await search.fill('Inspect unit 200?')
  assert.equal(await cards.count(), 1)
  await cards.first().click()
  assert.equal(await prompt.inputValue(), 'Inspect unit 200?')
  await search.fill('')
  await tab('List').click()
  assert.equal(await cards.count(), 200)
  assert.match(await cards.nth(99).textContent(), /Updated inspection/)
  console.log('Tree keyboard selection, editing, collapse, expand, focus, search and list parity passed')
}

async function run(browser, bundle) {
  const page = await browser.newPage({ viewport: { width: 1240, height: 840 } })
  page.setDefaultTimeout(15000)
  await page.route('**/*', (route) => route.abort())
  const errors = []
  page.on('pageerror', (err) => errors.push(err.message))
  await page.setContent('<!doctype html><div id="root"></div>')
  for (const ext of ['css', 'js']) {
    const file = bundle.outputFiles.find((f) => f.path.endsWith('.' + ext))
    await page[ext === 'css' ? 'addStyleTag' : 'addScriptTag']({ content: file.text })
  }
  async function event(params, action) {
    await page.evaluate((options) => window.arm(options), params)
    await action()
    const elapsed = await page.evaluate(() => window.measurement)
    assert.ok(Number.isFinite(elapsed))
    return elapsed
  }
  const view = (name) =>
    event({ kind: name.toLowerCase() }, () => page.getByRole('button', { name, exact: true }).click())
  console.log('Chromium', browser.version(), 'Node', process.version)
  // Pay one-time mount costs on a separate small document.
  await page.evaluate(() => window.openForm(2, false))
  const shapes = process.argv.includes('--tree-only') ? [] : [false, true]
  for (const chain of shapes)
    for (const n of [5, 25, 100, 200]) {
      const open = await page.evaluate(({ n, chain }) => window.openForm(n, chain), { n, chain })
      const cards = page.locator('.fb-select')
      assert.equal(await cards.count(), n)
      const select = [],
        edit = [],
        tree = [],
        updates = []
      const visits = [0.2, 0.6, 0.4, 0.8, n === 5 ? 0 : 0.99].map((f) => Math.floor(n * f))
      for (const i of visits) {
        select.push(await event({ kind: 'select', i }, () => cards.nth(i).click()))
        const input = page.getByLabel('Question text', { exact: true })
        await input.focus()
        await input.press('End')
        const value = (await input.inputValue()) + '!'
        edit.push(await event({ kind: 'edit', i, value }, () => page.keyboard.insertText('!')))
        updates.push({ i, value })
      }
      for (let iter = 0; iter < 3; iter++) {
        tree.push(await view('Tree'))
        assert.equal(await page.locator('.fb-tree .fb-select').count(), n)
        assert.equal(await page.locator('.fb-tree .fb-linked').count(), chain ? n - 1 : 0)
        assert.ok(
          await page.evaluate(
            (changes) =>
              changes.every(({ i, value }) => window.current.sections[0].questions[i].text === value),
            updates,
          ),
        )
        if (iter !== 2) await view('List')
      }
      console.log(
        JSON.stringify({ n, chain, open, select, edit, tree, medians: [select, edit, tree].map(median) }),
      )
    }
  await verifyTree(page)
  assert.deepEqual(errors, [])
}
;(async () => {
  const bundle = await esbuild.build({
    absWorkingDir: prototype,
    stdin: { contents: fixture, loader: 'jsx', resolveDir: prototype },
    bundle: true,
    minify: true,
    write: false,
    outfile: 'forms-perf.js',
    loader: { '.webp': 'dataurl' },
    define: { 'process.env.NODE_ENV': '"production"' },
  })
  const browser = await chromium.launch({ args: ['--no-sandbox'] })
  try {
    await run(browser, bundle)
  } finally {
    await browser.close()
  }
})().catch((error) => {
  console.error(error)
  process.exitCode = 1
})
