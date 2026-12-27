import {dailyTasks} from './navigation'
import React, {useContext,useState,useEffect} from 'react'
import {ChevronDown, ChevronUp, Navigation, Route, SlidersHorizontal} from 'lucide-react'
import {Daily} from './everyday'
import {Button, Panel} from './ui'
import {label} from './availability'
import {useResource} from './live'
import {localNow, title, address} from './visitLookup'

const sections={
  day:'My visits',attention:'Needs attention',setup:'Workspace shortcuts',numbers:'Workspace totals',coverage:'Coverage',
  details:'Daily work and activity',weather:'Weather',progress:'PMT progress and readiness',
  equipment:'Equipment',charts:'Charts'
}

export function DayRoute({workspace,onExpired}) {
  const {navigate}=useContext(Daily)
  const [refresh,update]=useState(0)
  useEffect(()=>{
    const refresh=()=>{if(!document.hidden)update(n=>n+1)}
    const timer=setInterval(refresh,90000)
    window.addEventListener('focus',refresh)
    return ()=>{clearInterval(timer);window.removeEventListener('focus',refresh)}
  },[])
  const day=localNow().day
  const {data,error}=useResource('workspaces/'+workspace+'/site-visits/brief?day='+day+'&rev='+refresh,onExpired,true)
  if(data?.available===false)return <section className="panel daily-route">
    <p>Personal visits require a workspace upgrade. Annual planning is available.</p>
    <Button onClick={()=>navigate('Site Visits')}>Open annual visits</Button>
  </section>
  const next=data?.next
  const open=view=>navigate('Site Visits','',{view,day,id:view==='today'?next?.id:undefined})
  return <section className="panel daily-route">
    <div className="day-text">
      <h2>My visits <small>{new Date().toLocaleDateString(undefined,{weekday:'short',month:'short',day:'numeric'})}</small></h2>
      {next && <><b>Next · {title(next.stop)}</b><p>{address(next.stop)}</p></>}
      {error?<p role="status">Couldn’t refresh personal visits. Open Site Visits to check.</p>:
        data && <p>{data.planned || next ? data.visited+' of '+data.planned+' stores visited · '+data.remaining+' stops left':'No personal route today'}
          {data.recorded>data.visited?' · '+(data.recorded-data.visited)+' other visits':''}</p>}
    </div>
    <div className="daily-actions">
      {next && <a className="button primary" target="_blank" rel="noreferrer"
        href={'https://www.google.com/maps/dir/?api=1&destination='+encodeURIComponent(next.stop.latitude+','+next.stop.longitude)}>
        <Navigation size={16}/>Navigate</a>}
      <Button variant={next?'secondary':'primary'} icon={Route} onClick={()=>open(next?'today':'planner')}>{next?'Resume route':'Plan my route'}</Button>
      <Button onClick={()=>open('quick')}>Record visit</Button>
      {!next && <Button onClick={()=>open('today')}>Today’s visits</Button>}
    </div>
  </section>
}

export function Attention({data,setCard}) {
  const {navigate}=useContext(Daily)
  const issues=[
    [data.overdue_followups,'Overdue follow-ups',()=>navigate('Follow-Ups','',{filters:{overdue:'true'}})],
    [data.needs_rescheduled,'Reschedule work',()=>setCard('needs_rescheduled')],
    [data.active_off_today,'Out today',()=>setCard('active_off_today')],
    ...(data.coverage||[]).map(r=>[r.stores-r.assigned,r.service+' unassigned',()=>navigate('Areas & Maps','',{layer:r.layer})]),
    [data.deferred_available,'Available deferred orders',()=>navigate('Deferred Work Orders','',{view:'available'})],
  ].filter(([count])=>count>0)
  if(!issues.length)return null
  return <section className="panel day-attention"><h2>Needs attention</h2>
    <div className="daily-actions">{issues.map(([count,name,open])=>
      <button className="issue-action" key={name} onClick={open}><b>{count}</b>{name}</button>)}</div>
  </section>
}

export function DashboardLayout({items}) {
  const {prefs,pages,save,favorites,navigate}=useContext(Daily)
  const tasks=dailyTasks(pages)
  const pinned=tasks.filter(task=>Array.isArray(prefs.tasks) && prefs.tasks.includes(task.title))
  const [edit,setEdit]=useState(false)
  const keys=Object.keys(sections).filter(id=>items[id])
  const order=[...new Set([...(Array.isArray(prefs.order)?prefs.order:[]),...keys])].filter(id=>keys.includes(id))
  const hidden=Array.isArray(prefs.hidden)?prefs.hidden:[]
  const toggle=(list,id)=>list.includes(id)?list.filter(x=>x!==id):[...list,id]
  function move(i,by){
    const updated=[...order]
    updated.splice(i+by,0,...updated.splice(i,1))
    save({order:updated})
  }
  return <>
    <div className="daily-actions customize-day">
      {pinned.map(t=><Button key={t.title} onClick={()=>navigate(t.page,'',t.open())}>{t.title}</Button>)}
      <Button icon={SlidersHorizontal} aria-expanded={edit} onClick={()=>setEdit(!edit)}>{edit?'Done customizing':'Customize dashboard'}</Button>
    </div>
    {edit && <Panel title="My dashboard" subtitle="Saved on this device for your account and the selected workspace.">
      <div className="daily-settings">
        <div><h3>Show and arrange sections</h3>
          {order.map((key,i)=><div className="daily-choice" key={key}>
            <label><input type="checkbox" checked={!hidden.includes(key)} onChange={()=>save({hidden:toggle(hidden,key)})}/>{sections[key]}</label>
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
        <div className="daily-actions">{favorites.map(p=><Button key={p} onClick={()=>save({favorites:toggle(favorites,p)})}>Remove {label(p)}</Button>)}</div>
        <label>Pin a task<select aria-label="Pin a task" value="" onChange={e=>e.target.value && save({tasks:[...pinned.map(t=>t.title),e.target.value]})}>
          <option value="">Choose a task…</option>
          {tasks.filter(t=>!pinned.includes(t)).map(t=><option key={t.title}>{t.title}</option>)}
        </select></label>
        <div className="daily-actions">{pinned.map(t=><Button key={t.title} onClick={()=>save({tasks:pinned.filter(p=>p!==t).map(p=>p.title)})}>Remove {t.title}</Button>)}</div>
        <Button onClick={()=>save({order:[],hidden:[],favorites:[],tasks:[],home:'dashboard'})}>Reset dashboard</Button></div>
      </div>
    </Panel>}
    {order.map(key=>!hidden.includes(key) && <React.Fragment key={key}>{items[key]}</React.Fragment>)}
  </>
}
