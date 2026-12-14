import React,{useContext,useEffect,useState} from 'react'
import {ArrowLeft,ArrowRight,Upload} from 'lucide-react'
import {Button,Panel,Select} from './ui'
import {Availability} from './availability'
import {api,post,Pending,useResource} from './live'
import GeographicMap,{located} from './GeographicMap'
import {SectionActions,SectionCenter} from './SectionExports'
import GpsPeriod,{available} from './GpsPeriod'
import GpsSettings,{Facts,label,choices} from './GpsSettings'
import './gps.css'

const tabs=['Overview','Daily Activity','Store Visits','Other Stops','Schedule & Assignment Comparison','Mileage & Route Analysis','Review Flags & Exceptions','Reports & Exports','Imports & Settings']
const overview=['gps.overview','gps.history','periods','weekly','comparison','areas','gps.daily_activity','gps.repeat_visits','gps.review_flags','gps.coverage','calendar']
const sections=[overview,['gps.daily_activity','timeline','gps.start_finish','gps.concentration','gps.visit_details','gps.other_stops','gps.travel_store_time','gps.schedule_comparison','gps.review_flags','gps.missing_dates','by_subject'],
  ['gps.store_summary','store_subjects','gps.visit_details','gps.repeat_visits','gps.concentration','gps.short_visits','gps.other_assignments'],
  ['other_summary','gps.other_stops','gps.supply_stops'],['gps.schedule_comparison','gps.other_assignments'],
  ['gps.mileage','gps.travel_store_time','weekly','gps.history','timeline'],
  ['gps.review_flags','gps.management_notes','gps.missing_dates','gps.coverage','calendar'],[],[]]
const cards=[
  ['Coverage and workdays',{expected_days:1,observed_days:1,covered_days:6,review_days:6}],
  ['Visits',{unique_stores:2,visits:2,repeat_visits:2,other_stops:3}],
  ['Time and distance',{store_minutes:2,travel_minutes:5,travel_percent:5,idle_minutes:5,miles:5,miles_per_day:5,average_span_minutes:1}],
  ['Assignment and schedule',{assigned_stores:4,other_technician_stores:4,scheduled_stores:4,schedule_percent:4}],
]
const primary='date weekday start end number employee vehicle store_number location kind minutes miles idle_minutes travel_minutes store_minutes span_minutes travel_percent visits repeat_visits main_store concentration_percent assignment schedule status rule finding severity evidence coverage state'.split(' ')
const dayStats=['miles','travel_percent','store_minutes','concentration_percent','average_minutes','median_minutes','idle_minutes','schedule_percent','span_minutes','visits','assigned_visits','other_technician_visits','scheduled_visits','outside_schedule','repeat_visits','short_visits','supply_stops','review_days']
const colors={'Within configured range':'green','Review suggested':'orange','Outside configured range':'red','Insufficient data or not applicable':'gray'}
const show=(k,v)=>v==null||v===''?'Unavailable':typeof v==='boolean'?v?'Yes':'No':typeof v==='number'?v.toLocaleString(undefined,{maximumFractionDigits:2})+(k.endsWith('_percent')?'%':''):String(v)
const clean={session_id:'',event_id:'',sort:'',focus:''}

function MapPanel({points,route}){
  const all=points.map((row,i)=>({...row,id:i+1,latitude:row.lat,longitude:row.lon,store_number:row.store_number||row.location||'Stop'}))
  const stores=all.filter(located)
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
    <p>{route?'Arrows connect consecutive recorded stops for each vehicle and day. They do not trace a road route.':'Schedule evidence by store. Green indicates qualifying evidence, gray indicates other states.'}</p>
    <GeographicMap title={route?'Recorded stop order':'Scheduled stores'} stores={stores} routes={routes}
      routeColors={routes.map(()=> '#0b826b')} fitKey={JSON.stringify(stores.map(r=>[r.lat,r.lon]))}
      numberFor={r=>r.number||r.id} colorFor={r=>route||r.status==='Qualifying evidence'?'#087c62':'#566783'}
      describe={r=>[r.vehicle,r.start,r.end,r.minutes==null?'Duration unavailable':show('minutes',r.minutes)+' minutes',r.inbound_miles!=null?show('miles',r.inbound_miles)+' incoming miles':null,r.schedule,r.status]} />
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
  return <Report id="timeline" table={state.table} page={setPage} evidence {...{workspace,base,config,filters,go,change,refresh}}/>
}

function Report({id,table,config,filters,workspace,base,refresh,change,go,page,tab,evidence}){
  const {rows,total,limit}=table
  const [detail,set]=useState(null)
  const editorRef=React.useRef(null)
  const [editor,edit]=useState(null)
  useEffect(()=>{if(detail||editor)editorRef.current?.scrollIntoView({block:'center'})},[detail,editor])
  const key=id.slice(4)
  const title=evidence?'Events supporting this visit':config.titles[id]||config.extras[id]
  const cols=new Set(rows.flatMap(Object.keys))
  const fields=[...primary.filter(k=>cols.has(k)),...[...cols].filter(k=>!primary.includes(k))]
  const visits=['visit_details','other_stops','other_assignments','short_visits'].includes(key)
  function open(r){
    if(id==='comparison')return go(0,{employee_id:r.employee_id||'',vehicle:r.employee_id?filters.vehicle||'':r.vehicle||''})
    if(['weekly','gps.history','periods'].includes(id))return go(0,{start:r.start,end:r.end,compare_start:'',compare_end:''})
    if(id==='timeline'||visits)return set(r)
    if(r.store_number && id!=='store_subjects')return go(2,{store:r.store_number})
    if(id==='store_subjects')return go(2,{store:r.store_number,employee_id:r.employee_id||'',vehicle:r.vehicle||''})
    if(r.date && r.coverage!=='Outside coverage')return go(1,{start:r.date,end:r.date,employee_id:r.employee_id||filters.employee_id||'',vehicle:!r.employee_id&&r.vehicle?r.vehicle:filters.vehicle||''})
    set(r)
  }
  const parent=Object.keys(config.support).find(k=>config.support[k].includes(id))
  const exportable=!!config.titles[id]||parent
  const definition=config.definitions[parent||id]
  const chart=['gps.history','gps.daily_activity','weekly','comparison','gps.repeat_visits'].includes(id)
  return <Panel title={title} subtitle={total+' records'} action={exportable?<SectionActions workspace={workspace} id={parent||id} filters={parent?{...filters,variant:id}:filters} title={title}/>:null}>
    {definition && <details><summary>How this is calculated</summary><p>{definition}</p></details>}
    {table.points && <MapPanel points={table.points} route={id==='timeline'}/>}
    {chart && rows.length>0 && <Trend rows={rows} open={open} kind={id}/>}
    <div ref={editorRef}/>
    {editor && <Editor {...{base,filters,refresh}} review={id==='gps.review_flags'} row={editor} close={()=>edit(null)}/>}
    {detail && <div className="gps-editor"><h3>Supporting record</h3><Facts values={detail}/>
      {(visits||id==='timeline') && <SectionActions workspace={workspace} title="Selected activity"
        id={id==='timeline'?'gps.daily_activity':key==='other_stops'?id:'gps.visit_details'}
        filters={{...filters,...(id==='timeline'?{event_id:detail.event_id}:{session_id:detail.session_id})}}/>}
      <Button onClick={()=>set(null)}>Close detail</Button>
      {visits && <VisitEvidence key={detail.session_id} filters={{...filters,session_id:detail.session_id}}
        {...{workspace,base,config,go,change,refresh}}/>}</div>}
    {!total?<p>No applicable records for these filters.</p>:<>
      <div tabIndex="0" role="region" aria-label={title+' records'} className="gps-scroll">
        <table><thead><tr><th>Details</th>{fields.map(k=><th key={k}>{evidence?label(k):<button onClick={()=>change({sort:k,focus:id,descending:filters.sort!==k||!filters.descending})}>
          {label(k)} {filters.focus===id&&filters.sort===k?(filters.descending?'↓':'↑'):'↕'}</button>}</th>)}</tr></thead>
          <tbody>{rows.map((r,i)=><tr key={i}><td>
            <Button disabled={r.coverage==='Outside coverage'} onClick={()=>open(r)}>{id==='gps.history'?'Month':id==='weekly'?'Week':r.date&&!visits&&id!=='timeline'?'Day':'View'}</Button>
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

function Reports({workspace,base,config,filters,go,change,tab,revision,refresh,onExpired}){
  const [pages,paginate]=useState({})
  const [state,update]=useState({})
  const [retry,repeat]=useState(0)
  const ids=sections[tab].filter(id=>(config.titles[id]||config.extras[id])&&(id!=='periods'||filters.compare_start)&&(id!=='areas'||filters.compare_areas))
  const request=JSON.stringify({filters,tables:Object.fromEntries(ids.map(id=>[id,pages[id]||1]))})
  const version=request+':'+revision+':'+retry
  useEffect(()=>{
    const controller=new AbortController()
    api(base+'report',{method:'POST',headers:{'Content-Type':'application/json'},body:request,signal:controller.signal})
      .then(data=>{if(!controller.signal.aborted)update({version,data})})
      .catch(e=>{if(controller.signal.aborted)return;if(e.status===401)onExpired();else update({version,error:e.message})})
    return ()=>controller.abort()
  },[base,request,version,onExpired])
  if(version!==state.version)return <Pending/>
  if(state.error)return <><Pending error={state.error}/><Button onClick={()=>repeat(retry+1)}>Retry</Button></>
  const {data}=state
  const scoped={...filters,revision:data.revision}
  const visible=tab===7?config.titles:Object.fromEntries(ids.filter(k=>config.titles[k]).map(k=>[k,config.titles[k]]))
  const summary=data.tables['gps.overview']?.rows[0]
  return <>
    <div className="gps-warning"><strong>Data coverage</strong> · {data.warning}<small>{data.version}</small><Button onClick={()=>{refresh();repeat(retry+1)}}>Refresh report</Button></div>
    {summary && <div className="gps-cards">{cards.map(([title,metrics])=><section key={title}><h3>{title}</h3>
      {Object.entries(metrics).map(([k,target])=><button key={k} onClick={()=>go(target)}>
        {label(k)} <b>{show(k,summary[k])}</b><ArrowRight size={14}/></button>)}</section>)}</div>}
    {tab===7 && <Panel title="Individual reports" subtitle="All downloads use the selected calendar period and subject.">
      {Object.entries(config.titles).map(([id,title])=><div className="gps-download" key={id}><b>{title}</b><SectionActions {...{id,title,workspace}} filters={scoped}/></div>)}
    </Panel>}
    {ids.map(id=><Report key={id+':'+(pages[id]||1)} {...{workspace,base,config,go,change,tab,refresh,id}} filters={scoped}
      table={data.tables[id]} page={n=>paginate({...pages,[id]:n})}/>)}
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

export default function GpsActivity({workspace,name,onExpired}){
  const base='workspaces/'+workspace+'/gps/'
  const [revision,reload]=useState(0)
  const modules=useContext(Availability)
  const {data:config,error}=useResource(base+'options?rev='+revision,onExpired,true)
  const [current,set]=useState({tab:0,filters:{service:'PMT'}})
  const [stack,save]=useState([])
  const {tab}=current
  if(error||!config)return <Pending error={error}/>
  if(!config.ready)return <Panel title="GPS Activity & Store Visits"><p role="status">Setup required. An administrator must apply the GPS database migration for this workspace.</p></Panel>
  const profiles=config.profiles
  const profile=profiles[current.filters.profile]?current.filters.profile:Object.keys(profiles)[0]
  const source=profiles[profile]
  const {start,end}=source?available(source,''):{}
  const filters={...current.filters,profile,start:current.filters.start||start,end:current.filters.end||end}
  const open=r=>{
    const dates=[...r.dates,r.profile.from,r.profile.to].filter(Boolean).sort()
    save([]);set({tab:0,filters:{service:filters.service,profile:r.profile_id,start:dates[0],end:dates.at(-1)}})
  }
  function change(patch){set({tab,filters:{...filters,...patch}})}
  function go(target,patch={}){
    save(old=>[...old,{tab,filters}])
    const local=['employee_id','vehicle','store'].some(k=>patch[k])
    set({tab:target,filters:{...filters,...clean,...patch,...(local?{compare_areas:false}:{})}})
    window.scrollTo({top:0})
  }
  function refresh(action){
    reload(v=>v+1)
    if(action==='remove'){set({tab,filters:{service:'PMT'}});save([])}
    if(['personal','shared'].includes(action))change({preference:action})
  }
  const pick=(key,title,options,reset={})=><Select label={title} options={options} value={filters[key]||''}
    onChange={value=>change({...reset,...(['employee_id','team_id','vehicle','schedule'].includes(key)?{compare_areas:false}:{}),[key]:value})}/>
  const periods=source && filters.start && filters.end
  return <div className="gps">
    <div className="gps-title"><div><h1>GPS Activity &amp; Store Visits</h1><small>{name} · {tabs[tab]}</small></div>
      {config.management && tab!==8 && <Button icon={Upload} variant="primary" onClick={()=>go(8)}>Upload GPS Report</Button>}
    </div>
    {periods && <div className="panel gps-filters">
      <GpsPeriod {...{base,onExpired,revision}} key={[filters.start,filters.end,profile,filters.vehicle].join('/')} profile={source} filters={filters}
        apply={range=>change({...range,...clean,compare_start:'',compare_end:''})}/>
      <div className="gps-form">
        {Object.keys(profiles).length>1 && <Select label="Comparable source profile" value={profile}
          options={Object.entries(profiles).map(([value,p])=>({value,label:p.timezone+' · Imports '+p.imports.join(', ')}))}
          onChange={v=>{const b=available(profiles[v],'');change({profile:v,start:b.start,end:b.end,vehicle:''})}}/>}
        {pick('employee_id','Technician',choices(Object.fromEntries(config.employees.filter(r=>!filters.team_id||String(r.team_id)===filters.team_id)
          .map(r=>[r.id,r.name+(r.active?'':' · Inactive')])),'All technicians'))}
        {pick('team_id','Team',choices(config.teams,'All teams'),{employee_id:''})}
        {pick('vehicle','Vehicle',[{value:'',label:'All vehicles'},...source.vehicles])}
        {pick('service','Comparison service',['PMT','BET','Calibration'],{schedule:''})}
        {pick('schedule','Published schedule',choices(Object.fromEntries(config.schedules.filter(s=>s.service===filters.service)
          .map(s=>[s.id,s.name+' · #'+s.id+' · '+s.status])),'No comparison'))}
        {pick('preference','Review thresholds',[{value:'shared',label:'Shared management rules'},{value:'personal',label:'My analysis'}])}
        {config.management && modules['Manager tools'] && <label><input type="checkbox" checked={!!filters.compare_areas}
          onChange={e=>change(e.target.checked?{compare_areas:true,store:'',team_id:'',employee_id:'',vehicle:'',schedule:''}:{compare_areas:false})}/>
          Compare all managed areas (clears local selections)</label>}
        <label><input type="checkbox" checked={!!filters.exclude_commute} onChange={e=>change({exclude_commute:e.target.checked})}/> Exclude identifiable home commutes</label>
      </div>
      <Compare key={[filters.compare_start,filters.compare_end].join("/")} filters={filters} change={change}/>
    </div>}
    <div className="gps-nav" aria-label="GPS destinations" role="group">
      {tabs.map((t,i)=><button key={t} aria-pressed={tab===i} onClick={()=>set({tab:i,filters})}>{t}</button>)}
    </div>
    {['store','assignment','rule','status','severity','compare_start'].some(k=>filters[k]) && <div className="gps-flex">
      {['store','assignment','rule','status','severity','compare_start','compare_end'].filter(k=>filters[k]).map(k=><Button key={k}
        onClick={()=>change(k.startsWith('compare_')?{compare_start:'',compare_end:''}:{[k]:''})}>{label(k)} · {filters[k]} ×</Button>)}
    </div>}
    {stack.length>0 && <Button icon={ArrowLeft} onClick={()=>{set(stack.at(-1));save(stack.slice(0,-1))}}>Back to {tabs[stack.at(-1).tab]}</Button>}
    {tab===2 && <div className="gps-form">
      <label>Store number<input type="search" value={filters.store||''} onChange={e=>change({store:e.target.value,compare_areas:false})}/></label>
      {pick('assignment','Assignment',[{value:'',label:'All relationships'},'Own','Assigned team','Other technician','Unassigned','Unresolved'])}
    </div>}
    {tab===6 && <div className="gps-form">
      {pick('rule','Finding type',choices({...Object.fromEntries(Object.entries(config.rules).map(([k,r])=>[k,r.label])),
        driver:'Driver',vehicle:'Vehicle',duration:'Incomplete duration',location:'Location',source:'Source quality',schedule:'Schedule',assignment:'Assignment',no_activity:'No activity',overlap:'Overlapping activity'},'All findings'))}
      {pick('status','Review status',[{value:'',label:'Any status'},...config.statuses])}
      {pick('severity','Severity',[{value:'',label:'Any severity'},'Review suggested','Outside configured range'])}
    </div>}
    {tab===8?<GpsSettings {...{base,config,open,onExpired,revision}} onSaved={refresh}/>:
      periods?<Reports key={JSON.stringify([tab,filters,modules])} {...{base,workspace,config,filters,tab,onExpired,refresh,revision,change,go}}/>:
      <Panel title="No GPS imports"><p>{config.management?'Upload a Verizon Daily Report to review activity.':'A manager can import the first report for this workspace.'}</p></Panel>}
  </div>
}
