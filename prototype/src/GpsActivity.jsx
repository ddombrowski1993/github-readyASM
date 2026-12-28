import {createPortal} from 'react-dom'
import {Measures,Insight,Breakdown,count,jumpTo} from './Analytics'
import {gpsMetrics,gpsTabs} from './contextTopics'
import {Hint,SectionHint} from './ContextHelp'
import React,{useContext,useEffect,useState} from 'react'
import {ArrowLeft,ArrowRight,Upload} from 'lucide-react'
import {Button,Panel,Select} from './ui'
import {Availability} from './availability'
import {api,post,Pending,useResource} from './live'
import GeographicMap,{located} from './GeographicMap'
import {SectionActions,SectionCenter} from './SectionExports'
import GpsPeriod,{available} from './GpsPeriod'
import GpsSettings,{Facts,label,choices} from './GpsSettings'
import TaskPanel from './SectionActions'
import './gps.css'

const tabs=['Overview','Daily Activity','Store Visits','Other Stops','Schedule & Assignment Comparison','Mileage & Route Analysis','Review Flags & Exceptions','Reports & Exports','Imports & Settings']
const guides=[
  'Choose a total to see what contributed to it, or open a month, week or day below.',
  'Open a day or a stop to check arrivals, departures and the recorded route.',
  'Choose a store to see repeat visits, time on site and who visited.',
  'Review facilities and stops that could not be linked to a store.',
  'Choose a published schedule to compare planned visits with recorded stops.',
  'Compare miles and travel time across the selected period.',
  'Check missing records and unusual activity before drawing conclusions.',
  'Download individual reports or combine sections into one file.',
  'Add reports, review store matches and manage corrections.'
]
const drivingDays=['included_days','omitted_days']
const overview=['comparison','gps.overview','gps.history','periods','weekly','areas','gps.daily_activity','gps.repeat_visits','gps.review_flags','gps.coverage','calendar']
const sections=[overview,['gps.daily_activity','timeline','gps.start_finish','gps.concentration','gps.visit_details','gps.other_stops','gps.travel_store_time','gps.schedule_comparison','gps.review_flags','gps.missing_dates','by_subject'],
  ['gps.store_summary','store_subjects','gps.visit_details','gps.repeat_visits','gps.concentration','gps.short_visits','gps.other_assignments'],
  ['other_summary','gps.other_stops','gps.supply_stops'],['gps.schedule_comparison','gps.other_assignments'],
  ['gps.overview','gps.history','weekly','gps.daily_activity','gps.travel_store_time','gps.mileage','timeline'],
  ['gps.review_flags','gps.management_notes','gps.missing_dates','gps.coverage','calendar'],[],[]]
const cards=[
  ['Coverage and workdays',{expected_days:1,observed_days:1,covered_days:6,review_days:6}],
  ['Visits',{unique_stores:2,visits:2,repeat_visits:2,other_stops:3}],
  ['Time and distance',{store_minutes:2,travel_minutes:5,travel_percent:5,idle_minutes:5,miles:5,miles_per_day:5,average_span_minutes:1}],
  ['Assignment and schedule',{assigned_stores:4,other_technician_stores:4,scheduled_stores:4,schedule_percent:4}],
]
const columnNames={driving_basis:'Driving share calculation',included_travel_minutes:'Included travel (min)',included_measured_minutes:'Included measured time (min)',measured_minutes:'Measured time (min)',driving_change_pp:'Driving change (pp)',miles_change:'Change (mi)',comparison_note:'Month comparison',threshold_minutes:'Minimum visit (min)',window_days:'Days in window',travel_percent:'Driving share',travel_ratio_minutes:'Included travel (min)',denominator_minutes:'Measured (min)',driving_target:'PMT range',assignee:'Assigned to',employee:'Visiting technician',match_meters:'Distance to store (m)',match:'Store match',minutes:'Duration (min)',address_status:'Address source',location:'Location',travel_minutes:'Travel (min)',store_minutes:'Store time (min)',idle_minutes:'Idle (min)'}
const primary='date weekday start end number employee vehicle store_number location address address_status match match_meters assignee schedule kind minutes miles idle_minutes travel_minutes store_minutes span_minutes travel_percent visits repeat_visits main_store concentration_percent assignment schedule status rule finding severity evidence coverage state'.split(' ')
const dayStats=['miles','travel_percent','store_minutes','concentration_percent','average_minutes','median_minutes','idle_minutes','schedule_percent','span_minutes','visits','assigned_visits','other_technician_visits','scheduled_visits','outside_schedule','repeat_visits','short_visits','supply_stops','review_days']
const colors={'Within configured range':'green','Review suggested':'orange','Outside configured range':'red','Insufficient data or not applicable':'gray'}
// Keep the report's wall clock and offset, even when the viewer is in a different time zone.
function localTime(value) {
  const parts = typeof value==='string' && value.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?([+-]\d{2}:\d{2})$/)
  if(!parts)return value
  const [,day,hour,minute,seconds,offset]=parts
  const date=new Date(day+'T00:00:00Z').toLocaleDateString('en-US',{weekday:'short',month:'short',day:'numeric',year:'numeric',timeZone:'UTC'})
  return date+' · '+(Number(hour)%12||12)+':'+minute+(seconds==='00'?'':':'+seconds)+(Number(hour)<12?' AM':' PM')+' UTC'+offset
}
const show=(k,v)=>v==null||v===''?'Unavailable':typeof v==='boolean'?v?'Yes':'No':typeof v==='number'?v.toLocaleString(undefined,{maximumFractionDigits:2})+(k.endsWith('_percent')?'%':''):String(['start','end','first_activity','last_activity'].includes(k)?localTime(v):v)
const detailFilters=['store','location_type','match_quality','duration_band']
const clean={timeline_kind:'',session_id:'',event_id:'',sort:'',focus:''}

// An overnight event can have a separate interval on each local day.
const sameStop = (a,b) => !!a && !!b && a.event_id===b.event_id && a.date===b.date

function MapPanel({points,route,detail,onStop}){
  const all=points.map((row,i)=>({...row,id:i+1,latitude:row.lat,longitude:row.lon,
    markerLabel:route?'Stop '+row.number+' · '+(row.store_number?'Store '+row.store_number:row.location||'Unknown location')+' · '+row.date:null,
    store_number:row.store_number||row.location||'Stop'}))
  const stores=all.filter(located)
  const selected=route && stores.find(row=>sameStop(row,detail))
  if(!stores.length)return <p>No authorized coordinates available. Use the records below.</p>
  const previous=new Map(), routes=[]
  if(route)for(const r of all){
    const key=r.date+' '+r.vehicle
    if(!located(r)){previous.delete(key);continue}
    const point=[r.lon,r.lat]
    if(previous.has(key))routes.push([previous.get(key),point])
    previous.set(key,point)
  }
  return <>
    <p>{route?'Select a stop to open its timeline record. Arrows show the order of visible stops for each vehicle and day. They do not trace a road route.':'Schedule evidence by store. Green indicates qualifying evidence, gray indicates other states.'}</p>
    {route && <Select label="Find a mapped stop" value={selected?String(selected.id):''}
      options={[{value:'',label:'Choose a stop'},...stores.map(row=>({value:String(row.id),label:row.markerLabel}))]}
      onChange={value=>{if(value)onStop(all[Number(value)-1])}}/>}
    <GeographicMap title={route?'Recorded stop order':'Scheduled stores'} stores={stores} routes={routes}
      selectOnMarker={route} stopPopup={route} selected={selected?[selected.id]:[]}
      onStore={route?pointId=>onStop(all[pointId-1]):undefined}
      routeColors={routes.map(()=> '#0b826b')} fitKey={JSON.stringify(stores.map(r=>[r.lat,r.lon]))}
      numberFor={r=>r.number||r.id} colorFor={r=>route||r.status==='Qualifying evidence'?'#087c62':'#566783'}
      describe={r=>[r.location,r.address,r.vehicle,localTime(r.start),localTime(r.end),r.minutes==null?'Duration unavailable':show('minutes',r.minutes)+' minutes',r.inbound_miles!=null?show('miles',r.inbound_miles)+' incoming miles':null,r.schedule,r.status,r.coverage]} />
  </>
}

function Trend({rows,open,kind}){
  const [metric,set]=useState(kind==='gps.repeat_visits'?'repeat_visits':'miles')
  const max=Math.max(0,...rows.map(r=>r[metric]||0))
  return <div className="gps-trend">
    <Select label="Chart measure" value={metric} onChange={set} options={dayStats.filter(k=>rows.some(r=>k in r)).map(value=>({value,label:label(value)}))}/>
    {rows.map((r,i)=><button key={i} onClick={()=>open(r)} disabled={r.coverage==='Outside coverage'}>
      <span>{r.employee||r.vehicle||r.store_number||r.date||r.start+' – '+r.end}</span>
      <span>{r[metric]!=null && <i style={{width:(max?r[metric]/max*100:0)+'%'}}/>}</span>
      <b>{show(metric,r[metric])}</b>
    </button>)}
  </div>
}

function Editor({row,base,filters,refresh,close,review}){
  const [error,setError]=useState('')
  const [busy,set]=useState(false)
  async function save(e){
    e.preventDefault()
    const form=Object.fromEntries(new FormData(e.target))
    const operation=review?'review':form.duty?'duty':'hours'
    const body=review?{filters,finding_id:row.finding_id,evidence_id:row.evidence_id,...form}:
      {date:row.date,employee_id:row.employee_id,...form,hours:Number(form.hours)}
    set(true)
    try{await post(base+operation,body);close();refresh()}catch(err){setError(err.message)}finally{set(false)}
  }
  return <div className="gps-editor">
    <h3>{row.date} · {row.employee||row.vehicle}</h3>
    {review?<form onSubmit={save}>
      <p>{row.finding} {row.renewed_review?'Evidence changed. Review again.':''}</p>
      <label>Status<select name="status" defaultValue={row.status}>{['Open','Reviewed','Explained','Data Correction Required','Resolved'].map(v=><option key={v}>{v}</option>)}</select></label>
      <label>Private management note<textarea name="note" defaultValue={row.note||''} placeholder="Coverage help, parts pickup, training, maintenance, emergency support, source correction…"/></label>
      <Button disabled={busy}>Save review</Button>
    </form>:<>
      <p>Vehicle span includes gaps. Reported hours are a separate measure. This comparison has no effect on pay or attendance.</p>
      <form onSubmit={save}><div className="gps-form">
        <label>Reported hours<input name="hours" type="number" step="any" min="0" max="25" required/></label>
        <label>Source<input name="source" required/></label><label>Explanation<input name="explanation"/></label><label>Management review<input name="review"/></label>
      </div><Button disabled={busy}>Save reported hours</Button></form>
      <form onSubmit={save}><label>Driving expectation<select name="duty">{['Training','Non-driving duties','Scheduled day off','Clear'].map(v=><option key={v}>{v}</option>)}</select></label>
        <Button disabled={busy}>Save duty context</Button></form>
    </>}
    <Button onClick={close}>Cancel</Button>{error && <p role="alert">{error}</p>}
  </div>
}

function VisitEvidence({filters,base,workspace,config,go,change,refresh}) {
  const pendingStop=React.useRef(null)
  const [page,setPage]=useState(1)
  const [state,set]=useState({})
  const request=JSON.stringify({filters,tables:{timeline:page}})
  useEffect(()=>{
    const controller=new AbortController()
    api(base+'report',{method:'POST',headers:{'Content-Type':'application/json'},body:request,signal:controller.signal})
      .then(data=>{if(!controller.signal.aborted)set({request,table:data.tables.timeline})})
      .catch(e=>{if(!controller.signal.aborted)set({request,error:e.message})})
    return ()=>controller.abort()
  },[base,request])
  if(request!==state.request||state.error)return <Pending error={state.error}/>
  return <Report pendingStop={pendingStop} id="timeline" table={state.table} page={setPage} evidence {...{workspace,base,config,filters,go,change,refresh}}/>
}

function Report({readOnly=false,day,pendingStop,id,table,config,filters,workspace,base,refresh,change,go,page,tab,evidence}){
  const {rows,total,limit}=table
  const [detail,set]=useState(null)
  const [missingStop,missing]=useState(false)
  function selectStop(point){
    if(point.page!==table.page){
      pendingStop.current=point
      page(point.page)
      return
    }
    const record=rows.find(row=>sameStop(row,point))
    missing(!record)
    set(record || null)
  }
  useEffect(()=>{
    if(id!=='timeline'||!pendingStop.current)return
    const point=pendingStop.current
    pendingStop.current=null
    const record=rows.find(row=>sameStop(row,point))
    if(record)set(record)
    else missing(true)
  },[id,rows,pendingStop])
  const selectedRow=React.useRef(null)
  useEffect(()=>{
    const row=selectedRow.current
    if(!row)return
    const box=row.closest('.gps-scroll')
    box.scrollTop+=row.getBoundingClientRect().top-box.getBoundingClientRect().top-box.clientHeight/2
  },[detail])
  const editorRef=React.useRef(null)
  const [editor,edit]=useState(null)
  useEffect(()=>{if(detail||editor)editorRef.current?.scrollIntoView({block:'center'})},[detail,editor])
  const key=id.slice(4)
  const column=k=>columnNames[k]||label(k)
  const title=evidence?'Events supporting this visit':config.titles[id]||config.extras[id]
  const cols=new Set(rows.flatMap(Object.keys))
  const [expanded,expand]=useState(false)
  const priority={
    comparison:'employee vehicle travel_percent driving_target travel_ratio_minutes denominator_minutes omitted_travel_days miles unique_stores visits coverage',
    'gps.schedule_comparison':'store_number assignee evidence coverage threshold_minutes minutes qualifying_sessions start end completion order service',
    weekly:'start end travel_percent travel_ratio_minutes denominator_minutes driving_target omitted_travel_days coverage miles unique_stores visits store_minutes',
    'gps.history':'start end travel_percent driving_change_pp miles miles_change comparison_note coverage driving_target travel_ratio_minutes denominator_minutes unique_stores',
    timeline:tab===5 || day?.partly_included?'number kind start end minutes miles driving_basis included_travel_minutes included_measured_minutes location employee vehicle':'number kind start end minutes miles excluded location address employee vehicle match match_meters',
    'gps.travel_store_time':'date driving_basis travel_percent included_travel_minutes included_measured_minutes driving_target travel_minutes measured_minutes store_minutes idle_minutes unmeasured_gap_minutes coverage',
    'gps.visit_details':'location address start end minutes employee assignee schedule match match_meters address_status vehicle',
    'gps.store_summary':'location address visits minutes employees distinct_dates repeat_visits first_date last_date address_status',
    'gps.daily_activity':tab===5?'date weekday driving_basis travel_percent included_travel_minutes included_measured_minutes driving_target travel_minutes measured_minutes miles store_minutes coverage':'date weekday state coverage employee vehicle visits miles store_minutes travel_minutes idle_minutes first_activity last_activity',
    'gps.review_flags':'date finding rule severity status employee vehicle location evidence',
    'gps.other_stops':'location category start end minutes employee vehicle match match_reason',
  }[drivingDays.includes(id)?'gps.travel_store_time':id]?.split(' ')||[]
  const allFields=[...new Set([...[...priority,...primary].filter(k=>cols.has(k)),...cols])]
  const fields=expanded?allFields:allFields.filter(k=>!['lat','lon','source','version','source_quality','mapping_version','event_ids'].includes(k)&&!k.endsWith('_id')).slice(0,12)
  const visits=['visit_details','other_stops','other_assignments','short_visits'].includes(key)
  function open(r,trigger){
    if(id==='comparison')return go(1,{employee_id:r.employee_id||'',vehicle:r.employee_id?filters.vehicle||'':r.vehicle||''},undefined,trigger)
    if(['weekly','gps.history','periods'].includes(id))return go(tab===5?5:0,{start:r.start,end:r.end,compare_start:'',compare_end:''})
    if(id==='timeline'||visits){missing(false);return set(r)}
    if(r.store_number && id!=='store_subjects')return go(2,{store:r.store_number})
    if(id==='store_subjects')return go(2,{store:r.store_number,employee_id:r.employee_id||'',vehicle:r.vehicle||''})
    if(r.date && r.coverage!=='Outside coverage')return go(1,{start:r.date,end:r.date,employee_id:r.employee_id||filters.employee_id||'',vehicle:!r.employee_id&&r.vehicle?r.vehicle:filters.vehicle||''},undefined,trigger)
    set(r)
  }
  const parent=Object.keys(config.support).find(k=>config.support[k].includes(id))
  const exportable=!!config.titles[id]||parent
  const definition=config.definitions[parent||id]
  const chart=['gps.history','gps.daily_activity','weekly','comparison','gps.repeat_visits'].includes(id)
  return <Panel title={title} info={definition && [definition,"32"]} subtitle={total+' records'} action={exportable?<SectionActions workspace={workspace} id={parent||id} filters={parent?{...filters,variant:id}:filters} title={title}/>:null}>
    {definition && <details><summary>How this is calculated</summary><p>{definition}</p></details>}
    {id==='timeline' && day?.observed && (day.travel_percent==null || day.partly_included) && <p role="status">{day.driving_basis}</p>}
    {id==='timeline' && !evidence && <Select label="Timeline activity" value={filters.timeline_kind || ''}
      onChange={timeline_kind=>change({timeline_kind})} options={[{value:'',label:'All activity'},
        {value:'travel',label:'Travel'},{value:'stop',label:'Stops'},{value:'idle',label:'Idle'}]} />}
    {id==='timeline' && filters.timeline_kind && <p>Only {filters.timeline_kind} intervals are shown here. Daily totals include all activity. Excluded intervals do not contribute to driving share.</p>}
    {table.points?.length>0 && <MapPanel points={table.points} route={id==='timeline'} detail={detail} onStop={selectStop}/>}
    {missingStop && <p role="status">The timeline changed. Select the stop again on the updated map.</p>}
    {chart && rows.length>0 && <Trend rows={rows} open={open} kind={id}/>}
    <div ref={editorRef}/>
    {editor && <Editor {...{base,filters,refresh}} review={id==='gps.review_flags'} row={editor} close={()=>edit(null)}/>}
    {detail && <div className="gps-editor"><h3>Supporting record</h3>
      {id==='timeline' && <><p>Driving share · {detail.driving_basis}</p>
        <Facts values={{'Included travel (min)':detail.included_travel_minutes,'Included measured time (min)':detail.included_measured_minutes,Source:detail.source}}/></>}
      {detail.location && <><h3>{detail.location}</h3>
        {detail.address && <p>{detail.address} · {detail.address_status}</p>}
        {detail.kind==='travel'?<Facts values={{Departure:localTime(detail.start),Arrival:localTime(detail.end),'Travel minutes':detail.minutes,Miles:detail.miles}}/>:
        <Facts values={{['Assigned '+filters.service]:detail.assignee,'Visiting technician':detail.employee,
          'Location type':detail.category && label(detail.category),'Store number':detail.store_number,
          Arrival:localTime(detail.start),Departure:localTime(detail.end),'Minutes at location':detail.minutes,Schedule:detail.schedule,
          Match:detail.match,Reason:detail.match_reason,'Distance to store (m)':detail.match_meters}}/>}
        {!readOnly&&config.management&&['unclassified','unresolved'].includes(detail.category)&&detail.location!=='Unidentified location'&&
          <Button onClick={()=>go(8,{},detail.location)}>Identify this location</Button>}</>}
      <details open={!detail.location}><summary>All fields and available coordinates</summary><Facts values={detail}/></details>
      {(visits||id==='timeline') && <SectionActions workspace={workspace} title="Selected activity"
        id={id==='timeline'?'gps.daily_activity':key==='other_stops'?id:'gps.visit_details'}
        filters={{...filters,...(id==='timeline'?{event_id:detail.event_id}:{session_id:detail.session_id})}}/>}
      <Button onClick={()=>set(null)}>Close detail</Button>
      {visits && <VisitEvidence key={detail.session_id} filters={{...filters,session_id:detail.session_id}}
        {...{workspace,base,config,go,change,refresh}}/>}</div>}
    {!total?<p>No applicable records for these filters.</p>:<>
      {(expanded||fields.length<allFields.length)&&<Button onClick={()=>expand(!expanded)}>{expanded?'Show key columns':'Show all columns'}</Button>}
      <div tabIndex="0" role="region" aria-label={title+' records'} className="gps-scroll">
        <table><thead><tr><th>Details</th>{fields.map(k=><th key={k}>{evidence?column(k):<button onClick={()=>change({sort:k,focus:id,descending:filters.sort!==k||!filters.descending})}>
          {column(k)} {filters.focus===id&&filters.sort===k?(filters.descending?'↓':'↑'):'↕'}</button>}{gpsMetrics[k] && <Hint title={column(k)} topic={gpsMetrics[k]}/>}</th>)}</tr></thead>
          <tbody>{rows.map((r,i)=><tr key={i} ref={detail===r?selectedRow:null} aria-current={detail===r?'true':undefined}><td>
            <Button data-gps-row={id+'-'+i} disabled={r.coverage==='Outside coverage'} onClick={event=>open(r,event.currentTarget)}>{id==='gps.history'?'Month':id==='weekly'?'Week':r.date&&!visits&&id!=='timeline'?'Day':'View'}</Button>
            {config.management && (id==='gps.review_flags'||id==='by_subject'&&r.employee_id!=null) &&
              <Button onClick={()=>edit(r)}>{id==='gps.review_flags'?'Review':'Hours'}</Button>}
          </td>{fields.map(k=><td key={k} className={colors[r[k]]||''}>{show(k,r[k])}</td>)}</tr>)}</tbody>
        </table>
      </div>
      {total>limit && <div className="gps-flex"><Button disabled={table.page===1} onClick={()=>page(table.page-1)}>Previous</Button>
        Page {table.page} of {Math.ceil(total/limit)}
        <Button disabled={table.page*limit>=total} onClick={()=>page(table.page+1)}>Next</Button></div>}
    </>}
  </Panel>
}

function VisitMap({points,go}) {
  const stores=points.map((r,i)=>({...r,id:i+1,latitude:r.lat,longitude:r.lon})).filter(located)
  if (!stores.length)return <p>No matched stores with authorized coordinates in this selection.</p>
  const open=id=>go(2,{store:points[id-1].store_number},'visits')
  return <Panel title="Recorded store activity">
    <div className="bi-tools">
      <span className="mint">Qualifying</span><span className="blue">Other matched stops</span>
      <Select label="Find a store on the map" value="" onChange={id=>id&&open(Number(id))}
        options={[{value:'',label:'Select a store…'},...stores.map(r=>({value:String(r.id),label:r.store_number+' · '+r.visits+' arrivals'}))]}/>
    </div>
    <p className="bi-note">Choose a marker or use the list for overlapping stores. {points.length-stores.length} stores without coordinates.</p>
    <GeographicMap title="Matched stores" stores={stores} clusterStores selectOnMarker onStore={open}
      fitKey={JSON.stringify(stores.map(r=>[r.lat,r.lon]))}
      colorFor={r=>r.qualifying_visits?'#087c62':'#2563eb'}
      describe={r=>[r.visits+' arrivals',r.repeat_visits+' returns',r.minutes==null?'Duration unavailable':count(r.minutes)+' measured minutes']}/>
  </Panel>
}

function driverLabel(config,person){
  if(!person)return ''
  return person.name+(config.employees.some(other=>other.id!==person.id && other.name===person.name)?' · #'+person.id:'')
}

function ActivitySummary({summary:s,scope,filters,config,go,tab,change,coverage}) {
  const scoped=detailFilters.some(k=>filters[k])||filters.assignment||filters.visit_kind
  const visit=scoped?scope:s
  const source=config.profiles[filters.profile]
  const employee=config.employees.find(r=>String(r.id)===String(filters.employee_id))
  const subject=[driverLabel(config,employee),config.teams[filters.team_id],filters.vehicle&&'Vehicle '+filters.vehicle].filter(Boolean).join(' · ')||'All technicians and vehicles'
  const known=s.visits!=null
  const gaps=scope.current_gaps
  const threshold=scope.threshold
  const arrival=(kind,title,key,note)=>({title,value:known?visit[key]:null,note,
    help:gpsMetrics[key]||(key==='qualifying_visits'?['Matched arrivals with a complete measured duration at or above the selected minimum. A session already in progress can support schedule evidence without adding an arrival.','32']:null),
    action:known && visit[key] && (kind==='arrivals'||!filters.visit_kind||['arrivals',kind].includes(filters.visit_kind))?
      ()=>go(2,{visit_kind:kind==='arrivals'&&filters.visit_kind?filters.visit_kind:kind},'visits'):null})
  return <div className="bi-box">
    <div className="bi-caption">
      <b>{filters.start} – {filters.end}</b><span>{subject} · {source.timezone}</span>
      <span>Last import · {localTime(coverage.last_import)||'Unavailable'}</span>
      <button className="bi-link" onClick={()=>jumpTo('gps-options')}>Change period or technician</button>
    </div>
    {scoped && <p className="bi-note">Visit counts follow the store and visit filters. Travel and coverage include the full period for this selection.</p>}
    <Measures className="gps-key" items={[
      arrival('arrivals','Stores visited','unique_stores','Distinct arrivals by store'),
      arrival('arrivals','Store visits','visits','Matched arrivals'),
      arrival('qualifying','Qualifying visits','qualifying_visits',threshold==null?'Rule disabled':'At least '+threshold+' min'),
      arrival('returns','Repeat visits','repeat_visits','After first arrival'),
      {title:'Store time',value:known?(scoped?scope.minutes:s.store_minutes):null,note:(scoped?scope.incomplete:s.incomplete_store)?'Partial minutes':'Measured minutes',
        help:['Measured stop minutes inside the period. Overlapping intervals for the same vehicle or person count once. Separate session rows can overlap.','32'],
        action:known?()=>go(2,{},'visits'):null},
      {title:'Miles driven',value:s.miles,note:s.incomplete_miles?'Partial distance':'Reported distance',action:()=>go(5)},
      {title:'Travel time',value:s.travel_minutes,note:s.incomplete_travel?'Partial minutes':'Recorded minutes',action:()=>go(5)},
      {title:'Driving share',value:show('travel_percent',s.travel_percent),note:'Eligible time only',help:gpsMetrics.travel_percent,action:()=>go(5)}
    ]}/>
    {known ? <Insight action={()=>go(1)} label="Review days">
      <b>{s.observed_days} dates with recorded activity</b> · {s.outside_days} outside coverage · {s.uncertain_days} uncertain.
      {s.overlap_conflict?' Overlapping records conflict. Check the timeline.':''} Activity cannot confirm work completion.
    </Insight>:<p role="status">No recorded activity or confirmed coverage for this selection. Missing GPS data cannot establish inactivity.</p>}
    {scoped && <button className="bi-link" onClick={()=>change({store:'',location_type:'',duration_band:'',match_quality:'',assignment:'',visit_kind:''})}>Clear visit filters</button>}
    {!scoped && gaps && <details className="bi-gaps"><summary>{gaps.length} currently assigned {filters.service} stores without a recorded qualifying session</summary>
      <p>Current active inventory compared with selected activity. Includes qualifying time carried into the period. Assignments may have changed and coverage may be incomplete.</p>
      <div className="bi-tokens">{gaps.map(store=><button key={store} onClick={()=>go(2,{store},'visits')}>Store {store}</button>)}</div>
    </details>}
    {tab===0 && scope.points.length>0 && <Breakdown title="Store arrivals" limit={4} groups={[{
      name:'Stores',prefix:'Store ',rows:scope.points.filter(r=>r.visits).map(r=>({name:r.store_number,total:r.visits}))
        .sort((a,b)=>b.total-a.total).slice(0,8),note:'Most arrivals in the selection',open:store=>go(2,{store,visit_kind:filters.visit_kind||'arrivals'},'visits')
    }]} empty="Only sessions already in progress."/>}
  </div>
}

function Reports({slot,restore,workspace,base,config,filters,go:forward,change,back,tab,revision,refresh,onExpired}){
  const pendingStop=React.useRef(null)
  const [pages,paginate]=useState(restore.pages || {})
  const restored=React.useRef(false)
  const [breakdown,showDays]=useState(restore.breakdown ?? (drivingDays.includes(filters.focus)?filters.focus:''))
  function go(target,patch,identify,active=document.activeElement){
    const container=active?.closest('.gps-scroll')
    forward(target,patch,identify,{pages,breakdown,row:active?.dataset.gpsRow,
      left:container?.scrollLeft,top:container?.scrollTop})
  }
  const [state,update]=useState({})
  const [retry,repeat]=useState(0)
  const ids=sections[tab].filter(id=>(config.titles[id]||config.extras[id])&&(id!=='periods'||filters.compare_start)&&(id!=='areas'||filters.compare_areas))
  if(tab===2 && (filters.store||filters.visit_kind||restore.identify==='visits') && ids.includes('gps.visit_details'))ids.unshift(...ids.splice(ids.indexOf('gps.visit_details'),1))
  if(tab===2 && filters.schedule && config.titles["gps.schedule_comparison"]) ids.unshift('gps.schedule_comparison')
  const requested=tab===5?[...ids,...drivingDays]:ids
  const request=JSON.stringify({filters,tables:Object.fromEntries(requested.map(id=>[id,pages[id]||1]))})
  const version=request+':'+revision+':'+retry
  useEffect(()=>{
    const controller=new AbortController()
    api(base+'report',{method:'POST',headers:{'Content-Type':'application/json'},body:request,signal:controller.signal})
      .then(data=>{if(!controller.signal.aborted)update({version,data})})
      .catch(e=>{if(controller.signal.aborted)return;if(e.status===401)onExpired();else update({version,error:e.message})})
    return ()=>controller.abort()
  },[base,request,version,onExpired])
  useEffect(()=>{
    if(restore.identify==='visits' && state.version===version && state.data && restore.scroll==null){
      jumpTo('gps-visit-results')
      return
    }
    if(restored.current || restore.scroll==null || state.version!==version || !state.data)return
    restored.current=true
    const row=restore.row && document.querySelector('[data-gps-row="'+CSS.escape(restore.row)+'"]')
    if(row){
      const fold=row.closest('details.gps-more')
      if(fold)fold.open=true
      row.focus({preventScroll:true})
      const container=row.closest('.gps-scroll')
      if(container){container.scrollLeft=restore.left||0;container.scrollTop=restore.top||0}
    }
    window.scrollTo({top:restore.scroll,behavior:'instant'})
  },[restore,state.version,version])
  if(version!==state.version)return <Pending/>
  if(state.error)return <><Pending error={state.error}/><Button onClick={()=>repeat(retry+1)}>Retry</Button></>
  const {data}=state
  const scoped={...filters,revision:data.revision}
  const visible=tab===7?config.titles:Object.fromEntries(ids.filter(k=>config.titles[k]).map(k=>[k,config.titles[k]]))
  const summary=data.tables['gps.overview']?.rows[0]
  const coverage=data.coverage_detail
  return <>
    {slot && summary && tab===0 && createPortal(<ActivitySummary {...{summary,scope:data.visit_scope,filters,config,go,tab,change,coverage}}/>,slot)}
    {tab===2 && data.visit_scope && <>
      <div className="bi-caption" id="gps-map-summary">
        <b>{data.visit_scope.visits} matching arrivals · {data.visit_scope.unique_stores} stores</b>
        <span>{data.visit_scope.qualifying_visits==null?'Qualification disabled':data.visit_scope.qualifying_visits+' qualifying'} · {data.visit_scope.repeat_visits} returns</span>
      </div>
      {!data.visit_scope.visits && <p>No matching arrivals were recorded. Check coverage, filters and sessions already in progress.</p>}
      {data.visit_scope.points.length>0 && <VisitMap points={data.visit_scope.points} go={go}/>}
    </>}
    <div className="gps-warning">
      <strong>Data coverage</strong> · {coverage.outside_days} dates outside coverage · {coverage.uncertain_days} partial or uncertain
      <div>Last import in scope · {localTime(coverage.last_import)||'Unavailable'}</div>
      {!coverage.observed_days && <div>No recorded activity for the selected filters.</div>}
      <div className="gps-flex">
        <span>{coverage.unknown_intervals} {coverage.unknown_intervals===1?'interval':'intervals'} with unknown duration</span>
        {coverage.unknown_intervals>0 && <Button onClick={()=>go(1,{store:'',location_type:'',match_quality:'',duration_band:'Unknown'})}>Review all unknown durations</Button>}
      </div>
      <details><summary>Report settings and sources</summary>
        {coverage.gaps.length>0 && <div>Outside coverage · {coverage.gaps.join(', ')}</div>}
        {coverage.uncertain.length>0 && <div>Partial or uncertain · {coverage.uncertain.join(', ')}</div>}
        {coverage.unknown_dates.length>0 && <div>Unknown duration · {coverage.unknown_dates.join(', ')}</div>}
        <small>{data.warning}</small><small>{data.version}</small>
        <Button onClick={()=>{refresh();repeat(retry+1)}}>Refresh report</Button>
      </details>
    </div>
    {[2,4].includes(tab) && filters.schedule && <TaskPanel title="Scheduled visit evidence"
      help="Choose a published schedule, then select No qualifying evidence to find stops without a qualifying session during covered dates. Dated visits use the scheduled day. Month-only PMT visits and older PMT schedules with no recorded mode use the full month. A shorter date selection, a gap for the assignee or an unknown visit duration can leave insufficient coverage. For example, 20 of 30 days cannot rule out a visit on the other ten. GPS does not certify service or attendance.">
      <p>{data.version.split(' · ')[0]} · Review ambiguous matches. A visit must meet the minimum duration in one session. GPS alone cannot establish service, attendance or misconduct.</p>
      {filters.vehicle && <div className="gps-flex"><span>Vehicle {filters.vehicle} only. A visit on another vehicle may be hidden.</span>
        <Button onClick={()=>change({vehicle:'',evidence_filter:''})}>Check all vehicles</Button></div>}
      <Select label="Schedule evidence" value={filters.evidence_filter||''} onChange={evidence_filter=>change({evidence_filter})}
        options={[{value:'',label:'All scheduled visits'},{value:'unmatched',label:'No qualifying evidence'},
          {value:'missing',label:'Insufficient coverage'},{value:'matched',label:'Qualifying evidence'},{value:'pending',label:'Pending work'}]} />
    </TaskPanel>}
    {summary&&tab!==0&&<div className="gps-key">{[['Driving share','travel_percent',5],['Measured travel (min)','travel_ratio_minutes',5],['Miles driven','miles',5],['Stores visited','unique_stores',2]].map(([title,k,target])=>
      <div className="gps-total" key={k}><button onClick={()=>go(target)}>{title}<strong>{show(k,summary[k])}<ArrowRight size={18}/></strong></button>{gpsMetrics[k] && <Hint title={title} topic={gpsMetrics[k]}/>}</div>)}</div>}
    {summary && tab===5 && <TaskPanel title="Drive time" status={summary.driving_target}
      help="Use this to investigate travel patterns. Choose a technician, then open a month, week or day. Driving share divides reported travel by measured travel plus stops on eligible days. For example, 90 of 300 measured minutes is 30%. Unknown times and conflicting overlaps can limit coverage. Filters leave imports and schedules unchanged.">
      <p>{show('travel_ratio_minutes',summary.travel_ratio_minutes)} travel minutes ÷ {show('denominator_minutes',summary.denominator_minutes)} valid minutes · {show('travel_percent',summary.travel_percent)}</p>
      <div className="gps-flex">
        {drivingDays.map(id=><Button key={id} aria-pressed={breakdown===id} variant={breakdown===id?'primary':'secondary'}
          disabled={!data.tables[id].total} onClick={()=>showDays(breakdown===id?'':id)}>
          {id==='included_days'?'Included days':'Omitted days'} · {data.tables[id].total}</Button>)}
        <span>{summary.outside_days} outside coverage · {summary.uncertain_days} uncertain</span>
      </div>
      <p>{summary.upper_percent == null ? 'Choose a PMT technician and configure optional bounds in Imports & Settings.' :
        'PMT target · '+(summary.lower_percent==null?'Up to ':summary.lower_percent+'–')+summary.upper_percent+'%'} Low driving alone does not indicate a performance issue. GPS measures vehicle activity. Paid hours require separate records.</p>
      {summary.partly_included_days>0 && <p role="status">{summary.partly_included_days} of the included days had some activity omitted. Open an included day to see which trips counted.</p>}
      <p>Each driver’s day is checked separately. When the driver is unknown, the vehicle is checked instead. Recorded travel stays visible even when omitted. The timeline counts overlapping minutes once, before detail filters.</p>
      <Button onClick={()=>go(5,{timeline_kind:'travel',focus:'timeline',sort:'minutes',descending:true})}>Longest trips first</Button>
    </TaskPanel>}
    {tab===5 && breakdown && data.tables[breakdown]?.total>0 && <Report
      key={breakdown} id={breakdown} table={data.tables[breakdown]} filters={scoped}
      page={n=>paginate({...pages,[breakdown]:n})} {...{pendingStop,workspace,base,config,go,change,tab,refresh}}/>}
    {summary && <details className="gps-more"><summary>More totals · workdays, travel time, assignments and schedules</summary><div className="gps-cards">{cards.map(([title,metrics])=><section key={title}><h3>{title}</h3>
      {Object.entries(metrics).map(([k,target])=><button key={k} onClick={()=>go(target)}>
        {label(k)} <b>{show(k,summary[k])}</b><ArrowRight size={14}/></button>)}</section>)}</div></details>}
    {tab===7 && <Panel title="Individual reports" subtitle="All downloads use the selected calendar period and subject.">
      {Object.entries(config.titles).map(([id,title])=><div className="gps-download" key={id}><b>{title}</b><SectionActions {...{id,title,workspace}} filters={scoped}/></div>)}
    </Panel>}
    {ids.map(id=>{
      const panel=<Report pendingStop={pendingStop} key={id+':'+(pages[id]||1)} {...{workspace,base,config,go,change,tab,refresh,id}} filters={scoped}
      day={filters.start===filters.end?data.tables['gps.daily_activity']?.rows[0]:null}
      table={data.tables[id]} page={n=>paginate({...pages,[id]:n})}/>
      if(tab===2 && id==='gps.visit_details')return <div key={id} className="bi-detail" id="gps-visit-results">
        <div className="bi-tools">
          {back && <Button icon={ArrowLeft} onClick={back}>Return to previous results</Button>}
          {!!data.visit_scope?.points.length && <Button onClick={()=>jumpTo('gps-map-summary')}>View store map</Button>}
          <span className="bi-note">{[filters.start+' – '+filters.end,
            driverLabel(config,config.employees.find(e=>String(e.id)===String(filters.employee_id))),
            filters.store&&'Store '+filters.store,filters.visit_kind,filters.duration_band,filters.assignment].filter(Boolean).join(' · ')}</span>
        </div>
        {panel}
      </div>
      return tab===0 && ['gps.coverage','calendar','gps.repeat_visits','gps.review_flags'].includes(id)?
        <details className="gps-more" key={id}><summary>{config.titles[id]||config.extras[id]} · {data.tables[id].total} records</summary>{panel}</details>:panel
    })}
    <SectionCenter workspace={workspace} filters={scoped} sections={visible} context={'GPS '+tabs[tab]} crossModule={tab===7}/>
  </>
}

function Compare({filters,change}){
  const [range,set]=useState({compare_start:filters.compare_start||'',compare_end:filters.compare_end||''})
  return <details><summary>Compare two periods</summary>
    <div className="gps-form">{Object.keys(range).map(k=><label key={k}>{label(k)}<input type="date" value={range[k]} onChange={e=>set({...range,[k]:e.target.value})}/></label>)}</div>
    <Button disabled={!range.compare_start||range.compare_end<range.compare_start} onClick={()=>change(range)}>Compare periods</Button>
    <Button onClick={()=>change({compare_start:'',compare_end:''})}>Clear comparison</Button>
  </details>
}

export function TechnicianTravel({workspace,employee,first,last,cutoff,onExpired}){
  const base='workspaces/'+workspace+'/gps/'
  const {data:config,error}=useResource(base+'options',onExpired)
  const [chosen,choose]=useState('')
  if(!config)return <Pending error={error}/>
  const profiles=Object.entries(config.profiles||{})
  if(!profiles.length)return <p>No GPS reports are available for this workspace.</p>
  const person=config.employees.find(row=>String(row.id)===employee)
  if(!person)return <p>GPS technician unavailable. Refresh the equipment trend.</p>
  const profile=chosen || (profiles.length===1?profiles[0][0]:'')
  const [year,month]=last.split('-').map(Number)
  const end=last===cutoff.slice(0,7)?cutoff:new Date(Date.UTC(year,month,0)).toISOString().slice(0,10)
  return <div className="gps bi-gps">
    <h4>GPS travel · {person.name} · #{employee}</h4>
    <p>Current directory match. GPS covers this technician’s recorded activity across all locations, independent of equipment filters.
      Driving share divides included travel by measured travel and stops. Changes compare consecutive full months with declared coverage. Driving change is in percentage points. Mileage and driving share alone do not indicate performance.</p>
    <Select label="GPS travel source" value={profile} onChange={choose}
      options={[{value:'',label:'Choose a source'},...profiles.map(([value,p])=>({value,label:p.timezone+' · Imports '+p.imports.join(', ')}))]}/>
    {profile && <TravelReports key={profile} {...{base,workspace,config,onExpired}}
      initial={{profile,employee_id:employee,start:first+'-01',end,service:'PMT'}}/>}
  </div>
}

function TravelReports({base,workspace,config,onExpired,initial}){
  const pendingStop=React.useRef(null)
  const [view,set]=useState({id:'gps.history',filters:initial,page:1})
  const [history,save]=useState([])
  const [state,update]=useState({})
  const {id,filters,page}=view
  const request=JSON.stringify({filters,tables:{[id]:page}})
  useEffect(()=>{
    const controller=new AbortController()
    api(base+'report',{method:'POST',headers:{'Content-Type':'application/json'},body:request,signal:controller.signal})
      .then(data=>{if(!controller.signal.aborted)update({request,data})})
      .catch(e=>{if(!controller.signal.aborted){if(e.status===401)onExpired();else update({request,error:e.message})}})
    return ()=>controller.abort()
  },[base,request,onExpired])
  function go(tab,patch){
    save([...history,view])
    set({id:id==='gps.history'?'gps.daily_activity':'timeline',filters:{...initial,...patch},page:1})
  }
  const data=state.request===request && state.data
  return <>
    {!!history.length && <Button onClick={()=>{set(history.at(-1));save(history.slice(0,-1))}}>
      {id==='timeline'?'Back to GPS days':'Back to GPS months'}</Button>}
    {data?<Report pendingStop={pendingStop} readOnly key={request} {...{workspace,config,base,id,go}} table={data.tables[id]}
      filters={{...filters,revision:data.revision}} page={page=>set({...view,page})}
      change={patch=>set({...view,filters:{...filters,...patch},page:1})}/>:<Pending error={state.request===request && state.error}/>}
  </>
}

export default function GpsActivity({workspace,name,onExpired,initial,areas,switchArea}){
  const base='workspaces/'+workspace+'/gps/'
  const [revision,reload]=useState(0)
  const modules=useContext(Availability)
  const {data:config,error}=useResource(base+'options?rev='+revision,onExpired,true)
  const [current,set]=useState({tab:initial?.store || initial?.employee ? 2 : 0,filters:{service:'PMT',
    ...(initial?.store ? {store:initial.store} : initial?.employee ? {employee_id:initial.employee} : {}),
    ...(initial?.vehicle?{profile:initial.profile,vehicle:initial.vehicle}:{})}})
  const [stack,save]=useState([])
  const [slot,setSlot]=useState(null)
  const {tab}=current
  if(error||!config)return <Pending error={error}/>
  if(!config.ready)return <Panel title="GPS Activity & Store Visits"><p role="status">Setup required. An administrator must apply the GPS database migration for this workspace.</p></Panel>
  const profiles=config.profiles
  const profile=profiles[current.filters.profile]?current.filters.profile:Object.keys(profiles)[0]
  const source=profiles[profile]
  const {start,end}=source?available(source,current.filters.start?'':current.filters.vehicle||''):{}
  const latest = end && start && start.slice(0,7)!==end.slice(0,7) ? end.slice(0,7)+'-01' : start
  const filters={...current.filters,profile,start:current.filters.start||latest,end:current.filters.end||end}
  const open=r=>{
    const dates=[...r.dates,r.profile.from,r.profile.to].filter(Boolean).sort()
    window.scrollTo({top:0});save([]);set({tab:0,filters:{service:filters.service,profile:r.profile_id,start:dates[0],end:dates.at(-1)}})
  }
  function change(patch){set({tab,filters:{...filters,...patch}})}
  function go(target,patch={},identify,context={}){
    save(old=>[...old,{tab,filters,scroll:window.scrollY,...context}])
    const local=['employee_id','vehicle','store'].some(k=>patch[k])
    set({tab:target,identify,filters:{...filters,...clean,...(target===7?{timeline_kind:filters.timeline_kind}:{}),...patch,...(local?{compare_areas:false}:{})}})
    window.scrollTo({top:0})
  }
  function refresh(action){
    reload(v=>v+1)
    if(action==='remove'){set({tab,filters:{service:'PMT'}});save([])}
    if(['personal','shared'].includes(action))change({preference:action})
  }
  const pick=(key,title,options,reset={})=><Select label={title} options={options} value={filters[key]||''}
    onChange={value=>change({...reset,...(['employee_id','team_id','vehicle','schedule'].includes(key)?{compare_areas:false}:{}),[key]:value})}/>
  const onTeam = r=>!filters.team_id || String(r.team_id)===String(filters.team_id)
  const selectedDriver = r=>String(r.id)===String(filters.employee_id)
  const guest = config.employees.some(r=>selectedDriver(r) && !onTeam(r))
  const periods=source && filters.start && filters.end
  const back=stack.length?()=>{set(stack.at(-1));save(stack.slice(0,-1))}:null
  const active=[...detailFilters,'visit_kind','employee_id','team_id','vehicle','timeline_kind','assignment','schedule','evidence_filter','rule','status','severity','compare_start','compare_areas','exclude_commute'].filter(k=>filters[k])
  return <div className="gps bi-gps">
    <div className="gps-title bi-head"><div><h1>GPS Activity &amp; Store Visits</h1><small>{name} · {tabs[tab]}</small></div>
      {tab!==8 && <div className="gps-flex" role="group" aria-label="GPS actions">
        {periods && tab!==7 && <Button onClick={()=>go(7)}>Export reports</Button>}
        {config.management && <Button onClick={()=>go(8)}>GPS settings</Button>}
        {config.management && <Button icon={Upload} variant="primary" onClick={()=>go(8)}>Upload GPS Report</Button>}
      </div>}
    </div>
    {periods && tab===0 && <div ref={setSlot} className="bi-slot"/>}
    {periods && <TaskPanel title="What do you want to check?" help="Choose a technician and period, then open a day to review the trip timeline. Store matching uses available identifiers and locations. Investigate uncertain matches before drawing conclusions. GPS alone cannot verify service, attendance or misconduct.">
      <div className="gps-nav" aria-label="GPS destinations" role="group">
        {[[0,'Overview'],[1,'Technician day'],[2,'Store visits'],[5,'Drive time'],[6,'Items to review']].map(([i,t])=>
          <span className="hint-action" key={i}><button aria-pressed={tab===i} onClick={()=>set({tab:i,filters:{...filters,...clean}})}>{t}</button>{gpsTabs[t] && <Hint title={t+" report"} topic={gpsTabs[t]}/>}</span>)}
        <Select label="More GPS reports" value={[3,4,7,8].includes(tab)?String(tab):''}
          options={[{value:'',label:'Choose a report'},...[3,4,7,8].map(i=>({value:String(i),label:tabs[i]}))]}
          onChange={v=>{if(v)set({tab:Number(v),filters})}} />
      </div>
    </TaskPanel>}
    {!periods && tab!==8 && <Panel title="Start with a Verizon Daily Report" subtitle="One upload can cover a day, a month or multiple months.">
      <ol className="gps-steps"><li>Choose a file and preview the stops.</li><li>Check suggested stores and confirm the import.</li><li>Choose a period and open a visit or report.</li></ol>
      <p>{config.located} stores have coordinates for matching. {config.missing_addresses} need street addresses.</p>
      {config.management?<Button onClick={()=>go(8)}>Review store addresses and import settings</Button>:<p>A manager can import the first report.</p>}
    </Panel>}
    {periods && tab!==8 && <div id="gps-options" className="panel gps-filters bi-detail" tabIndex={-1}>
      <div className="gps-flex"><h3>Show results for</h3><span>{active.length} active filters · {filters.start} – {filters.end}</span>
        <Button onClick={()=>{save([]);set({tab,filters:{profile,service:'PMT',start,end}})}}>Clear filters and show all dates</Button>
      </div>
      <GpsPeriod {...{base,onExpired,revision}} key={[filters.start,filters.end,profile,filters.vehicle].join('/')} profile={source} filters={filters}
        apply={range=>change({...range,...clean,timeline_kind:filters.timeline_kind,compare_start:'',compare_end:''})}/>
      <div className="gps-form">
        {areas.length>1 && <Select label="Area (changes workspace)" value={workspace} options={areas} onChange={switchArea}/>}
        {Object.keys(profiles).length>1 && <Select label="Comparable source profile" value={profile}
          options={Object.entries(profiles).map(([value,p])=>({value,label:p.timezone+' · Imports '+p.imports.join(', ')}))}
          onChange={v=>{const b=available(profiles[v],'');change({profile:v,start:b.start,end:b.end,vehicle:''})}}/>}
        {pick('employee_id','Technician',choices(Object.fromEntries(config.employees.filter(r=>onTeam(r)||selectedDriver(r))
          .map(r=>[r.id,driverLabel(config,r)+(r.active?'':' · Inactive')+(onTeam(r)?'':' · Visiting driver')])),'All technicians'))}
        {pick('team_id','Team',choices(config.teams,'All teams'),{employee_id:''})}
        {pick('vehicle','Vehicle',[{value:'',label:'All vehicles'},...source.vehicles])}
      </div>
      {guest && <p role="status">This driver is outside the current team roster. Only activity attributed to both selections is shown.
        Team vehicle coverage cannot establish individual coverage.</p>}
      <details open={tab===2||tab===4||!!filters.schedule||!!filters.compare_areas||!!filters.exclude_commute||filters.preference==='personal'}>
        <summary>More filters and schedule comparison<SectionHint title="More filters and schedule comparison"/></summary><div className="gps-form">
        <label>Store number<input placeholder="101, 102" type="search" value={filters.store||''} onChange={e=>change({store:e.target.value,compare_areas:false})}/></label>
        {pick('location_type','Location type',[{value:'',label:'All locations'},...config.categories.map(value=>({value,label:label(value)}))])}
        {pick('match_quality','Match quality',[{value:'',label:'All matches'},'Confirmed','Inferred','Ambiguous','Unmatched'])}
        {pick('duration_band','Duration in minutes',[{value:'',label:'Any duration'},'Under 15','15 to under 60','60 or more','Unknown'])}
        {pick('service','Comparison service',['PMT','BET','Calibration'],{schedule:'',evidence_filter:''})}
        {pick('schedule','Published schedule',choices(Object.fromEntries(config.schedules.filter(s=>s.service===filters.service)
          .map(s=>[s.id,s.name+' · #'+s.id+' · '+s.status])),'No comparison'),{evidence_filter:''})}
        {pick('preference','Review thresholds',[{value:'shared',label:'Shared management rules'},{value:'personal',label:'My analysis'}])}
        {config.management && modules['Manager tools'] && <label><input type="checkbox" checked={!!filters.compare_areas}
          onChange={e=>change(e.target.checked?{compare_areas:true,store:'',team_id:'',employee_id:'',vehicle:'',schedule:'',evidence_filter:''}:{compare_areas:false})}/>
          Compare all managed areas (clears local selections)</label>}
        <label><input type="checkbox" checked={!!filters.exclude_commute} onChange={e=>change({exclude_commute:e.target.checked})}/> Exclude identifiable home commutes</label>
      </div>
      </details><Compare key={[filters.compare_start,filters.compare_end].join("/")} filters={filters} change={change}/>
    </div>}
    {(periods||tab===8)&&<div className="gps-guide"><b>{tabs[tab]}</b> {guides[tab]}</div>}
    {detailFilters.some(k=>filters[k]) && <p>Visit filters narrow store summaries, visits, intervals and their downloads. Daily totals and coverage include all activity.
      {![1,2,3].includes(tab) && <Button onClick={()=>go(1)}>Show matching intervals</Button>}</p>}
    {[...detailFilters,'visit_kind','timeline_kind','assignment','evidence_filter','rule','status','severity','compare_start'].some(k=>filters[k]) && <div className="gps-flex">
      {[...detailFilters,'visit_kind','timeline_kind','assignment','evidence_filter','rule','status','severity','compare_start','compare_end'].filter(k=>filters[k]).map(k=><Button key={k}
        onClick={()=>change(k.startsWith('compare_')?{compare_start:'',compare_end:''}:{[k]:''})}>{label(k)} · {filters[k]} ×</Button>)}
    </div>}
    {stack.length>0 && <Button icon={ArrowLeft} onClick={back}>Back to {tabs[stack.at(-1).tab]}</Button>}
    {tab===2 && <div className="gps-form">
      {pick('visit_kind','Visit type',[{value:'',label:'All sessions'},{value:'arrivals',label:'Arrivals'},{value:'qualifying',label:'Qualifying arrivals'},{value:'returns',label:'Returns only'}])}
      {pick('assignment','Assignment',[{value:'',label:'All relationships'},'Own','Assigned team','Other technician','Unassigned','Unresolved'])}
    </div>}
    {tab===6 && <div className="gps-form">
      {pick('rule','Finding type',choices({...Object.fromEntries(Object.entries(config.rules).map(([k,r])=>[k,r.label])),
        driver:'Driver',vehicle:'Vehicle',duration:'Incomplete duration',location:'Location',source:'Source quality',schedule:'Schedule',assignment:'Assignment',no_activity:'No activity',overlap:'Overlapping activity'},'All findings'))}
      {pick('status','Review status',[{value:'',label:'Any status'},...config.statuses])}
      {pick('severity','Severity',[{value:'',label:'Any severity'},'Review suggested','Outside configured range'])}
    </div>}
    {tab===8?<GpsSettings identify={current.identify} {...{base,workspace,config,open,onExpired,revision}} onSaved={refresh}/>:
      periods?<Reports slot={slot} restore={current} key={JSON.stringify([tab,filters,modules])} {...{base,workspace,config,filters,tab,onExpired,refresh,revision,change,go,back}}/>:
      null}
  </div>
}
