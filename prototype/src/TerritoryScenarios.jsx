import {SectionHint} from './ContextHelp'
import React, {lazy, Suspense, useEffect, useState} from 'react'
import SectionActions from './SectionActions'
import ScenarioStaffing from './ScenarioStaffing'
import {useDraftGuard} from './draftGuard'
import {useEnabled} from './availability'
import {Pending, post} from './live'
import {Button, Select, Panel, SearchBox} from './ui'
import {Grid, MapDownload, Pager} from './workflows'
import {assignmentLayer} from './assignmentLayer'

const GeographicMap = lazy(()=>import('./GeographicMap'))
const layers = {pmt:'PMT', bet:'Brand Enhancement', calibration:'Calibration'}
const layerOptions = Object.entries(layers).map(([value,label])=>({value,label}))
const recipient = key=>!key ? null : /^\d+$/.test(key) ? Number(key) : key
const located = item=>Number.isFinite(item.latitude) && Number.isFinite(item.longitude) &&
  Math.abs(item.latitude)<=90 && Math.abs(item.longitude)<=180
const changeColumns = {store:'Store', before:'Previous assignment', after:'Proposed assignment'}
const name = row=>row.display_name || row.name+(typeof row.id==='string'?' (planning)':' · #'+row.id)
const input = event=>Object.fromEntries(new FormData(event.currentTarget))

function Metadata({data, create, busy, submit, cancel}) {
  return <form data-draft="details" className="inline-edit" onSubmit={event=>{
    event.preventDefault()
    submit({...input(event), action:create?'create':event.nativeEvent.submitter.value})
  }}>
    <label>Scenario name<input name="name" required maxLength={120} defaultValue={data?.name}/></label>
    <label>Description<input name="description" maxLength={1200} defaultValue={data?.description}/></label>
    <label>Implementation date (optional)<input name="date" type="date" defaultValue={data?.date}/></label>
    {create && <label>Start from<select name="initial"><option value="live">Live assignments</option>
      <option value="empty">Empty assignments with current stores</option></select></label>}
    {!data?.archived && <Button type="submit" variant="primary" disabled={busy} value="rename">{create?'Create scenario':'Save details'}</Button>}
    {!create && <Button type="submit" value="duplicate" disabled={busy}>Duplicate scenario</Button>}
    <Button type="button" disabled={busy} onClick={cancel}>Cancel</Button>
  </form>
}

function Profile({person, layer, recipients, run}) {
  const choices = recipients.filter(item=>typeof item.id==='number')
  return <details><summary>{person ? name(person) : '+ Add planning '+(layer==='bet'?'team':'technician')}</summary>
    <form data-draft={person?.id||'new'} className="inline-edit" onSubmit={e=>{
      e.preventDefault()
      const values=input(e)
      for (const key of ['target','latitude','longitude']) values[key]=values[key]?Number(values[key]):null
      run({action:'placeholder',person:person?.id,...values})
    }}>
      <label>Planning name<input name="name" required maxLength={220} defaultValue={person?.name}/></label>
      <label>Home or base<input name="home" defaultValue={person?.home}/></label>
      <label>Latitude<input name="latitude" type="number" step="any" min="-90" max="90" defaultValue={person?.latitude}/></label>
      <label>Longitude<input name="longitude" type="number" step="any" min="-180" max="180" defaultValue={person?.longitude}/></label>
      <label>Proposed team<input name="team" defaultValue={person?.team}/></label>
      {layer==='pmt' && <label>Proposed monthly target<input name="target" type="number" min="1" max="60" defaultValue={person?.target}/></label>}
      <label>Anticipated start<input name="date" type="date" defaultValue={person?.date}/></label>
      <Button type="submit">Save planning profile</Button>
    </form>
    {person && <form className="inline-edit" onSubmit={e=>{
      e.preventDefault()
      if(window.confirm('Move this profile’s stores to the selected recipient? Their own availability and team will apply. The planning profile and its limits will be removed.')) run({action:'resolve',person:person.id,target:Number(input(e).target)})
    }}>
      <label>Operational recipient<select name="target" required><option value="">Select an existing recipient</option>
        {choices.map(row=><option key={row.id} value={row.id}>{name(row)}</option>)}</select></label>
      <Button type="submit">Resolve placeholder</Button>
    </form>}
  </details>
}

function saveCsv(rows, filename) {
  const cell=value=>'"'+String(value??'').replace(/^([\s]*[=+@-])/,"'$1").replaceAll('"','""')+'"'
  const url=URL.createObjectURL(new Blob([rows.map(row=>row.map(cell).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}))
  const link=document.createElement('a')
  link.href=url
  link.download=filename
  link.click()
  window.setTimeout(()=>URL.revokeObjectURL(url),1000)
}

function download(data,layer) {
  saveCsv([['Scenario','Service','Store','Address','City','State','Previous assignment','Proposed assignment'],
    ...data.stores.map(r=>[data.name,layers[layer],r.store,r.address,r.city,r.state,r.before,r.after])],layer+'-scenario.csv')
}

function PlanningMap({data, live, layer, run, comparing}) {
  const [query, search]=useState('')
  const [selected, choose]=useState([])
  const [filter, narrow]=useState('*')
  const [target, assign]=useState('*')
  const [page, go]=useState(1)
  const [homes, show]=useState(false)
  const bet=layer==='bet'
  const key=bet?'bet_team':layer
  const stores=data.stores.map(row=>({...row,store_number:row.store,eligible:true,[key]:row.after,[key+'_id']:row.target}))
  const {technicians,areas,owner,color}=assignmentLayer({stores,areas:[]},layer,layers[layer],live)
  const visible=stores.filter(row=>(filter==='*'||(filter==='changed'?row.target!==row.source:String(row.target??'')===filter)) &&
    [row.store,row.city,row.address,row.state].some(value=>String(value??'').toLowerCase().includes(query.trim().toLowerCase())))
  const mapped=visible.filter(located)
  const visibleIds=new Set(visible.map(row=>row.id))
  const owners=new Set([...visible.map(owner), ...areas.map(area=>area.owner)])
  const chosen=selected.filter(id=>visibleIds.has(id))
  const toggle=id=>choose(chosen.includes(id)?chosen.filter(key=>key!==id):[...chosen,id])
  const choices=data.recipients.map(row=>({value:String(row.id),label:name(row)}))
  const bases=homes?data.recipients.filter(located):[]
  const details=row=>[row.address,row.city,row.state,'Previous · '+row.before,'Proposed · '+row.after]
  return <>
    <p>{stores.length} eligible stores · {visible.length} visible · {mapped.length} mapped · {visible.length-mapped.length} missing coordinates.
      Orange outlines mark selections. Black targets are unassigned. Boundaries show the current live territories.</p>
    <div className="filterbar">
      <SearchBox placeholder="Find scenario store" value={query} onChange={value=>{search(value);go(1);choose([])}}/>
      <Select label="Show assignments" value={filter} options={[{value:'*',label:'All eligible stores'},{value:'changed',label:'Changed stores'},
        {value:'',label:'Unassigned stores'},...choices]} onChange={value=>{narrow(value);go(1);choose([])}}/>
      <label className="checkbox-row"><input type="checkbox" checked={homes} onChange={e=>show(e.target.checked)}/>Show bases and include in map download</label>
      <MapDownload title={data.name+' · '+layers[layer]} filename={layer+'-scenario.html'} stores={mapped} areas={areas} bases={bases}
        color={color} selected={chosen} details={details} targetFor={row=>!owner(row)} label={row=>row.after}>Download planning map</MapDownload>
      <Button onClick={async()=>{const fresh=await run({action:'export',compare:comparing,compare_version:data.compare_version});if(fresh)download(fresh,layer)}}>Download all proposed assignments</Button>
    </div>
    <Suspense fallback={<Pending/>}><GeographicMap warehouses title="Scenario assignment map" areas={areas} stores={mapped} bases={bases}
      selected={chosen} onSelection={choose} onStore={toggle} colorFor={color} targetFor={row=>!owner(row)} describe={details}
      fitKey={JSON.stringify([layer,query,filter])} focusStores={!!query}/></Suspense>
    <div className="map-legend" aria-label="Planning map legend">
      {technicians.filter(t=>owners.has(t.value)).map(t=><span key={t.value}><i style={{background:t.color}}/>{t.label}</span>)}
      {areas.filter(area=>!area.owner).map(area=><span key={'area-'+area.id}>
        <i style={{background:area.color}}/>{area.area_name} · Boundary only</span>)}
    </div>
    {!data.archived && !comparing && <div className="filterbar">
      <Button onClick={()=>choose([...visibleIds])}>Select visible stores</Button>
      <Button onClick={()=>choose([])}>Clear selection</Button>
      <Select label="Proposed recipient" value={target} onChange={assign}
        options={[{value:'*',label:'Choose recipient'},{value:'',label:'Unassign'},...choices]}/>
      <Button variant="primary" disabled={!chosen.length || target==='*'} onClick={async()=>{
        if(await run({action:'assign',stores:chosen,target:recipient(target)})) {choose([]);assign('*');go(1)}
      }}>Save {chosen.length} proposed assignments</Button>
    </div>}
    <details><summary>Store list including unmapped locations</summary>
      <Grid id="id" rows={visible.slice((page-1)*25,page*25).map(row=>({...row,location:located(row)?'Mapped':'Missing coordinates'}))}
        columns={{...changeColumns,city:'City',location:'Location'}} action={row=>
          <Button aria-pressed={chosen.includes(row.id)} onClick={()=>toggle(row.id)}>{chosen.includes(row.id)?'Deselect':'Select'} store {row.store}</Button>}/>
      <Pager page={page} total={visible.length} setPage={go}/>
    </details>
  </>
}

function formatDistance(miles,measured,total) {
  if (!total) return 'No assignments'
  return (miles==null ? 'Unavailable' : miles.toFixed(1))+' · '+measured+' of '+total+' stores'
}

function WorkloadComparison({data,run,compare,openPage}) {
  const enabled=useEnabled()
  const [start,change]=useState(data.staffing.date||data.date||new Date().toISOString().slice(0,10))
  const [result,show]=useState(null)
  const [kind,group]=useState('Technician')
  const [page,turn]=useState(1)
  const rows=result?.rows.filter(r=>r.kind===kind)||[]
  const columns = {name:kind,scope:'Assignments',stores:'Stores',lost:'Lost',gained:'Gained',
    located:'Stores with distance',miles:'Straight-line miles',
    ...(kind==='Technician' && {workdays:'Available workdays',period_days:'Period workdays'}),
    capacity:'Available stores',shortfall:'Shortfall',
    ...(enabled('equipment') && result?.source && {known:'Stores with evidence',orders:'Known open orders'}),
    ...(enabled('Published schedules') && {affected:'Affected visits'})}
  async function exportWorkload() {
    const fresh=await run({action:'workload',date:result.start,compare,compare_version:data.compare_version,signature:result.signature})
    if (!fresh) return
    const reports=enabled('equipment') && fresh.source
    const source=reports?['Report','As of']:[]
    const records=fresh.rows.filter(r=>r.kind===kind).map(r=>[
      fresh.scenario,fresh.baseline,fresh.start,fresh.end,...(reports?[fresh.source.file,fresh.source.date]:[]),
      ...Object.keys(columns).map(k=>r[k])])
    saveCsv([['PMT scenario','Compared with','Start','End',...source,...Object.values(columns)],...records],
      'pmt-workload-'+kind.toLowerCase()+'.csv')
  }
  return <details><summary>Compare PMT workload and capacity<SectionHint title="Compare PMT workload and capacity"/></summary>
    <SectionActions title="Workload comparison" help="Compare both assignments over the same period. For example, check what a territory transfer would add to each team. Employees use current roster teams. Planning hires are grouped separately by proposed team. Monthly targets are prorated by available workdays. Saved period limits scale with availability after hire dates, approved leave and other service bookings. This comparison does not publish changes.">
      <div className="filterbar">
        <label>Workload start <input type="date" value={start} onChange={e=>{change(e.target.value);show(null)}}/></label>
        <Select label="Group workload by" options={['Technician','Team']} value={kind} onChange={v=>{group(v);turn(1)}}/>
        <Button variant="primary" disabled={!start} onClick={async()=>{
          turn(1);show(null)
          show(await run({action:'workload',date:start,compare,compare_version:data.compare_version}))
        }}>Compare workload</Button>
      </div>
      {result && <>
        <p>{result.start} through {result.end} · Comparing {result.scenario} with {result.baseline}. Estimated capacity starts on the selected day and excludes weekends, company holidays, approved leave, pre-hire dates and dates booked for another service. Shortfall sums individual overloads.</p>
        {enabled('equipment') && <p>{result.source?result.source.file+' · '+result.source.label+' · '+result.source.date+
          '. Open counts include only stores with reliable evidence.':'Open orders unavailable. Choose a period with one reliable reporting scope.'}</p>}
        {enabled('Published schedules') && <p>Affected visits count published PMT stops at stores that change owners. Month-only visits count whenever their month overlaps the period. Visits remain on the original schedule.</p>}
        <p>Before shows stores lost. Proposed shows stores gained. Team totals exclude internal transfers from gains and losses. Mileage sums one-way straight-line distances from each base to stores with coordinates. Road travel and return trips are excluded.</p>
        {!!result.repair_options?.length && enabled('Schedule reconciliation') && <>
          <p>Review visits still scheduled to someone other than the proposed owner. The review uses live assignments.
            Opening it leaves the scenario unpublished and the schedule unchanged.</p>
          <ScheduleHandoff key={result.signature} options={result.repair_options} effective={result.start}
            through={result.end} scenario={result.scenario} recipients={data.recipients} openPage={openPage}/>
        </>}
        <Button onClick={exportWorkload}>Download {kind.toLowerCase()} workload CSV</Button>
        <Grid rows={rows.slice((page-1)*24,page*24)} columns={columns}/>
        {rows.length>24 && <Pager page={page} setPage={turn} total={rows.length} size={24}/>}
      </>}
    </SectionActions>
  </details>
}

function Comparison({data}) {
  const count=data.stores.length
  const empty=data.distribution.find(row=>row.id==null)
  const unassigned=empty?.after || 0
  const previous=empty?.before || 0
  return <>
    <h3>{data.changes.length} proposed assignment changes</h3>
    <p>Before · {count-previous} assigned · {previous} unassigned. Proposed · {count-unassigned} assigned · {unassigned} unassigned.</p>
    <Grid rows={data.distribution.map(row=>({...row,
      prior_miles:formatDistance(row.prior_miles,row.prior_located,row.before),
      miles:formatDistance(row.miles,row.located,row.after),
      targets:row.prior_target || row.target ? (row.prior_target ?? '—')+' → '+(row.target ?? '—') : 'Unavailable'
    }))} columns={{name:'Recipient',before:'Before',after:'Proposed',gained:'Gained',lost:'Lost',
      ...(data.distribution.some(row=>row.target || row.prior_target) && {targets:'Monthly target · before → proposed'}),
      ...(data.distribution.some(r=>r.workdays!=null) && {workdays:'Available workdays',period_days:'Period workdays'}),
      ...(data.distribution.some(r=>r.period_capacity!=null) && {period_capacity:'Available stores through cycle end'}),
      prior_miles:'Before · miles',miles:'Proposed · miles'}}/>
    <p>Distance sums straight-line trips from each available base to assigned stores with coordinates. The count shows coverage. Returns and road routes are excluded.</p>
    {!!data.teams?.length && <details><summary>Compare by team</summary>
      <p>Employees use current roster teams. Planning hires use the proposed team in each scenario. Matching a roster name does not join that team.</p>
      <Grid rows={data.teams} columns={{name:'Team',before:'Before',after:'Proposed',gained:'Gained',lost:'Lost'}}/>
    </details>}
    <details><summary>Changed stores and recipients</summary>
      <Grid rows={data.changes} columns={data.event ? {...changeColumns,
        restore_link:data.layer==='bet'?'Employee to restore':'Team to restore'} : changeColumns} id="id"/>
    </details>
  </>
}

function Review({review, submit, close}) {
  const [confirmed, confirm]=useState(false)
  const rollback=Boolean(review.event)
  return <section className="scenario-review" aria-label="Assignment review">
    <h3>{rollback?'Rollback':'Publication'} review · {review.name} · {layers[review.layer]}</h3>
    {review.effective && <p>Planning effective date · {review.effective}. Publishing updates live assignments immediately.</p>}
    <Comparison data={review}/>
    <p>{review.schedules.length} visible schedule records reference these stores. All saved schedules will be preserved.</p>
    {!!review.schedules.length && <details><summary>Related schedule records</summary>
      <Grid id="id" rows={review.schedules} columns={{id:'Item',store_id:'Store ID',work_type:'Service',schedule_date:'Date or month',status:'Status'}}/>
    </details>}
    {review.blocked.map(issue=><p key={issue} role="alert">{issue}</p>)}
    {!review.blocked.length && <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={e=>confirm(e.target.checked)}/>
      I reviewed these {layers[review.layer]} changes and authorize updating live assignments now.</label>}
    <div className="filterbar">
      <Button disabled={!confirmed || !!review.blocked.length} variant="primary" onClick={()=>submit({
        action:rollback?'rollback':'publish',signature:review.signature,confirm:true,event:review.event
      })}>{rollback?'Confirm rollback':'Publish reviewed layer'}</Button>
      <Button onClick={close}>Close review</Button>
    </div>
  </section>
}

export default function TerritoryScenarios({path, live, onExpired, refresh, initialLayer, locked, openPage, children}) {
  const enabled = useEnabled()
  if (!enabled('Territory scenarios')) return children
  return <ScenarioWorkspace {...{path, live, onExpired, refresh, initialLayer, locked, openPage}}>{children}</ScenarioWorkspace>
}

function ScheduleHandoff({options, effective, through, scenario, recipients, openPage}) {
  const technicians = new Map(recipients?.map(person=>[person.id,person.name]))
  const [selected, choose] = useState(options.length===1?'0':'')
  const match=options[selected]
  return <div className="filterbar">
    {options.length>0 && <Select label={through?'Scheduled technician and run':'Affected PMT schedule'} value={selected} onChange={choose}
      options={[{value:'',label:through?'Choose an affected schedule':'All saved schedules'},...options.map((row,i)=>({value:String(i),
        label:'#'+row.run+' · '+row.name+(row.employee?' · '+(technicians.get(row.employee)||'Technician')+' #'+row.employee:'')+' · '+row.visits+' affected'}))]}/>}
    <Button disabled={!!through && !match} onClick={()=>openPage('Schedule reconciliation',match?String(match.run):'',
      {departing:match?.employee?String(match.employee):'',effective,
        scenario,reviewRange:through?{start:effective,end:through}:undefined})}>
      {through?'Reassign remaining work':'Review Schedule Changes'}
    </Button>
  </div>
}

function ScenarioWorkspace({path, live, onExpired, refresh, initialLayer, locked, openPage, children}) {
  const enabled = useEnabled()
  const [catalog, list]=useState({scenarios:[],history:[]})
  const [id, select]=useState('')
  const [layer, change]=useState(initialLayer)
  const [compare, contrast]=useState('')
  const [data, display]=useState(null)
  const [busy, wait]=useState(false)
  const [error, fail]=useState('')
  const [message, notify]=useState('')
  const [review, inspect]=useState(null)
  const [event, history]=useState(null)
  const [editing, edit]=useState(false)
  const drafts=React.useRef(new Set())
  useDraftGuard(()=>drafts.current.size>0)
  function mayDiscard(saving) {
    return ![...drafts.current].some(key=>key!==saving) || window.confirm('Discard unsaved scenario form changes?')
  }
  function toggleDetails() {
    if(editing && drafts.current.has('details')) {
      if(!window.confirm('Discard the unsaved scenario details?')) return
      drafts.current.delete('details')
    }
    edit(!editing)
  }
  const endpoint=path+'/scenarios'
  const call=values=>post(endpoint,values)
  async function request(callback) {
    if(busy) return
    wait(true); fail(''); notify('')
    try {return await callback()}
    catch(e) {
      if(e.status===401) onExpired()
      else fail(e.message)
    } finally {wait(false)}
  }
  useEffect(()=>{request(async()=>list(await call({action:'list'})))},[path])
  async function load(next,service=layer,other='') {
    const value = !next || next==='new' ? null : await call({action:'view',id:next,layer:service,compare:other})
    drafts.current.clear()
    select(next); change(service); contrast(other); display(value); inspect(null); edit(false); history(null)
  }
  async function run(values) {
    const saving=values.action==='placeholder' ? values.person||'new' :
      ['create','duplicate','rename'].includes(values.action) ? 'details' : null
    if(!['export','history','workload'].includes(values.action) && !mayDiscard(saving)) return
    return request(async()=>{
      const result=await call({id,layer,version:data?.version,...values})
      if(values.action==='history') return history(result)
      if(values.action==='review'||values.action==='rollback-review') {
        drafts.current.clear()
        edit(false)
        inspect({...result,event:values.event})
        return
      }
      if(['export','balance','workload'].includes(values.action)) return result
      if(result.event) refresh()
      const next=result.deleted?'':result.id||id
      const items=await call({action:'list'})
      list(items)
      await load(next)
      notify(result.event?<>Live assignments updated. Existing schedules were preserved.
        {result.event.layer==='pmt' && enabled('Schedule reconciliation') &&
          <ScheduleHandoff options={result.repair_options} effective={result.event.effective} openPage={openPage}/>}
      </>:
        result.deleted?'Archived scenario deleted. Publication records retained.':'Scenario saved. Live assignments are unchanged.')
      return result
    })
  }
  function navigate(next,service,other) {
    if(!mayDiscard()) return
    request(()=>load(next,service,other))
  }
  const options=catalog.scenarios.map(row=>({value:row.id,label:row.name+(row.archived?' (archived)':'')}))
  const unresolved=data?.recipients.filter(person=>typeof person.id==='string') || []
  return <>
    <Panel help="Start a scenario before testing staffing or territory changes. For example, remove one technician in the scenario and review uncovered stores. Compare the proposed owners with live assignments before publishing. Publication changes approved assignments. Review the schedule separately." title={review?'Review live changes':id?'Territory planning':'Live Assignment Map'}>
      <fieldset disabled={busy} className="scenario-controls" onChangeCapture={e=>{
        const key=e.target.form?.dataset.draft
        if(key) drafts.current.add(key)
      }}>
        <p><strong>Planning Scenario</strong> · Try a future assignment layout without changing current assignments. Select Live Assignment Map to edit current work.</p>
        <div className="filterbar">
          <Select label="Assignment map" value={id} disabled={locked||!!review}
            options={[{value:'',label:'Live Assignment Map'},...options,{value:'new',label:'Create New Scenario'}]}
            onChange={value=>navigate(value,id?layer:initialLayer)}/>
          <strong className={'scenario-status '+(review?'review':id?'planning':'live')}>{review?'Review':id?'Planning only':'Live'}</strong>
          {data && !review && <>
            <Select label="Planning service" value={layer} onChange={value=>navigate(id,value,compare)} options={layerOptions}/>
            <Select label="Compare with" value={compare} onChange={value=>navigate(id,layer,value)}
              options={[{value:'',label:'Live assignments'},...options.filter(item=>item.value!==id)]}/>
            <Button onClick={toggleDetails}>{editing?'Close details':'Edit or duplicate scenario'}</Button>
            <Button onClick={()=>run({action:data.archived?'restore':'archive'})}>{data.archived?'Restore scenario':'Archive scenario'}</Button>
            {data.archived && <Button onClick={()=>{
              const entered=window.prompt('Delete this archived scenario? Enter its exact name to confirm.')
              if(entered) run({action:'delete',confirm:true,name:entered})
            }}>Delete archived scenario</Button>}
          </>}
        </div>
        {error && <p role="alert">{error} <Button onClick={()=>mayDiscard() && request(async()=>{
          list(await call({action:'list'}));await load('')
        })}>Reload live assignments</Button></p>}
        {message && <div role="status">{message}</div>}
        {busy && <p role="status">Checking workspace assignments…</p>}
        {review ? <Review review={review} submit={run} close={()=>inspect(null)}/> : <>
          {(id==='new'||editing) && <Metadata data={data} create={id==='new'} busy={busy} submit={run} cancel={()=>data?toggleDetails():navigate('')}/>}
          {data && <>
            <p>{data.description} {data.date && ' · Implementation planned for '+data.date} · {data.archived?'Archived':'Last saved by '+data.actor}
              {' · '}{new Date(data.time).toLocaleString()}</p>
            {compare && <p>Comparing saved proposals. Select Live assignments to edit or publish.</p>}
            <Comparison data={data}/>
            {layer==='pmt' && <WorkloadComparison key={data.version+compare+data.compare_version} data={data} run={run} compare={compare} openPage={openPage}/>}
            {!compare && !data.archived && <>
              <ScenarioStaffing key={layer+data.version} data={data} layer={layer} run={run}/>
              <h3>Planning profiles · {unresolved.length} unresolved</h3>
              <p>These people and teams exist only here. Resolve each to an active recipient before publication.</p>
              {[...unresolved,null].map(row=><Profile key={(row?.id||'new')+layer+data.version} person={row} layer={layer}
                recipients={data.recipients} run={run}/>)}
              {data.conflicts.map(row=><div key={row.id} className="scenario-review">
                <p role="alert">Store {row.store} changed from {row.original} to {row.live}. Proposed · {row.proposed}</p>
                {data.staffing.removed.includes(row.current?.[0]) &&
                  <p>Restore capacity for {row.live} before keeping the live assignment, or keep the proposal.</p>}
                {['live','proposed'].map(decision=><Button key={decision} disabled={decision==='live'
                  ? data.staffing.removed.includes(row.current?.[0]) : !row.current}
                  onClick={()=>{if(window.confirm('Use this '+decision+' assignment for the next review?')) run({
                    action:'resolve-conflict',decision,store:row.id,current:row.current,confirm:true})}}>Keep {decision} assignment</Button>)}
              </div>)}
              <Button variant="primary" onClick={()=>run({action:'review'})}>Review {layers[layer]} publication</Button>
            </>}
            <PlanningMap key={id+layer+compare} data={data} live={live} layer={layer} run={run} comparing={compare}/>
          </>}
          {catalog.history.length>0 && <details><summary>Assignment publications and rollback history<SectionHint title="Assignment publications and rollback history"/></summary>
            <Grid rows={catalog.history.map(row=>({...row,kind:row.rollback_of?'Rollback':'Publication'}))}
              columns={{name:'Scenario',layer:'Layer',kind:'Action',actor:'By',time:'Time'}} id="id"
              action={row=><><Button onClick={()=>run({action:'history',event:row.id,include_handoff:enabled('Schedule reconciliation')})}>View changes</Button>
                {!row.rollback_of && !catalog.history.some(h=>h.rollback_of===row.id) &&
                <Button onClick={()=>run({action:'rollback-review',event:row.id})}>Preview rollback</Button>}</>}/>
            {event && <section aria-label="Recorded assignment changes">
              <h3>{event.name} · {event.time}</h3>
              {event.effective && <p>Planning effective date · {event.effective}</p>}
              <Grid rows={event.changes} id="id" columns={changeColumns}/>
              {event.current_review && enabled('Schedule reconciliation') && <>
                <p>Current published PMT visits are checked against assignments that still match this record.
                  {event.current_review.skipped>0 && ' Stores skipped because ownership or eligibility changed · '+event.current_review.skipped}</p>
                {event.current_review.options.length
                  ? <ScheduleHandoff key={event.id+JSON.stringify(event.current_review.options)} options={event.current_review.options} effective={event.effective||''} openPage={openPage}/>
                  : <p>No outstanding PMT assignment conflicts found for the checked stores.</p>}
              </>}
            </section>}
          </details>}
        </>}
      </fieldset>
    </Panel>
    {!id && !review && children}
  </>
}
