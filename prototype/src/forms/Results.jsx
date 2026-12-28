import React,{useEffect,useState} from 'react'
import {ArrowLeft,ChevronRight,FileSpreadsheet,FileText,MapPinned,SlidersHorizontal} from 'lucide-react'
import GeographicMap from '../GeographicMap'
import './results.css'

const dimensions={asm:'ASM',rsm:'RSM',director:'Director',team:'Team',service:'Service',state:'State',period:'Period',store:'Store',respondent:'Respondent'}
const statuses={submitted:'Submitted',outstanding:'Outstanding',overdue:'Overdue',draft:'Drafts',review:'For review',failed:'Failed',pending:'Pending grade',assigned:'Assigned',completed:'Completed',graded:'Graded'}
const shortDate=iso=>iso && new Date(iso).toLocaleDateString()
const fmt=n=>n==null?'—':n.toLocaleString()
function Description({r}){
  return <div className="far-description"><strong>{[r.store && 'Store '+r.store,r.person].filter(Boolean).join(' · ')}</strong>
    <small>{['V'+r.version,r.period,r.date?shortDate(r.date):r.due?'Due '+r.due:null,r.attempt?'Attempt '+r.attempt:null].filter(Boolean).join(' · ')}</small>
    <span>{[r.status,r.overdue&&'Overdue',r.pending?'Pending grade':r.flag?'Review':null,
      r.score!=null?r.score+'% · '+(r.failed?'Failed':'Passed'):null].filter(Boolean).join(' · ')}</span>
  </div>
}

function Field({f,portal}){
  return <div className="far-answer"><strong>{f.flag?'⚑ ':''}{f.label}</strong>
    <div>{f.value!==''?String(f.value):!f.files.length?'Unanswered':''}</div>
    {f.note&&<small>Note · {f.note}</small>}
    {f.files.map(a=><div key={a.id}><a href={'/api/forms/'+(portal?'portal-':'')+'file/'+encodeURIComponent(a.id)} download>{a.name}</a> {a.note}</div>)}
    {f.items.map((group,i)=><details key={group.id} open><summary>Item {i+1}</summary>
      {group.fields.map(field=><Field key={field.id} f={field} portal={portal}/>)}</details>)}
  </div>
}

function Detail({record,save,portal,busy}){
  const [grades,setGrades]=useState(record.grades)
  const manual=record.fields.filter(f=>f.points>0)
  return <form className="far-panel" onSubmit={e=>{e.preventDefault();save(grades)}}>
    <h3>{record.title}</h3>
    <Description r={record}/>
    {record.identity&&<div>Self-reported · {record.identity}</div>}
    <small>{Object.keys(dimensions).slice(0,6).map(k=>record[k]).filter(Boolean).join(' · ')}</small>
    {record.available>0&&<b>{record.pending?'Grading in progress':record.earned+' / '+record.available+' points'}</b>}
    {record.fields.map(f=><section key={f.id}>
      <Field f={f} portal={portal}/>
      {f.points>0&&<label>Points out of {f.points}
        <input type="number" min="0" max={f.points} step="any" required value={grades[f.id]??''}
          onChange={e=>setGrades({...grades,[f.id]:e.target.value===''?'':Number(e.target.value)})}/>
      </label>}
    </section>)}
    {!!manual.length&&<button disabled={busy} className="primary">Save grades</button>}
  </form>
}

function Places({data,open}){
  const [picked,set]=useState(null)
  const marker=data.points.find(p=>p.id===picked)
  return !data.points.length?<p>No matching assigned stores with coordinates.</p>:<div className="far-panel">
    <small>{data.truncated?'First 20,000 matches. Narrow the filters. ':''}Green · Submitted　 Blue · Open　 Orange · Overdue　 Purple · For review</small>
    <GeographicMap stores={data.points} title="Form results" fitKey={data.points.length} clusterStores
      selected={picked==null?[]:[picked]} onStore={set} selectOnMarker stopPopup
      colorFor={p=>p.flag?'#8031aa':p.submitted?'#00785b':p.overdue?'#c34d04':'#2168bf'}
      describe={p=>[p.person,p.submitted?'Submitted':p.overdue?'Overdue':'Outstanding']}/>
    {marker&&<div className="far-actions">Store {marker.store_number} · {marker.person}
      {marker.response&&<button onClick={()=>open(marker.response)}>View submission</button>}</div>}
  </div>
}

function Filters({params:p,set}){
  return <details className="far-panel"><summary><SlidersHorizontal size={16}/> Refine results</summary>
    <form key={JSON.stringify(p)} onSubmit={e=>{
      e.preventDefault()
      set({...p,...Object.fromEntries(new FormData(e.target)),page:0})
    }}>
      <div className="far-filters">{Object.entries({from:'Submitted from (UTC)',to:'Through (UTC)',min:'Minimum %',max:'Maximum %',...dimensions}).map(([k,v])=>
        <label key={k}>{v}<input name={k} type={['from','to'].includes(k)?'date':['min','max'].includes(k)?'number':'text'} defaultValue={p[k]||''}/></label>)}</div>
      <button className="primary">Apply filters</button>
    </form>
  </details>
}

function Rollup({params:p,data,set,drill}){
  const group=p.group||'asm'
  return <div className="far-panel">
    <div className="far-actions"><h3>Completion by</h3>
      <select aria-label="Group results" value={group} onChange={e=>set({...p,group:e.target.value})}>
        {Object.entries(dimensions).map(([k,label])=><option key={k} value={k}>{label}</option>)}</select></div>
    {!data.groups.length&&<p>No assignments grouped by {dimensions[group]}.</p>}
    {data.groups.length>500&&<small>First 500 groups. Narrow the filters to see more.</small>}
    {data.groups.slice(0,500).map(g=><button key={g.label} className="far-row" onClick={()=>drill({[group]:g.label})}>
      <div>{g.label}<small>{g.completed} / {g.assigned} completed · {g.overdue} overdue · {g.submissions} submitted</small></div>
      <b>{g.completion!=null?g.completion+'%':'—'}</b></button>)}
  </div>
}

export default function Results({form,request}){
  const [p,set]=useState({}), [data,show]=useState(null), [error,fail]=useState(''), [busy,wait]=useState(false)
  const [view,change]=useState('Summary'),[id,open]=useState(''),[previous,remember]=useState(null)
  const individual=form.rights.includes('review'), canExport=form.rights.includes('export')
  const map=view==='Map', params=id?{id}:p
  const refresh=()=>set({...p})
  useEffect(()=>{
    let active=true
    show(null);fail('')
    request('results',id?{id}:map?{...p,map:1}:{...p,panel:view}).then(r=>{if(active)show(r)}).catch(e=>{if(active)fail(e.message)})
    return ()=>{active=false}
  },[form.id,p,id,view])
  async function run(action,body){
    wait(true);fail('')
    try{
      await request(action,body)
      if(action==='grade')refresh()
    }catch(e){fail(e.message)}finally{wait(false)}
  }
  const reset=()=>{remember(null);change('Summary');open('');set({})}
  const drill=filter=>{
    remember([p,view])
    set({...p,...filter,page:0});change('Records')
  }
  const t=data?.totals,page=Number(p.page||0)
  const filters=Object.keys(p).filter(k=>p[k]&& !['page','group','question'].includes(k))
  return <div className="far">
    <div className="far-actions">
      {id?<button onClick={()=>open('')}><ArrowLeft size={16}/> Results</button>:previous&&
        <button onClick={()=>{set(previous[0]);change(previous[1]);remember(null)}}><ArrowLeft size={16}/> Back</button>}
      {!id&&<h3>Results & analytics</h3>}
      {canExport&&['xlsx','pdf'].map(ext=><button disabled={busy} key={ext} onClick={()=>run('results',{...params,export:ext})}>
        {ext==='xlsx'?<><FileSpreadsheet size={17}/> Excel</>:<><FileText size={17}/> PDF</>}</button>)}
    </div>
    {!id&&<><div className="far-actions">
      {individual&&['Summary','Records','Groups','Map'].map(k=><button key={k} aria-pressed={view===k} onClick={()=>change(k)}>
        {k==='Map'&&<MapPinned size={16}/>}{k}</button>)}
      {individual&&<select aria-label="Response status" value={p.status||''} onChange={e=>set({...p,status:e.target.value,page:0})}>
        <option value="">All statuses</option>{Object.entries(statuses).map(([k,label])=><option value={k} key={k}>{label}</option>)}</select>}
      {!!data?.versions?.length&&<select aria-label="Version" value={p.version||''} onChange={e=>set({...p,version:e.target.value,page:0,question:'',choice:''})}>
        <option value="">All versions</option>{data.versions.map(v=><option value={v} key={v}>Version {v}</option>)}</select>}
      {!!filters.length&&<button onClick={reset}>Clear filters ({filters.length})</button>}
    </div>
    {p.choice&&<b>Matching responses to the selected answer</b>}
    {individual&&<Filters params={p} set={set}/>}</>}
    {error&&<div role="alert">{error} <button onClick={refresh}>Refresh</button></div>}
    {!data&&!error&&<p role="status">Loading results…</p>}
    {id&&data?.fields&&<Detail record={data} portal={form.portal} busy={busy} save={grades=>run('grade',{id,revision:data.revision,grades})}/>}
    {map&&!id&&data?.points&&<Places data={data} open={open}/>}
    {t&&data.groups&&!id&&view==='Groups'&&<Rollup params={p} data={data} set={set} drill={drill}/>}
    {t&&t.submissions!=null&&!id&&view==='Summary'&&<>
      <div className="far-stats">
        {[['submitted',t.submissions],['outstanding',t.outstanding],['overdue',t.overdue],['draft',t.drafts],['review',t.review],['pending',t.pending],['failed',t.failed],['graded',t.average==null?null:t.average+'%']]
          .map(([k,v])=>v!=null&&(v!==0||['submitted','review','draft'].includes(k)||t.assigned&&['overdue','outstanding'].includes(k))&&
            <button key={k} disabled={!individual} onClick={()=>drill({status:k})}><strong>{fmt(v)}</strong>{k==='graded'?'Mean score':statuses[k]}</button>)}
      </div>
      {t.assigned>0&&<div className="far-panel"><h3>{t.completion}% complete</h3>
        <div className="far-track"><div style={{width:t.completion+'%'}}/></div>
        <span>{fmt(t.completed)} of {fmt(t.assigned)} matching responsibilities · {fmt(t.people)} people · {fmt(t.locations)} stores</span>
      </div>}
      <small>Submissions include repeat attempts. {t.respondents} distinct signed-in accounts · {t.submitted_stores} stores with submissions. Unassigned responses do not count toward completion.</small>
      {!t.records&&<p>There are no matching responses or assignments yet.</p>}
      {data.trend.length>1&&<details className="far-panel"><summary>Submissions by month · UTC</summary>
        {data.trend.map(v=><div key={v.month} className="far-actions">{v.month} <b>{v.submissions}</b>
          <div className="far-track"><div style={{width:100*v.submissions/Math.max(...data.trend.map(t=>t.submissions))+'%'}}/></div></div>)}</details>}
      <div className="far-charts">{data.charts.map((chart,i)=><div key={i} className="far-panel">
        <small>Version {chart.version} · {chart.answered} answered of {chart.applicable} applicable</small>
        <h3>{chart.label}</h3>
        {chart.mean!=null&&<b>{fmt(chart.mean)} average · {fmt(chart.total)} total</b>}
        {chart.options.map(o=><button className="far-bar" key={o.label} disabled={!individual||!o.count}
          onClick={()=>drill({question:chart.key,choice:o.id,version:chart.version,status:'submitted'})}>
          <span>{o.label}</span><b>{o.count}</b><div className="far-track"><div style={{width:(100*o.count/chart.applicable)+'%'}}/></div></button>)}
      </div>)}</div>
    </>}
    {t&&!id&&view==='Records'&&<div className="far-panel">
      <h3>{fmt(t.records)} matching records</h3>
      {data.rows.map((r,i)=><button key={i} className="far-row" disabled={!r.id} onClick={()=>open(r.id)}>
        <Description r={r}/>{r.id&&<ChevronRight size={18}/>}</button>)}
      <div className="far-actions">
        {page>0&&<button onClick={()=>set({...p,page:page-1})}>Previous</button>}
        {t.records>data.pageSize&&<span>Page {page+1}</span>}
        {(page+1)*data.pageSize<t.records&&<button onClick={()=>set({...p,page:page+1})}>Next</button>}
      </div>
    </div>}
  </div>
}
