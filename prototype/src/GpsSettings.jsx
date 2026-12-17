import {SectionHint} from './ContextHelp'
import React,{useRef,useState} from 'react'
import StoreAddresses from './StoreAddresses'
import {useEnabled} from './availability'
import {Button,Panel,Select} from './ui'
import {api,post,useResource} from './live'

export const label=k=>k.replaceAll('_',' ').replace(/^./,c=>c.toUpperCase())
export const choices=(obj,empty)=>[{value:'',label:empty},...Object.entries(obj).map(([value,label])=>({value,label}))]
const fields={
  mode:{events:'Separate activity rows',trip_arrival_stop:'Trip and stop at arrival',trip_departure_stop:'Trip and departure-side stop'},
  dates:{MDY:'Month / day / year',DMY:'Day / month / year',ISO:'Year-month-day'},
  duration:{minutes:'Minutes',seconds:'Seconds','hh:mm:ss':'Hours, minutes and seconds'},
  distance:{mi:'Miles',km:'Kilometers',unknown:'Unit unknown'},
  coverage:{unknown:'Unknown',partial:'Partial',complete:'Complete for declared vehicles and dates'},
}
const names={mode:'Row meaning',dates:'Date order',duration:'Duration format',distance:'Distance units',from:'Declared start',to:'Declared end',
  vehicles:'Declared vehicles, comma separated',drivers:'Selected drivers',hours:'Reporting hours',weekdays:'Reporting weekdays',
  geofences:'Geofence settings',suppression:'Short stops included in travel',stationary:'Stationary vehicles included',
  hidden_stops:'Hidden stop threshold',proximity_meters:'Proximity in meters (0–200)'}
const categories=['Company store','Technician home','Warehouse','Parts supplier','Fuel stop','Vehicle maintenance','Approved company facility','Other known commercial location','Unclassified location','Unresolved store match']

export function Facts({values}){
  return <dl className="gps-facts">{Object.entries(values).map(([key,value])=><div key={key}><dt>{label(key)}</dt>
    <dd>{Array.isArray(value)?value.join(', ')||'None':String(value??'Unavailable')}</dd></div>)}</dl>
}

function Intake({base,config,run,busy,onSaved,open,resolve}){
  const [file,setFile]=useState(null)
  const [preview,setPreview]=useState(null)
  const [matches,showMatches]=useState(10)
  const [settings,setSettings]=useState({})
  const [valid,setValid]=useState(false)
  const [units,setUnits]=useState('mi')
  function change(patch){setSettings(old=>({...old,...patch}));setValid(false)}
  function submit(confirm){
    const options={...settings,profile:{...settings.profile,distance:units},confirm:confirm?preview.token:undefined}
    run(async()=>{
      const result=await api(base+'upload?name='+encodeURIComponent(file.name),{method:'POST',headers:{
        'Content-Type':'application/octet-stream','X-GPS-Profile':encodeURIComponent(JSON.stringify(options))},body:file})
      setPreview(result)
      setSettings({mapping:result.mapping,header:result.header,profile:result.profile,replace:options.replace,confirm_empty:options.confirm_empty})
      setValid(!!result.token)
      if(result.id) onSaved()
    })
  }
  return <Panel title="Upload GPS Report" subtitle="Verizon Daily Report · CSV, XLS or XLSX · Up to 25 MB. A file may span any number of months.">
    <div className="gps-form">
      <label>Original file<input type="file" accept=".csv,.xls,.xlsx" onChange={e=>{
        setFile(e.target.files[0]);setPreview(null);setSettings({});setValid(false)
      }}/></label>
      <Select label="Distance units" options={choices(fields.distance,'Choose units').slice(1)} value={units} onChange={v=>{setUnits(v);setValid(false)}}/>
      {config.imports.some(r=>!r.removed)&&<Select label="Import action" options={choices(Object.fromEntries(config.imports.filter(r=>!r.removed).map(r=>[r.id,'Replace #'+r.id+' · '+r.filename])),'Add or link overlapping data')}
        value={settings.replace||''} onChange={replace=>change({replace})}/>}
    </div>
    <p>Verify miles against the report settings. Leave unconfirmed coverage and suppression settings unknown.</p>
    {preview && !preview.id && <>
      <details><summary>Review profile, declared coverage and source settings</summary>
        <div className="gps-form">{Object.entries(settings.profile).filter(([k])=>!['distance','proximity_meters'].includes(k)).map(([key,value])=>{
          const update=v=>change({profile:{...settings.profile,[key]:v}})
          return fields[key]?<Select key={key} label={names[key]||label(key)} options={choices(fields[key],'Unknown')} value={value} onChange={update}/>:
            <label key={key}>{names[key]||label(key)}<input placeholder="Unknown" type={['from','to'].includes(key)?'date':'text'} value={value} onChange={e=>update(e.target.value)}/></label>
        })}</div>
      </details>
      {preview.empty_report && <label>
        <input type="checkbox" checked={!!settings.confirm_empty} onChange={e=>change({confirm_empty:e.target.checked})}/>
        I verified this report contains no trips for the declared vehicles and dates. Record coverage only.
      </label>}
      <details><summary>Correct column mapping and inspect source rows</summary>
        <div className="gps-form">
          <label>Header row<input type="number" min="1" value={settings.header} onChange={e=>change({header:Number(e.target.value),mapping:{}})}/></label>
          {preview.fields.map(k=><Select key={k} label={label(k)} options={[{value:'',label:'Unmapped'},...preview.headers]}
            value={settings.mapping[k]||''} onChange={v=>change({mapping:{...settings.mapping,[k]:v}})}/>)}
        </div>
        {preview.sample.map((row,i)=><Facts key={i} values={row}/>)}
      </details>
    </>}
    {!preview?.id && <Button disabled={!file||busy} onClick={()=>submit(false)}>{preview?'Refresh preview':'Preview GPS report'}</Button>}
    {preview && <div aria-live="polite"><h3>{preview.id?'Imported #'+preview.id:'Preview'}</h3>
      <p>{preview.dates.length?preview.dates[0]+' – '+preview.dates.at(-1):'No activity dates'} · {preview.profile.timezone||'Timezone unavailable'} · {preview.profile.coverage} coverage · Overlapping imports {preview.overlaps.join(', ')||'none'}</p>
      <Facts values={{'Rows in file':preview.counts.rows,'Store visits':preview.counts.file_store_visits,
        'Locations to review':preview.counts.unresolved_locations,'Invalid rows':preview.counts.invalid}}/>
      <details><summary>How the file was processed</summary><Facts values={preview.counts}/></details>
      {!!preview.store_matches?.length&&<details><summary>Check matched stores and distances ({preview.store_matches.length})</summary>
        {preview.store_matches.slice(0,matches).map((r,i)=><div className="gps-suggestion" key={i}>
          <b>{r.name}</b><div>{r.address||'Street unavailable'}<small>{r.status} · {r.reason}{r.meters!=null?' · '+r.meters+' m':''}</small></div>
        </div>)}
        {matches<preview.store_matches.length&&<Button onClick={()=>showMatches(matches+20)}>Show more stores</Button>}
      </details>}
      {preview.impact?.batch && <Facts values={preview.impact}/>}
      {preview.problems.map(message=><p role="alert" key={message}>{message}</p>)}
      {[...preview.errors,...preview.conflicts].map((r,i)=><p key={i}>Row {r.row} · {r.reason||'Conflicts with '+r.imports.join(', ')}</p>)}
      <p>Accepted rows add new evidence. Links retain prior events. Invalid rows are skipped. Unresolved activity stays available for review.</p>
      <details><summary>Unresolved records ({preview.unresolved.length})</summary><Issues rows={preview.unresolved} resolve={row=>{resolve(row);setValid(false)}}/></details>
      {preview.id?<Button variant="primary" onClick={()=>open(preview)}>Open imported period</Button>:
        <Button variant="primary" disabled={busy||!valid} onClick={()=>submit(true)}>{settings.replace?'Confirm replacement':'Confirm import'}</Button>}
    </div>}
  </Panel>
}

function Issues({rows,resolve}){
  const [page,set]=useState(0)
  return <>{rows.slice(page*20,page*20+20).map((r,i)=><div className="gps-issue" key={i}>
    <Button onClick={()=>resolve(r)}>Identify {r.kind}</Button> {r.value} · {r.reason} {r.labels} {r.places}
    {r.stores?.length>0?' · '+r.stores.map(s=>'Store #'+s.number+(s.meters==null?'':' ('+s.meters+' m)')).join(', '):
      r.candidates?.length>0 && ' · Candidate IDs '+r.candidates.join(', ')}
  </div>)}
    {page>0 && <Button onClick={()=>set(page-1)}>Previous matches</Button>}
    {rows.length>(page+1)*20 && <Button onClick={()=>set(page+1)}>More matches</Button>}</>
}

function Rules({config,save,busy}){
  const [scope,setScope]=useState('personal')
  const defaults={rules:{},gap:5}
  const [data,set]=useState(config.personal||defaults)
  function value(k,v){set({...data,rules:{...data.rules,[k]:v}})}
  return <Panel title="Visit and review settings" subtitle="Presets are examples. Only checked rules apply. A short visit can also qualify.">
    {config.management && <Select label="Save for" value={scope} options={[{label:'My analysis',value:'personal'},{label:'Shared management rules',value:'shared'}]}
      onChange={v=>{setScope(v);set(config[v]||defaults)}}/>}
    <form onSubmit={e=>{e.preventDefault();save(scope,data)}}>
      <label>Maximum same-place gap in minutes<input type="number" min="0" max="1440" required value={data.gap} onChange={e=>set({...data,gap:Number(e.target.value)})}/></label>
      <p>PMT driving share uses valid measured travel and stops. The editable 20–25% example is off by default. Enable just the upper bound for a ceiling. Low driving alone does not indicate a performance issue.</p>
      <div className="gps-form">{Object.entries(config.rules).map(([k,r])=>{
        const current=data.rules[k]
        return <div className="gps-rule" key={k}>
          <label><input type="checkbox" checked={current!=null} onChange={e=>value(k,e.target.checked?r.default:null)}/> {r.label} ({r.unit})</label>
          <input type="number" step={['stores','visits'].includes(r.unit)?1:'any'} aria-label={r.label} min={r.min} max={r.max}
            disabled={current==null} value={current??r.default} required onChange={e=>value(k,e.target.value===''?'':Number(e.target.value))}/>
          {r.unit==='%' && <input aria-label={k==='max_travel'?'Travel percentage slider':r.label+' slider'} type="range" disabled={current==null} value={current??r.default}
            onChange={e=>value(k,Number(e.target.value))}/>}
        </div>
      })}</div>
      <Button type="button" onClick={()=>set(defaults)}>Restore defaults</Button>
      <Button disabled={busy} variant="primary">Save and apply to selected period</Button>
    </form>
  </Panel>
}

export default function GpsSettings({identify,base,workspace,config,onSaved,open,onExpired,revision}){
  const enabled=useEnabled()
  const [review,setReview]=useState(false)
  const [radius,setRadius]=useState(config.radius??50)
  const [busy,setBusy]=useState(false)
  const [message,tell]=useState('')
  const [removal,setRemoval]=useState(null)
  const [batch,setBatch]=useState('')
  const [mapping,set]=useState({kind:'vehicle',value:''})
  const mappingBox=useRef()
  React.useEffect(()=>{
    if(identify&&mappingBox.current)resolve({kind:'location',value:identify})
  },[identify])
  const issues=useResource(batch?base+'unresolved?id='+batch+'&revision='+revision:null,onExpired)
  const [policy,setPolicy]=useState(config.retention||{})
  async function run(fn){
    if(busy)return
    setBusy(true);tell('')
    try{await fn()}catch(e){if(e.status===401)onExpired();else tell(e.message)}finally{setBusy(false)}
  }
  const save=(path,data)=>run(async()=>{
    await post(base+path,data);tell('Saved. Reports will use the updated settings.');onSaved(path)
  })
  function resolve(row){
    set({kind:row.kind,value:row.value})
    mappingBox.current.open=true
    mappingBox.current.focus()
    mappingBox.current.scrollIntoView({block:'center'})
  }
  const patch=change=>set({...mapping,...change})
  return <>
    {(message||busy) && <p role="status" className="gps-message">{busy?'Processing GPS data…':message}</p>}
    {config.management?<><Intake {...{base,config,onSaved,open,busy,run,resolve}}/>
      <Panel title="Match stops to stores" help="Review uncertain matches before changing the distance. For example, nearby stores can share a parking lot. Check the address and number too. A match describes location evidence and cannot confirm service." subtitle={config.located+' stores have coordinates. A nearby store also needs a matching number, address or business name.'}>
        {enabled('Stores')&&<Button aria-expanded={review} onClick={()=>setReview(!review)}>{review?'Close address review':'Find missing store addresses ('+config.missing_addresses+')'}</Button>}
        {review&&<StoreAddresses {...{workspace,onExpired,onSaved}}/>}
        <details><summary>Parking distance · {config.radius??'50'} meters{config.radius==null?' by default':''}<SectionHint title="Parking distance"/></summary>
          <p>Allow for parking lots and GPS drift. Zero turns off nearby matching. Saving changes the workspace’s existing reports and future imports. Original GPS records stay unchanged.</p>
          <div className="gps-flex"><label>Maximum distance in meters<input type="number" min="0" max="200" value={radius} onChange={e=>setRadius(e.target.value)}/></label>
            <Button disabled={busy||radius===''||Number(radius)<0||Number(radius)>200} onClick={()=>save('radius',{meters:Number(radius)})}>Save distance</Button></div>
        </details>
      </Panel>
      <details className="gps-more"><summary>Import history and unresolved stops ({config.imports.length})</summary>
      <Panel title="Import history" subtitle="Removing a file retires its evidence. Reports use any remaining support.">
        {config.imports.map(r=><details key={r.id}>
          <summary>#{r.id} · {r.filename} · {r.removed?'Removed':(r.profile.from||r.dates[0])+' – '+(r.profile.to||r.dates.at(-1))}</summary>
          <Facts values={r.counts}/><Facts values={r.profile}/>
          {!r.removed && <div className="gps-flex">
            <Button onClick={()=>open(r)}>Open period</Button><Button onClick={()=>setBatch(r.id)}>Review matches</Button>
            <a className="button" href={'/api/'+base+'source?id='+r.id}>Original file</a>
            <Button onClick={()=>run(async()=>setRemoval(await post(base+'remove',{id:r.id})))}>Preview removal</Button>
          </div>}
        </details>)}
        {issues.error && <p role="alert">{issues.error}</p>}
        {issues.data && <><h3>Import #{batch} · {issues.data.length} unresolved</h3><Issues key={batch} rows={issues.data} resolve={resolve}/></>}
        {removal && <><Facts values={removal.impact}/><Button onClick={()=>setRemoval(null)}>Cancel</Button>
          <Button disabled={busy} onClick={()=>run(async()=>{
            await post(base+'remove',{id:removal.impact.batch,confirm:removal.token})
            setRemoval(null);setBatch('');onSaved('remove')
          })}>Confirm removal of import #{removal.impact.batch}</Button></>}
      </Panel>
      </details>
      <details className="gps-more" tabIndex="-1" ref={mappingBox}><summary>Correct a driver, vehicle or location</summary><Panel title="Identify a driver, vehicle or location" help="Use a dated correction for a known vehicle loan or location. Enter the original source value and check the dates before saving. A one-week loan should cover only that week. Corrections affect matching while the original report stays intact." subtitle="Save a dated correction to recalculate matching GPS evidence. Source values remain unchanged.">
        <div className="gps-form">
          <Select label="Mapping type" value={mapping.kind} options={['driver','vehicle','location']} onChange={kind=>set({kind,value:''})}/>
          <label>Original value<input value={mapping.value} onChange={e=>patch({value:e.target.value})}/></label>
          <Select label="Employee" value={mapping.employee_id||''} options={choices(Object.fromEntries(config.employees.map(e=>[e.id,e.name+' · #'+e.id])),'No employee')}
            onChange={employee_id=>patch({employee_id,team_id:''})}/>
          {mapping.kind!=='driver' && <Select label="Team" value={mapping.team_id||''} options={choices(config.teams,'No team')} onChange={team_id=>patch({team_id,employee_id:''})}/>}
          {mapping.kind==='location' && <>
            <Select label="Location category" options={choices(Object.fromEntries(config.categories.map((k,i)=>[k,categories[i]])),'Choose category')} value={mapping.category||''}
              onChange={category=>patch({category,store_id:''})}/>
            {mapping.category==='store' && <Select label="Store" options={choices(config.stores,'Choose store')} value={mapping.store_id||''} onChange={store_id=>patch({store_id})}/>}
            {mapping.category==='home' && <small>Link the employee or team to identify their commute. Without a link, the residence stays private and the trip remains unclassified.</small>}
            <label>Business name<input value={mapping.label||''} onChange={e=>patch({label:e.target.value})}/></label>
            {mapping.category!=='home' && <label><input type="checkbox" checked={!!mapping.base} onChange={e=>patch({base:e.target.checked})}/> Work base</label>}
          </>}
          {['from','to'].map(k=><label key={k}>Effective {k}<input type="date" value={mapping[k]||''} onChange={e=>patch({[k]:e.target.value})}/></label>)}
        </div>
        <Button variant="primary" disabled={busy} onClick={()=>save('mapping',mapping)}>Save mapping</Button>
        <details><summary>Mapping history ({config.mappings.length})</summary>
          {config.mappings.map(r=><Facts key={r.id} values={{...r.data,actor:r.actor,at:r.at}}/>)}
        </details>
      </Panel></details>
      <details className="gps-more"><summary>Data retention policy<SectionHint title="Data retention policy"/></summary><Panel title="Retention" subtitle="Record the approved policy for manual review. Nothing is automatically deleted.">
        <div className="gps-form"><label>Policy reference<input value={policy.policy||''} onChange={e=>setPolicy({...policy,policy:e.target.value})}/></label>
          <label>Days to retain<input type="number" value={policy.days??''} min="1" onChange={e=>setPolicy({...policy,days:e.target.value?Number(e.target.value):null})}/></label></div>
        <Button disabled={busy} onClick={()=>save('retention',{days:null,...policy})}>Save policy</Button>
      </Panel></details></>:<p>Imports, source files, corrections and review notes require management access.</p>}
    <details className="gps-more"><summary>Visit definitions and review rules<SectionHint title="Visit definitions and review rules"/></summary><Rules {...{config,save,busy}}/></details>
  </>
}
