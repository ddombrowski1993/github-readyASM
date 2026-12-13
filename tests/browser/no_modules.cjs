const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const origin='http://127.0.0.1:'+Number(process.argv[2])
;(async()=>{
 const b=await chromium.launch()
 const errors=[]
 async function login(user) {
   const p=await b.newPage({viewport:{width:user==='member'?390:1280,height:880}})
   p.setDefaultTimeout(40000)
   p.on('pageerror',e=>errors.push(e.message))
   await p.goto(origin+'/?page=dashboard&workspace=3')
   await p.locator('[name=identifier]').fill(user)
   await p.locator('[name=password]').fill('test-password')
   await p.getByRole('button',{name:'Sign in'}).click()
   return p
 }
 try {
   const member=await login('member')
   await member.getByRole('heading',{name:'No modules are available for your account.'}).waitFor()
   assert.equal(await member.locator('nav[aria-label="Main navigation"] button').count(),0)
   assert.equal((await member.request.get(origin+'/api/workspaces/3/dashboard')).status(),403)
   assert.equal((await member.request.get(origin+'/api/register')).status(),200)
   const admin=await login('admin')
   await admin.getByRole('heading',{name:'Module & Feature Management'}).waitFor()
   assert.equal((await admin.request.get(origin+'/api/workspaces/3/map')).status(),403)
   await admin.getByRole('switch',{name:'Stores',exact:true}).click()
   await admin.locator('[role=switch][aria-label="Stores"][aria-checked=true]').waitFor()
   await member.reload()
   await member.getByRole('heading',{name:'Stores',exact:true}).first().waitFor()
   assert.equal((await member.request.get(origin+'/api/workspaces/3/directory/stores')).status(),200)
   await member.getByRole('button',{name:'Account menu'}).click()
   await member.getByRole('button',{name:'Sign out'}).click()
   await member.locator('[name=identifier]').waitFor()
   assert.deepEqual(errors,[])
 } finally {await b.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
