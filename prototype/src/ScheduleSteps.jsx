import React from 'react'
import {Button,focusTask} from './ui'

export function focusSection(id) {
  focusTask(document.getElementById(id))
}

export function ScheduleSetup({service, navigate}) {
  const teams = service==='BET'
  const layer = service.toLowerCase()
  return <div className="schedule-setup">
    <strong>{teams ? 'No active Brand Enhancement teams are available.' :
      service==='PMT' ? 'No active PMT assignments are available in this workspace.' :
        'No active Calibration technicians are available.'}</strong>
    <p>{teams ? 'Pair active Brand Enhancement employees in Teams, then assign their stores.' :
      'Add or activate a '+service+' technician, then assign stores to build a route.'}</p>
    <div className="help-actions">
      <Button destination="Employees" variant="primary" onClick={()=>navigate('Employees','',
        teams ? {view:'teams'} : {view:'add',suggestedRole:layer})}>{teams?'Open Teams':'Add '+service+' technician'}</Button>
      <Button destination="Areas & Maps" onClick={()=>navigate('Areas & Maps','',{layer})}>Assign {service} stores</Button>
    </div>
  </div>
}

export default function ScheduleSteps({service, draft, initialRun, navigate}) {
  React.useEffect(()=>{
    if(initialRun) focusSection('published')
  },[])
  React.useEffect(()=>{
    if(draft) focusSection('review')
  },[!!draft])
  return <>
    <h1>{service} Scheduler</h1>
    <nav className="directory-tabs" aria-label={service+' schedule sections'}>
      <Button onClick={()=>focusSection('create')}>Create Schedule</Button>
      {draft && <Button variant="primary" onClick={()=>focusSection('review')}>Review Draft Schedule</Button>}
      <Button onClick={()=>focusSection('published')}>Published Schedules</Button>
      {service==='BET' && <Button destination="Brand Enhancement" navigate={navigate}>BET Service Tracker</Button>}
    </nav>
    <p>{draft ? 'Setup ready for the generated selection. Review the proposed stops and constraints before confirming publication.'
      : 'Choose people, dates and capacity. Generate a draft to check the route before publishing.'} Working drafts stay on this page until you leave. Publishing saves operational work.</p>
  </>
}
