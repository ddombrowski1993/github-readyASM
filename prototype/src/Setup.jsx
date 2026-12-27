import React, {useState} from 'react'
import {useDraftGuard} from './draftGuard'
import {Button, Panel, Select} from './ui'
import {useResource} from './live'
import {label, useEnabled} from './availability'
import {preference, remember} from './preferences'
import {landing} from './navigation'

const services = {
  pmt: {name:'PMT', page:'PMT Monthly Scheduler', settings:'Choose technicians, review each monthly target and released stores, then check route origins, workdays and holidays.'},
  bet: {name:'BET', page:'BET Scheduler', settings:'Choose a team, dates, daily capacity and workdays. Check availability and weather before committing to the route.'},
  calibration: {name:'Calibration', page:'Calibration', settings:'Choose a technician, dates, daily capacity, workdays and a route origin. Check the fallback if home coordinates are missing.'},
}
const titles = ['Confirm your area and services','Add your stores','Add your employees and teams',
  'Assign stores to your people','Check scheduling settings','Create and review a draft','Publish when you are ready','Manage your work']
const maps='Areas & Maps'

export function SetupBar({page,view,guide,navigate}) {
  const enabled=useEnabled()
  // On the live map, use the layer being edited even if the user switched services.
  const key=page===maps ? view : guide
  const service=Object.hasOwn(services,key) && services[key]
  const next=page==='Stores' ? ['Employees','Employees & Teams']
    : page==='Employees' && service ? [maps,service.name+' assignments',key]
    : page===maps && service ? [service.page,label(service.page)] : null
  const stage=page==='Stores' ? '1 of 4 · Stores' : page==='Employees' ? '2 of 4 · People'
    : page===maps ? '3 of 4 · Assignments' : page===service?.page ? '4 of 4 · Schedule' : ''
  return <nav className="setup-return" aria-label="Guided setup">
    <Button onClick={()=>navigate('Getting Started')}>Return to Setup</Button>
    <small><strong>{service?.name} {stage}</strong> Save before leaving this page.</small>
    {next && enabled(next[0]) && view!=='managed' && <Button
      onClick={()=>navigate(next[0],'',{guided:key,view:next[2]})}>Next · {next[1]}</Button>}
  </nav>
}

function coverageText(c) {
  return c ? c.assigned+' assigned · '+c.unassigned+' eligible unassigned · '+c.excluded+' excluded · '+c.review+
    ' assignments need review · '+c.missing+' assigned without map coordinates' : 'Coverage unavailable. Check directory and assignment access.'
}
function attention({unassigned,review,missing}) {
  return [unassigned && unassigned+' unassigned',review && review+' assignments need review',
    missing && missing+' assigned without map coordinates'].filter(Boolean).join(' · ')
}
const serviceList = data=>Object.keys(services).filter(key=>data.services[key])
function nextStep(data,key) {
  const facts=data.services[key]
  if(!facts) return 0
  if(!data.stores?.active) return 1
  if(!facts.people) return 2
  if(!facts.coverage?.assigned) return 3
  if(facts.draft) return 5
  return facts.published ? 7 : 4
}

export default function Setup({session,workspace,name,dashboard,navigate,onExpired}) {
  const enabled=useEnabled()
  const owner=session.user.id
  const storage='setup:'+workspace
  const [choices,setChoices]=useState(()=>preference(owner,storage) || {})
  const [failure,setFailure]=useState('')
  const unsaved=React.useRef(false)
  useDraftGuard(()=>unsaved.current)
  const [revision,refresh]=useState(0)
  const {data,error}=useResource('workspaces/'+workspace+'/setup?rev='+revision,onExpired)
  const home=landing(session)
  function save(next) {
    setChoices(next)
    const ok=remember(owner,storage,next)
    unsaved.current=!ok
    setFailure(ok?'':'Save failed. Allow browser storage and try again, or exit without saving guide choices.')
    return ok
  }
  if(!data?.services) return <div className="panel">{(error || data)
    ? <><p role="alert">Could not check setup for {name}. {error || 'Incomplete response.'}</p><Button onClick={()=>refresh(revision+1)}>Retry</Button></>
    : <p role="status">Checking your setup.</p>}</div>
  const options=serviceList(data)
  const key=options.includes(choices.service) ? choices.service :
    options.find(id=>data.services[id].draft || data.services[id].published) ||
    options.find(id=>data.services[id].coverage?.assigned) || options.find(id=>data.services[id].people) || options[0] || ''
  const service=services[key]
  const facts=data.services[key]
  const draft=data.services.pmt?.draft
  const published=options.filter(id=>data.services[id].published)
  const gaps=options.filter(id=>{
    const c=data.services[id].coverage
    return c && (c.review || c.unassigned || c.missing)
  })
  const pendingImports=[['Stores','store'],['Employees','employee']].filter(([id,kind])=>
    enabled(id) && preference(owner,'workspaces/'+workspace+'/'+kind+'-import/pending'))
  const page=service?.page
  const journey=choices[key] || {}
  const suggested=nextStep(data,key)
  const step=Number.isInteger(journey.step) && titles[journey.step] ? journey.step : suggested
  const open=(id,view,run='')=>navigate(id,run,{view,guided:!dashboard && (key || true)})
  const importNotice=pendingImports.length>0 && <div role="status" className="setup-gaps">
    Check the previous import before trying again. Its outcome is unknown.
    {pendingImports.map(([id,kind])=><Button key={id} onClick={()=>open(id,'import')}>Check {kind} import</Button>)}
  </div>
  const openRun=id=>{
    const run=data.services[id].published
    open(id==='pmt'?'Published schedules':services[id].page,'published',run.id)
  }
  const overview=<div className="setup-facts">
    {data.stores && <span>Stores · {data.stores.active} active of {data.stores.total}</span>}
    {data.employees && <span>Employees · {data.employees.active} active of {data.employees.total}</span>}
    {published.map(id=><span key={id}>{services[id].name} · {data.services[id].published.count} published</span>)}
  </div>
  const alert=failure && <p role="alert">{failure}</p>
  const missing=!data.stores || !data.employees || !enabled(maps) || !options.length
  const unavailable=missing && <p role="status">Some setup tools are unavailable. Ask an administrator about access or use the available tasks below.</p>
  const heading=<>{name} · Individual workspace</>
  if(dashboard) {
    const empty=!missing && !pendingImports.length && !data.stores.total && !data.employees.total && !published.length && !draft &&
      !options.some(id=>data.services[id].people) && (!data.services.pmt || enabled('Published schedules'))
    const started=choices.started && !choices.dismissed
    const welcome=!choices.dismissed && !started && !draft && !pendingImports.length
    // A suggested guide service isn't a saved choice for a multi-service area.
    const activeServices=options.filter(id=>{
      const item=data.services[id]
      return item.draft || item.published || item.coverage?.assigned || item.people
    })
    const create=options.includes(choices.service) || activeServices.length<2 ? key : ''
    return <Panel className="setup-home" title={welcome ? empty ? "Let’s set up your area" : "Your workspace" : "Continue your work"} subtitle={heading}>
      {!empty && <details className="workspace-facts"><summary>Workspace details</summary>
        {overview}
        {['Manager','Admin'].includes(session.user.role) && enabled('Manager tools') &&
          <p>Setup and scheduling apply to {name}. Use Manager Tools to compare areas.</p>}
        <p>You can reuse existing stores and employees without importing them again.</p>
      </details>}
      {unavailable}
      {welcome && empty && <p>Add stores and people, assign the work and build your first schedule. You can return to Getting Started at any time.</p>}
      {started && <p>{service?.name} {titles[step]}{suggested!==step && service && ' · Suggested next task — '+titles[suggested]}</p>}
      <div className="help-actions">
        {draft && <Button variant="primary" onClick={()=>open(services.pmt.page,'resume')}>Resume Draft · PMT #{draft.id} · {draft.start} to {draft.end}</Button>}
        {(welcome || started) && <Button variant={draft?'secondary':'primary'} onClick={()=>{
          if(save({...choices,started:true,dismissed:false})) navigate('Getting Started')
        }}>{started?'Resume Setup':empty?'Start Guided Setup':'Explore Getting Started'}</Button>}
        {welcome && <Button onClick={()=>{
          if(save({...choices,dismissed:true})) document.getElementById('daily-overview')?.focus()
        }}>{empty?'Skip for Now':'Continue to Dashboard'}</Button>}
        {create ? <Button onClick={()=>open(services[create].page)}>Create {services[create].name} Schedule</Button> :
          options.length>0 && <Select label="Create Schedule" value="" options={[{label:'Choose service',value:''},...options.map(id=>({label:services[id].name,value:id}))]} onChange={id=>id && open(services[id].page)}/>}
        {published.length===1 ? <Button onClick={()=>openRun(published[0])}>Open Published Schedule · {services[published[0]].name} #{data.services[published[0]].published.id}</Button>
          : published.length>1 && <Select label="Open Published Schedule" value="" options={[{label:'Latest by start date',value:''},...published.map(id=>{
            const run=data.services[id].published
            return {value:id,label:services[id].name+' #'+run.id+' · '+run.start}
          })]} onChange={id=>id && openRun(id)}/>}
        {enabled(maps) && <Button onClick={()=>open(maps,key || 'overview')}>Assign Stores</Button>}
      </div>
      {alert}
      {importNotice}
      {(gaps.length>0 || draft?.unfinished>0) && <details open={!!draft?.unfinished} className="workspace-facts">
        <summary>Assignment checks · {gaps.length} services with gaps</summary><div className="setup-gaps">
        {draft?.unfinished>0 && <p>PMT · {draft.unfinished} unfinished custom routes. Resume the draft before publishing.</p>}
        {gaps.map(id=><div key={id}><Button onClick={()=>navigate(maps,'',{layer:id})}>{services[id].name} coverage</Button> <span>{attention(data.services[id].coverage)}</span></div>)}
      </div></details>}
    </Panel>
  }
  const coverage=facts?.coverage
  const run=facts?.published
  const currentDraft=facts?.draft
  const go=(number,skip=false)=>{
    const skipped={...journey.skipped,[step]:skip}
    save({...choices,started:true,dismissed:false,[key]:{step:number,skipped}})
  }
  function choose(id) {
    save({...choices,service:id,started:true,dismissed:false})
    refresh(value=>value+1)
  }
  const needs='Needs Attention', progress='In Progress', ready='Ready'
  const states=[key?ready:'Not Started',
    !data.stores?needs:data.stores.active?ready:data.stores.total?needs:'Not Started',
    !data.employees?needs:facts?.people?ready:data.employees.total?progress:'Not Started',
    !coverage?needs:coverage.assigned?(coverage.review?needs:ready):'Not Started',
    !coverage?.assigned?needs:progress,
    currentDraft?.unfinished?needs:currentDraft?progress:run?'No current draft':'Not Started',
    currentDraft?progress:run?'No current draft':'Not Started', 'Optional']
  const task=(id,text,view)=>id && enabled(id) && <Button variant="primary" onClick={()=>open(id,view)}>{text}</Button>
  const steps=[
    <><p>Use Workspace above to change area. Choose one service at a time. This only changes your guide.</p>{overview}
      {options.map(id=><p key={id}><strong>{services[id].name}</strong> · {coverageText(data.services[id].coverage)}</p>)}</>,
    <><p>Use existing stores or add the ones you need. Review mappings, duplicates and rejected rows before confirming the import. Choosing a file alone saves nothing.</p>
      {overview}{task('Stores','Open store directory')}{enabled('Stores') && <Button onClick={()=>open('Stores','import')}>Upload Store List</Button>}</>,
    <><p>Employees perform the work. Website accounts control who can sign in. Save active roles and teams before assigning work.</p>
      {facts?.people!=null && <p>{facts.people} eligible {key==='bet'?'teams':'technicians'}</p>}
      {task('Employees','Open Employees & Teams',key==='bet'?'teams':undefined)}</>,
    <><p>Select stores, choose a technician or team and review the changes before saving. You can plan for a subset. Exclusions refer to non-standard stores in the assignment-based workflow.</p>
      <p>{coverageText(coverage)}</p>{task(maps,'Open '+(service?.name || 'store')+' assignments',key || 'overview')}</>,
    <><p>{service?.settings || 'Select a service to check the relevant planning rules.'}</p>
      <p>Settings are checked in the scheduler for your exact selection. Generating a valid draft confirms setup for that selection. Publication is separate.</p>
      {task(page,'Check scheduling settings')}</>,
    <><p>Check dates, stop order, missing locations and work that did not fit. Generation does not mean anyone has reviewed the draft.</p>
      {currentDraft ? <p>Saved PMT draft #{currentDraft.id} · {currentDraft.start} to {currentDraft.end} · {currentDraft.unfinished} unfinished custom routes. Resume to recheck saved inputs.</p>
        : <p>{key==='pmt' && enabled('PMT draft route editing')?'Save the draft in the scheduler to resume later.':'Working drafts stay on the scheduler page. Leaving clears unsaved work.'}</p>}
      {task(page,currentDraft?'Resume Draft':'Open scheduler',currentDraft?'resume':undefined)}</>,
    <><p>Review scope and conflicts in the scheduler. Publishing changes operational schedules. Moving through this guide never publishes work.</p>
      {run && <p>Published #{run.id} · {run.start} to {run.end}. {currentDraft && 'The saved draft still awaits review.'}</p>}
      {task(page,currentDraft?'Resume Draft':'Open scheduler',currentDraft?'resume':undefined)}</>,
    <div className="help-actions">
      {currentDraft && <Button variant="primary" onClick={()=>open(page,'resume')}>Resume Draft</Button>}
      {run && <Button onClick={()=>openRun(key)}>View Published Schedule #{run.id}</Button>}
      {run && <Button onClick={()=>open(page,'download',run.id)}>Download Schedule</Button>}
      {enabled('View Schedule') && <Button onClick={()=>open('View Schedule')}>Browse All Schedules</Button>}
      {enabled('Call-Off & PTO') && <Button onClick={()=>open('Call-Off & PTO')}>Record Availability</Button>}
      {key==='bet' && enabled('Brand Enhancement') && <Button onClick={()=>open('Brand Enhancement')}>Record BET completion</Button>}
      {enabled('Report generation') && <Button onClick={()=>open('Report generation')}>Generate Reports</Button>}
    </div>,
  ]
  return <>
    <div className="page-title"><div><h1>Getting Started</h1><p>{heading} · {service?.name || 'No service selected'}</p></div>
      {!!options.length && <Select label="Guide service" value={key} options={options.map(id=>({value:id,label:services[id].name}))} onChange={choose}/>}</div>
    {unavailable}
    {importNotice}
    <QuickStart {...{data,service,facts,coverage,run,currentDraft,open,openRun,enabled}} layer={key}
      collapsed={choices.collapsed ?? Boolean(run && !currentDraft)}
      toggle={()=>save({...choices,collapsed:!(choices.collapsed ?? Boolean(run && !currentDraft))})}/>
    {alert}
    <details className="extra-tools" open={!!choices.detailed} onToggle={event=>{
      if(event.currentTarget.open!==!!choices.detailed) save({...choices,detailed:event.currentTarget.open})
    }}>
      <summary>Detailed setup guide and saved progress</summary>
    <div className="setup-grid">
      <nav className="setup-list" aria-label="Setup steps">{titles.map((title,i)=>
        <button key={title} aria-current={step===i?'step':undefined} onClick={()=>go(i)}>
          <span>{i+1}. {title}</span><small>{states[i]}{journey.skipped?.[i] && ' · Skipped'}</small></button>)}</nav>
      <Panel title={titles[step]} subtitle={'Step '+(step+1)+' of 8 · '+states[step]}>
        {step>=2 && step<=6 && !key && <p>Choose a service above to see its requirements.</p>}
        {step>=3 && step<=6 && service && !coverage?.assigned && <p role="status">Check eligible {service.name} assignments before planning from your area.</p>}
        {steps[step]}
        <div className="setup-controls">
          {step>0 && <Button onClick={()=>go(step-1)}>Back</Button>}
          {step<7 && <Button onClick={()=>go(step+1)}>Continue to {titles[step+1]}</Button>}
          {step<7 && <Button onClick={()=>go(step+1,true)}>Skip This Step</Button>}
        </div>
        {journey.skipped?.[step-1] && <p role="status">Skipped for now. You can keep exploring. {service
          ? service.name+' planning from your area needs eligible assignments. The scheduler checks your selection.'
          : 'Choose a service to check assignment and scheduling requirements.'}</p>}
        <p>Only guide choices are saved here, for this account and area in this browser. Save records in their own workflow.</p>
        {failure && <p>Exiting without a successful save loses the latest guide choices.</p>}
        <div className="help-actions"><Button onClick={()=>{
          if(save({...choices,started:true,dismissed:step===7,[key]:{...journey,step}})) navigate(home)
        }}>Save &amp; Exit</Button>
        <Button onClick={()=>navigate(home)}>Exit Guide</Button>
        <Button onClick={()=>refresh(revision+1)}>Recheck setup</Button></div>
      </Panel>
    </div>
  </details>
  </>
}

function QuickStart({data,service,facts,coverage,run,currentDraft,open,openRun,enabled,layer,collapsed,toggle}) {
  const steps=[
    ['Add your stores',data.stores && data.stores.active+' active of '+data.stores.total,
      data.stores?.active,'Stores','Import stores','import'],
    [layer==='bet'?'Add people and form a team':'Add your employees',facts?.people!=null && facts.people+(layer==='bet'?' eligible teams':' eligible technicians'),
      facts?.people,'Employees','Open employees'],
    ['Assign your stores',coverage && coverage.assigned+' assigned · '+coverage.unassigned+' eligible unassigned',
      coverage?.assigned,maps,'Open assignments',layer],
    ['Create your first schedule',currentDraft?'Saved draft #'+currentDraft.id:run?'Published #'+run.id:'Generate, review and publish',
      run,service?.page,currentDraft?'Resume draft':run?'New schedule':'Create schedule',currentDraft?'resume':undefined]
  ]
  const next=steps.findIndex(([, ,done])=>!done)
  return <section className="panel quick-start">
    <div className="quick-heading">
      <h2>{next<0?'First schedule published':currentDraft && next===3?'Review your saved draft':'Next · '+steps[next][0]}</h2>
      {run && (layer!=='pmt'||enabled('Published schedules')) &&
        <Button onClick={()=>openRun(layer)}>View published schedule</Button>}
      <Button aria-expanded={!collapsed} onClick={toggle}>{collapsed?'Show setup':'Hide setup'}</Button>
    </div>
    {!collapsed && <>
      <p>Save each step, then choose Next. Return here anytime to check your progress.</p>
      {layer==='bet' && <p>Open Teams to pair at least two active employees for BET assignments.</p>}
      <div className="setup-shortcuts">{steps.map(([title,count,done,id,action,view],i)=>
        <div key={title} aria-current={i===next?'step':undefined}>
          <strong><b className="step-number">{done?'✓':i+1}</b>{title}</strong>
          <span>{count || 'Check access'}</span>
          {id && enabled(id) && <Button variant={i===next?'primary':'secondary'} onClick={()=>open(id,view)}>{action}</Button>}
        </div>)}</div>
      {coverage && !!(coverage.review || coverage.missing) && <p role="status">{attention(coverage)}</p>}
    </>}
  </section>
}
