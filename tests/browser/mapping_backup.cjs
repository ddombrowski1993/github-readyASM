const assert = require('node:assert/strict')
const fs = require('node:fs/promises')

module.exports = async function checkMappingBackup(page, user, record) {
  const button = name => page.getByRole('button',{name,exact:true})
  const label = name => page.getByLabel(name,{exact:true})
  await page.getByText('Advanced import tools',{exact:true}).click()
  const [download] = await Promise.all([page.waitForEvent('download'),button('Back up saved mappings').click()])
  const bytes = await fs.readFile(await download.path())
  const saved = JSON.parse(bytes)
  assert.equal(saved.record,record)
  assert.equal(saved.workspace,'3')
  assert.ok(saved.patterns['Vendor '+user])
  assert.doesNotMatch(bytes.toString(), /555-0141|Imported |Dallas|Sample /)
  await page.getByText('Recover mappings from a backup',{exact:true}).click()
  const upload = obj => label('Mapping backup').setInputFiles({name:'backup.json',mimeType:'application/json',
    buffer:Buffer.from(JSON.stringify(obj))})
  for (const invalid of [{...saved,workspace:'4'}, {...saved,record:'other'}, {...saved,patterns:{wrong:{unexpected:'123'}}}]) {
    await upload(invalid)
    await page.getByText(/Choose a valid .* mapping backup/).waitFor()
    assert.equal(await label('Backup mapping').count(),0)
  }
  await upload(saved)
  await label('Backup mapping').selectOption('Vendor '+user)
  await button('Preview backup mapping').click()
  await page.getByText(/Some saved columns are missing/).waitFor()
  assert.equal(await label('Mapping name').inputValue(),'')
  assert.ok(await button('Import '+record+'s').isDisabled())
  const [field, header] = record === 'store' ? ['Store number','Site Number'] : ['Full name','Full Name']
  await label(field).selectOption(header)
  await button('Update preview').click()
  await page.getByText(/Some saved columns are missing/).waitFor({state:'hidden'})
  const recovered = 'Recovered '+user
  await label('Mapping name').fill(recovered)
  await button('Save workbook mapping').click()
  await label('Saved mapping').selectOption(recovered)
  const patterns = await (await page.request.get(new URL('/api/workspaces/3/'+record+'-import/patterns',page.url()).href)).json()
  assert.equal(patterns[recovered][record==='store'?'store_number':'full_name'],header)
  assert.deepEqual(patterns['Vendor '+user],saved.patterns['Vendor '+user])
  if (process.env.FIELD_PLANNER_TEMPORARY_MAPPING_FIXTURE === '1') {
    // Only per-workbook recovery is supported until durable storage is enabled.
    assert.equal(await page.getByText('Restore missing mappings to this workspace',{exact:true}).count(),0)
    const path='/api/workspaces/3/'+record+'-import/patterns'
    const denied=await page.request.post(new URL(path+'/recover',page.url()).href,{
      headers:{Origin:new URL(page.url()).origin}, data:{backup:saved,confirm:false}
    })
    assert.equal(denied.status(),503)
    assert.deepEqual(await (await page.request.get(new URL(path,page.url()).href)).json(),patterns)
    return
  }
  await page.getByText('Restore missing mappings to this workspace',{exact:true}).click()
  const extra = 'Private copy '+user
  const batch = {...saved,patterns:{[extra]:patterns[recovered],['Vendor '+user]:patterns[recovered]}}
  await label('Saved mappings file').setInputFiles({name:'review.json',mimeType:'application/json',
    buffer:Buffer.from(JSON.stringify(batch))})
  await button('Review saved mappings').click()
  await page.getByText('Keep existing',{exact:true}).waitFor()
  assert.ok(await button('Restore missing mappings').isDisabled())
  await label('Confirm restoring 1 missing mapping').check()
  await button('Restore missing mappings').click()
  await page.getByText(/1 mapping restored/).waitFor()
  await label('Saved mapping').selectOption(extra)
  const latest = await (await page.request.get(new URL('/api/workspaces/3/'+record+'-import/patterns',page.url()).href)).json()
  assert.deepEqual(latest[extra],patterns[recovered])
  assert.deepEqual(latest['Vendor '+user],patterns['Vendor '+user])
}
