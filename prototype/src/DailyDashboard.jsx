import {PreferenceOwner,MapWorkspace} from './preferences'
import {reportChoices,reportFilters,reportKey} from './reportChoices'
import {dailyTasks} from './navigation'
import React, {useContext,useState,useEffect} from 'react'
import {ChevronDown, ChevronUp, Navigation, Route, SlidersHorizontal} from 'lucide-react'
import {Daily} from './everyday'
import {Button, Panel} from './ui'
import {label,useEnabled} from './availability'
import {post,useResource} from './live'
import {useDraftGuard} from './draftGuard'
import {localNow, title, address} from './visitLookup'

const sections={
  day:'My visits',attention:'Needs attention',setup:'Workspace shortcuts',numbers:'Workspace totals',coverage:'Coverage',
  details:'Daily work and activity',weather:'Weather',progress:'PMT progress and readiness',
  equipment:'Equipment',charts:'Charts'
}

export function useFieldMode() {
  const {prefs,save}=useContext(Daily)
  const enabled=useEnabled()
  const [phone,setPhone]=useState(()=>window.matchMedia('(max-width:760px)').matches)
  useEffect(()=>{
    const query=window.matchMedia('(max-width:760px)')
    const change=()=>setPhone(query.matches)
    query.addEventListener('change',change)
    return ()=>query.removeEventListener('change',change)
  },[])
  const key=phone?'fieldPhone':'fieldDesktop'
  return {field:enabled('Site Visits') && !!prefs[key],toggle:()=>save({[key]:!prefs[key]})}
}

export function FieldHome({workspace,onExpired,exit}) {
  const {navigate}=useContext(Daily)
  const enabled=useEnabled()
  return <div className="field-home">
    <div className="daily-actions"><h1>Field Mode</h1><Button onClick={exit}>Exit Field Mode</Button></div>
    <DayRoute {...{workspace,onExpired}} field/>
    <div className="daily-actions">
      <Button onClick={()=>navigate('Site Visits','',{view:'saved'})}>Saved routes</Button>
      {enabled('Stores') && <Button onClick={()=>navigate('Stores')}>Find a store</Button>}
      {enabled('View Schedule') && <Button onClick={()=>navigate('View Schedule','',{today:true})}>Today’s schedule</Button>}
      {enabled('Call-Off & PTO') && <Button onClick={()=>navigate('Call-Off & PTO','',{view:'add'})}>Record absence</Button>}
    </div>
  </div>
}

export function DayRoute({workspace,onExpired,field=false}) {
  const {navigate}=useContext(Daily)
  const [busy,wait]=useState(false)
  const [message,tell]=useState(null)
  useDraftGuard(()=>busy)
  const [refresh,update]=useState(0)
  useEffect(()=>{
    const refresh=()=>{if(!document.hidden)update(n=>n+1)}
    const timer=setInterval(refresh,90000)
    window.addEventListener('focus',refresh)
    return ()=>{clearInterval(timer);window.removeEventListener('focus',refresh)}
  },[])
  const day=localNow().day
  const base='workspaces/'+workspace+'/site-visits'
  const {data,error,pending}=useResource(base+'/brief?day='+day+'&rev='+refresh,onExpired,true)
  if(data?.available===false)return <section className="panel daily-route">
    <p>Personal visits require a workspace upgrade. Annual planning is available.</p>
    <Button onClick={()=>navigate('Site Visits')}>Open annual visits</Button>
  </section>
  const next=data?.next
  const open=(view,details=false)=>navigate('Site Visits','',{view,day,id:view==='today'?next?.id:undefined,
    details:details?next?.stop.store_id:null})
  async function record(){
    if(busy || pending || !next || error)return
    if(localNow().day!==day){update(n=>n+1);return}
    wait(true);tell(null)
    try {
      const {store_id,store_number}=next.stop
      await post(base+'/record',{store_id,store_number,route_id:next.id,version:next.version,index:next.index,
        request_id:crypto.randomUUID(),...localNow()})
      tell({text:(store_id?'Visit recorded · ':'Reached · ')+title(next.stop)})
    } catch(e) {
      if(e.status===401)onExpired()
      else tell({failed:true,text:e.message+' Check Today’s Visits before trying again.'})
    } finally {update(n=>n+1);wait(false)}
  }
  return <section className="panel daily-route">
    <div className="day-text">
      <h2>My visits <small>{new Date().toLocaleDateString(undefined,{weekday:'short',month:'short',day:'numeric'})}</small></h2>
      {message && <p role={message.failed?'alert':'status'}>{message.text}</p>}
      {next && <><small>{next.name}</small><b>Next · {title(next.stop)}</b><p>{address(next.stop)}</p></>}
      {error?<p role="status">Couldn’t refresh personal visits. Open Site Visits to check.</p>:
        data && <p>{data.planned || next ? data.visited+' of '+data.planned+' stores visited · '+data.remaining+' stops left':'No personal route today'}
          {data.recorded>data.visited?' · '+(data.recorded-data.visited)+' other visits':''}</p>}
    </div>
    <div className="daily-actions">
      {next && <a className="button primary" target="_blank" rel="noreferrer"
        href={'https://www.google.com/maps/dir/?api=1&destination='+encodeURIComponent(next.stop.latitude+','+next.stop.longitude)}>
        <Navigation size={16}/>Navigate</a>}
      {field && next && <>
        <Button disabled={busy||pending||!!error} onClick={record}>{busy?'Saving…':next.stop.store_id?'Mark visited':'Reached'}</Button>
        {next.stop.store_id && <Button disabled={busy} onClick={()=>open('today',true)}>Visit details</Button>}
      </>}
      <Button variant={next?'secondary':'primary'} icon={Route} onClick={()=>open(next?'today':'planner')}>{next?'Resume route':'Plan my route'}</Button>
      <Button onClick={()=>open('quick')}>Record visit</Button>
      {!next && <Button onClick={()=>open('today')}>Today’s visits</Button>}
      {data?.recent && <Button onClick={()=>navigate('Site Visits','',{view:'saved',...data.recent})}>
        Resume unfinished · {data.recent.day}</Button>}
    </div>
  </section>
}

export function Attention({data,setCard}) {
  const {navigate,prefs,save}=useContext(Daily)
  const checked=React.useMemo(()=>new Date().toLocaleTimeString(undefined,{hour:'numeric',minute:'2-digit'}),[data])
  const enabled=useEnabled()
  const [filter,choose]=useState('all')
  const [clock,tick]=useState(Date.now)
  useEffect(()=>{
    const timer=setInterval(()=>tick(Date.now()),60000)
    return ()=>clearInterval(timer)
  },[])
  const day=localNow().day
  const status=prefs.review?.day===day?prefs.review.rows:{}
  const issues=[
    [data.overdue_followups,'Overdue follow-ups',()=>navigate('Follow-Ups','',{filters:{overdue:'true'}})],
    [data.needs_rescheduled,'Reschedule work',()=>setCard('needs_rescheduled')],
    [data.active_off_today,'Out today',()=>setCard('active_off_today')],
    ...(data.coverage||[]).map(r=>[r.stores-r.assigned,r.service+' unassigned',()=>navigate('Areas & Maps','',{layer:r.layer})]),
    [data.deferred_available,'Available deferred orders',()=>navigate('Deferred Work Orders','',{view:'available'})],
  ].filter(([count])=>count>0)
  if(!issues.length)return null
  const items=issues.map(([count,name,open])=>{
    const id=name+'-'+count
    const record=status?.[id]
    const state=record?.until>clock?'Later':record?.seen?'Reviewed':'Open'
    return {name,count,open,id,state,urgent:['Overdue follow-ups','Reschedule work','Out today'].includes(name)}
  })
  function mark(id,value) {
    save({review:{day,rows:{...status,[id]:value}}})
    tick(Date.now())
  }
  const pending=items.filter(row=>row.state==='Open')
  const shown=filter==='review'?items.filter(r=>r.state!=='Open'):pending.filter(row=>filter==='all'||row.urgent)
  return <section className="panel day-attention">
    <div className="daily-actions"><h2>Needs attention</h2><small>Checked {checked}</small>
      <select aria-label="Attention filter" value={filter} onChange={e=>choose(e.target.value)}>
        <option value="all">Open ({pending.length})</option><option value="urgent">Overdue, rescheduling and absences</option>
        <option value="review">Later or reviewed ({items.length-pending.length})</option>
      </select></div>
    <div className="daily-actions">
      {shown.map(({count,name,open,state,id})=><button className="issue-action" key={id} onClick={open}>
        <b>{count}</b>{name}{state!=='Open'?' · '+state:''}</button>)}
      {!shown.length && <small>No items in this view.</small>}
    </div>
    <details className="manage-attention"><summary>Manage reminders</summary>
      <p>Changes apply to your dashboard for today. The work stays open. A changed count will appear again.</p>
      {items.map(({name,id,state})=><div key={id} className="daily-actions">
        <strong>{name}</strong>
        {state==='Open'?<>
          <Button onClick={()=>mark(id,{until:Date.now()+3600000})}>Remind in 1 hour</Button>
          <Button onClick={()=>mark(id,{seen:true})}>Reviewed today</Button></>:
          <Button onClick={()=>mark(id,null)}>Show again</Button>}
        {enabled('Follow-Ups') && <Button onClick={()=>navigate('Follow-Ups','',{view:'add',focus:{issue_title:name}})}>Create follow-up</Button>}
      </div>)}
    </details>
  </section>
}

export function DashboardLayout({items,toggle}) {
  const {prefs,pages,save,favorites,navigate}=useContext(Daily)
  const owner=useContext(PreferenceOwner)
  const {workspace}=useContext(MapWorkspace)
  const report=pages.includes('Report generation') && prefs.quickReport &&
    reportChoices(owner,reportKey(workspace)).find(r=>r.name===prefs.quickReport)
  const tasks=dailyTasks(pages)
  const pinned=tasks.filter(task=>Array.isArray(prefs.tasks) && prefs.tasks.includes(task.title))
  const [edit,setEdit]=useState(false)
  const keys=Object.keys(sections).filter(id=>items[id])
  const order=[...new Set([...(Array.isArray(prefs.order)?prefs.order:[]),...keys])].filter(id=>keys.includes(id))
  const hidden=Array.isArray(prefs.hidden)?prefs.hidden:[]
  const toggleItem=(list,id)=>list.includes(id)?list.filter(x=>x!==id):[...list,id]
  function move(i,by){
    const updated=[...order]
    updated.splice(i+by,0,...updated.splice(i,1))
    save({order:updated})
  }
  return <>
    <div className="daily-actions customize-day">
      {report && <Button onClick={()=>navigate('Report generation','',{filters:reportFilters(report.settings)})}>
        Report · {report.name}</Button>}
      {pinned.map(t=><Button key={t.title} onClick={()=>navigate(t.page,'',t.open())}>{t.title}</Button>)}
      {items.day && <Button onClick={toggle}>Field Mode</Button>}
      <Button icon={SlidersHorizontal} aria-expanded={edit} onClick={()=>setEdit(!edit)}>{edit?'Done customizing':'Customize dashboard'}</Button>
    </div>
    {edit && <Panel title="My dashboard" subtitle="Saved on this device for your account and the selected workspace.">
      <div className="daily-settings">
        <div><h3>Show and arrange sections</h3>
          {order.map((key,i)=><div className="daily-choice" key={key}>
            <label><input type="checkbox" checked={!hidden.includes(key)} onChange={()=>save({hidden:toggleItem(hidden,key)})}/>{sections[key]}</label>
            {[-1,1].map(by=><button key={by} className="icon-button" disabled={!order[i+by]} onClick={()=>move(i,by)}
              aria-label={'Move '+sections[key]+(by<0?' up':' down')}>{by<0?<ChevronUp/>:<ChevronDown/>}</button>)}
          </div>)}
        </div>
        <div><label>Open on sign-in<select aria-label="Open on sign-in" value={pages.includes(prefs.home)?prefs.home:'dashboard'} onChange={e=>save({home:e.target.value})}>
          {pages.map(page=><option key={page} value={page}>{label(page)}</option>)}
        </select></label>
        <label>Pin a favorite<select aria-label="Pin a favorite" value="" onChange={e=>e.target.value && save({favorites:[...favorites,e.target.value]})}>
          <option value="">Choose a page…</option>
          {pages.filter(p=>!favorites.includes(p)).map(p=><option key={p} value={p}>{label(p)}</option>)}
        </select></label>
        <div className="daily-actions">{favorites.map(p=><Button key={p} onClick={()=>save({favorites:toggleItem(favorites,p)})}>Remove {label(p)}</Button>)}</div>
        <label>Pin a task<select aria-label="Pin a task" value="" onChange={e=>e.target.value && save({tasks:[...pinned.map(t=>t.title),e.target.value]})}>
          <option value="">Choose a task…</option>
          {tasks.filter(t=>!pinned.includes(t)).map(t=><option key={t.title}>{t.title}</option>)}
        </select></label>
        <div className="daily-actions">{pinned.map(t=><Button key={t.title} onClick={()=>save({tasks:pinned.filter(p=>p!==t).map(p=>p.title)})}>Remove {t.title}</Button>)}</div>
        <Button onClick={()=>save({order:[],hidden:[],favorites:[],tasks:[],quickReport:'',home:'dashboard'})}>Reset dashboard</Button></div>
      </div>
    </Panel>}
    {order.map(key=>!hidden.includes(key) && <React.Fragment key={key}>{items[key]}</React.Fragment>)}
  </>
}
