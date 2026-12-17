import React, {useState} from 'react'
import {Activity, BarChart3, CalendarDays, ChevronDown, CircleHelp, CloudSun, Compass, FileBarChart, LayoutDashboard, Map, Search, Shield, Store, Users} from 'lucide-react'
import {label} from './availability'
import {preference, remember} from './preferences'

const pmt = 'PMT Monthly Scheduler'
const sections = ['Published schedules','Schedule reconciliation','Carryover & Backlog']
const groups = [
  {key:'Workspace', links:[['dashboard',LayoutDashboard],['Getting Started',Compass]]},
  {key:'Field operations', name:'Set Up & Maintain', links:[['Stores',Store],['Employees',Users],['Areas & Maps',Map]]},
  {key:'Planning', name:'Schedule Planning', links:[[pmt,CalendarDays],['BET Scheduler',CalendarDays],['Calibration',CalendarDays],['View Schedule',CalendarDays]]},
  {key:'Daily', name:'Daily Operations', links:[['Call-Off & PTO',CalendarDays],['Weather',CloudSun],['Brand Enhancement',Activity]]},
  {key:'Analytics', name:'Reports & Analytics', links:[['equipment',BarChart3],['Work Order Analytics',Activity],['GPS Activity & Store Visits',Map],['Report generation',FileBarChart]]},
  {key:'Tools', name:'Additional Tools', links:[['Site Visits',Map],['Landscaping',Map],['Follow-Ups',Activity],['Deferred Work Orders',Activity]]},
  {key:'Administration', name:'Administration', links:[['Manager tools',Users],['Admin controls',Shield],['Settings',Activity],['My profile',Users]]},
  {key:'Support', links:[['Help',CircleHelp]]},
]
export const modernPages = new Set(['My Settings',...sections,...groups.flatMap(group=>group.links.map(([key])=>key))])
export function permitted(session,id) {
  return (!['Admin controls','Settings'].includes(id) || session.user.role==='Admin') &&
    (id!=='Manager tools' || ['Manager','Admin'].includes(session.user.role))
}
function available(session,id) {
  return session.modules[id]===true && permitted(session,id)
}
function visibleGroups(session) {
  return groups.map(group=>{
    // The three PMT modules have independent switches. Keep an entry when the planner is off.
    const links = group.key==='Planning' && !available(session,pmt)
      ? [...sections.map(key=>[key,CalendarDays]),...group.links] : group.links
    return {...group,links:links.filter(([key])=>available(session,key))}
  }).filter(group=>group.links.length)
}
export function landing(session) {
  const first = visibleGroups(session).flatMap(group=>group.links).find(([id])=>id!=='Getting Started')
  return first?.[0] || (session.user.role==='Admin'?'Module management':'No modules')
}

export function sidebarState(owner,page,previous) {
  const saved = previous || preference(owner,'sidebar') || {}
  const expanded = {}
  for (const {key,links,name} of groups) {
    if (!name) continue
    const active = links.some(([id])=>id===page) || (key==='Planning' && sections.includes(page))
    const oldKey = key==='Daily' || key==='Tools' ? 'Field operations' : key
    const inherited = saved.expanded?.[key] ?? (active ? saved.expanded?.[oldKey] : false)
    expanded[key] = Boolean(inherited || (active && page!==saved.page))
  }
  remember(owner,'sidebar',{page,expanded})
  return expanded
}

const tools = [
  ['Stores','ASM Ownership','ownership'], ['Stores','Upload stores','import'], ['Employees','Add employee','add'], ['Employees','Upload employees','import'],
  ['Employees','Teams','teams'], ['Employees','Inactive employees','inactive'],
  ['Areas & Maps','Future territory plan · Planning Scenario',null,'Territory scenarios'],
  ['Areas & Maps','Fix assignments · PMT','pmt'], ['Areas & Maps','Fix assignments · BET','bet'],
  ['Areas & Maps','Fix assignments · Calibration','calibration'],
  [pmt,'Reverse route or create a custom route',null,'PMT draft route editing'],
  ['Published schedules','PMT · Download Excel or PDF'], ['Schedule reconciliation','Schedule reconciliation · Review Schedule Changes · Review Assignment Changes'],
  ['Carryover & Backlog','PMT · Carryover & Backlog'], ['Report generation','Report downloads · PDF and Excel'],
  ['Call-Off & PTO','Record a call-off or PTO'], ['Manager tools','Claim or release accounts','claims'],
]
const normalize = text=>text.toLowerCase().replace(/[^\p{Letter}\p{Number}]+/gu,' ').trim()
export function Navigation({session,page,navigate,expanded,toggleGroup,compact}) {
  const [query,setQuery] = useState('')
  const visible = visibleGroups(session)
  const search = normalize(query)
  function go(id,context) {
    if(navigate(id,'',context)) setQuery('')
  }
  const link = ([id,Icon])=>{
    const active = page===id || (id===pmt && sections.includes(page))
    return <button key={id} className={'nav-link'+(active?' active':'')} title={label(id)}
      aria-current={active?'page':undefined} onClick={()=>go(id)}><Icon size={18}/><span>{label(id)}</span></button>
  }
  return <>
    {!compact && visible.length>0 && <label className="tool-search"><Search size={16}/>
      <input type="search" maxLength={120} aria-label="Find a Page or Tool" placeholder="Find a Page or Tool" value={query}
        onChange={event=>setQuery(event.target.value)} onKeyDown={event=>{
          if(event.key==='Escape' && query){event.stopPropagation();setQuery('')}
        }}/></label>}
    {search && !compact ? <>
      <p className="nav-label">Pages and tools</p>
      {visible.flatMap(group=>group.links).filter(([id])=>normalize(id+' '+label(id)).includes(search)).map(link)}
      {tools.filter(([id,text,,feature])=>available(session,id) && (!feature || available(session,feature)) && normalize(text).includes(search))
        .map(([id,text,view])=><button className="nav-link" key={text} onClick={()=>go(id,view==='claims'?{claims:true}:{view})}>{text}</button>)}
      {['Stores','Employees'].filter(id=>available(session,id)).map(id=>
        <button key={id+'lookup'} className="nav-link" onClick={()=>go(id,{query:query.trim()})}>Search {id} for “{query.trim()}”</button>)}
      <button className="nav-link" onClick={()=>setQuery('')}>Show all pages</button>
    </> : visible.map(({key,name,links})=>name
      ? <div className="nav-group" key={key}><button className="group-button" title={name} aria-expanded={!!expanded[key]}
          onClick={()=>toggleGroup(key)}><span>{name}</span><ChevronDown size={15}/></button>
          {expanded[key] && links.map(link)}</div>
      : <React.Fragment key={key}>{key==='Workspace' && <p className="nav-label">Workspace</p>}{links.map(link)}</React.Fragment>)}
  </>
}
