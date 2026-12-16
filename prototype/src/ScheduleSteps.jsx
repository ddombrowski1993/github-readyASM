import React from 'react'
import {Button} from './ui'

export function focusSection(id) {
  const section=document.getElementById(id)
  if(!section) return
  section.tabIndex=-1
  section.focus({preventScroll:true})
  section.scrollIntoView({block:'start'})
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
