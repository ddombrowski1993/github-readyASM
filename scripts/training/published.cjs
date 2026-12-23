// Populate a fresh studio workspace through the ordinary scheduler before capture.
module.exports=async function publishPracticeRun(p,origin,lesson){
  const bet=lesson==='44'
  const button=name=>p.getByRole('button',{name,exact:true})
  const field=name=>p.getByLabel(name,{exact:true})
  const period=bet?'Custom date range':'Custom end date'
  const service=bet?'BET':'Calibration'
  await button('Schedule Planning').click()
  await button(service+' Scheduler').click()
  if(bet)await field('Brand Enhancement team').selectOption({label:'Lakeside'})
  else{
    const tech=field('Calibration technician')
    await tech.selectOption({label:await tech.locator('option',{hasText:'Eli Park'}).innerText()})
    await field('Start date').fill('2027-01-11')
  }
  await field('Schedule period').selectOption({label:period})
  if(bet)await field('First work day').fill('2027-01-11')
  await field(bet?'Last work day':'End date').fill('2027-01-15')
  await field('Stores per day').fill('2')
  await button('Generate '+service+' draft').click()
  await field(bet?'Schedule name':'Calibration schedule name').fill(bet?'Lake BET Week':'Eli Lake January')
  await field('Confirm publishing the reviewed '+service+' draft').check()
  await button('Publish '+service+' schedule').click()
  await p.getByText(bet?/Published 5 Brand Enhancement/:/Published Calibration schedule #/).first().waitFor()
  await p.goto(origin)
  await button('Account menu').waitFor()
  if(await button(service+' Scheduler').isVisible())await button('Schedule Planning').click()
}
