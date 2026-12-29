import React, {useState} from 'react'
import {Activity, ClipboardCheck, BarChart3, CalendarDays, ChevronDown, CircleHelp, CloudSun, Compass, FileBarChart, LayoutDashboard, Map, Search, Shield, Store, Users} from 'lucide-react'
import {Daily} from './everyday'
import {localNow} from './visitLookup'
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
  {key:'Tools', name:'Additional Tools', links:[['Site Visits',Map],['Forms & Assessments',FileBarChart],['New Site Turnover Survey',ClipboardCheck],['Landscaping',Map],['Follow-Ups',Activity],['Deferred Work Orders',Activity]]},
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
    return {...group,links:links.filter(([key])=>available(session,key) &&
      (key!=='New Site Turnover Survey' || !available(session,'Forms & Assessments')))}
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

const aliases = {
  'Getting Started':'set up workspace setup checklist onboarding first steps',
  [pmt]:'create pmt schedule generate pmt schedule new pmt schedule plan pmt cycle',
  'BET Scheduler':'create bet schedule generate bet schedule new bet schedule brand enhancement scheduler',
  Calibration:'create calibration schedule generate calibration schedule new calibration schedule',
  'View Schedule':'daily agenda view all schedules today scheduled visits',
  'Report generation':'build report leadership summary weekly summary pm completion',
  Weather:'forecast weather alerts snow plow snowfall heat map',
  'My profile':'my account contact information',
  'Admin controls':'manage accounts user permissions account access',
  Help:'training videos tutorials user guide instructions',
  'My Settings':'manage my modules personal modules preferences',
  'Schedule reconciliation':'review assignment changes schedule conflicts duplicate repair',
  'Carryover & Backlog':'rollover prior cycle work',
  'Areas & Maps':'areas assignments territory map',
  'GPS Activity & Store Visits':'gps reports gps reporting drive time driving share vehicle visits mileage trip timeline',
  'Published schedules':'saved routes published plans',
  equipment:'pm work order analytics equipment reports snapshot comparison since last report',
  Employees:'technicians staff directory',
  'New Site Turnover Survey':'new store inspection changeover property assessment nti surveys',
}
const relatedPages = [
  ['Schedule reconciliation','reassign remaining work',['equipment','Published schedules']],
  ['Carryover & Backlog','unfinished stores final equipment report',['equipment','Published schedules']],
  ['Areas & Maps','balance territories simulate staffing changes planning scenarios',['Territory scenarios']],
  ['Published schedules','remaining work schedule map',['equipment']],
  ['PMT Monthly Scheduler','custom route reverse route',['PMT draft route editing']],
]
const normalize = text=>text.toLowerCase().replace(/[^\p{Letter}\p{Number}]+/gu,' ').trim()
// Only expand task phrases here. Store numbers, names and other record searches stay literal.
const taskPhrase = value=>normalize(value).replace(/^(add|create|generate|upload|import|record|plan|view) (a|an|the) /,'$1 ')
export const recoveryHint = value=>/^(change|reset|forgot) (my )?password$/.test(normalize(value))
  ? 'Save your work, sign out and choose Recover an account to reset your password.' : ''
export function pageMatches(page,value,session,modules){
  if((page!=='My Settings' && !modules[page]) || !permitted(session,page))return false
  const term=taskPhrase(value)
  if(!term)return false
  return [label(page),page,aliases[page]].some(v=>v && normalize(v).includes(term)) ||
    relatedPages.some(([id,terms,requires])=>id===page && terms.includes(term) && requires.every(key=>modules[key]))
}
// Both search surfaces use the same routes and check optional features.
function taskContext(view) {
  const today=localNow().day
  if(view==='tomorrow') {
    const day=new Date(Date.parse(today)+86400000).toISOString().slice(0,10)
    return {range:{start:day,end:day}}
  }
  if(view==='off') return {start:today,end:today}
  if(view==='missing') return {view:'history',missing:true}
  if(view==='overdue') return {filters:{overdue:'true'}}
  if(view==='claims') return {claims:true}
  if(view==='unassigned') return {layer:'pmt'}
  return {view}
}
const shortcuts = [
  ['Site Visits','Plan My Route','planner','plan route create personal route'],
  ['Site Visits','Quick Record Visit','quick','record visit check in unplanned visit'],
  ['Site Visits',"Today's Visits",'today','today visits my route resume route'],
  ['Site Visits','My saved routes','saved','personal routes'],
  ['Site Visits','Visit history','history','recent visits'],
  ['Site Visits','Stores I haven’t visited','missing','unvisited stores stores not visited stores i have not visited'],
  ['Follow-Ups','Overdue follow-ups','overdue','late tasks past due follow ups'],
  ['Follow-Ups','Create follow-up','add','add follow up new follow up'],
  ['View Schedule',"Tomorrow’s schedule",'tomorrow','tomorrow schedule'],
  ['Call-Off & PTO','Who is off today','off','who s off today attendance today'],
  ['Areas & Maps','Unassigned stores · PMT','unassigned'],
  ['Report generation','Leadership report',null,'weekly report executive summary'],
  ['equipment','Remaining PMs','incomplete','pms left unfinished pms'],
  ['Stores','ASM Ownership','ownership'],
  ['Stores','Upload stores','import','import stores import store list'],
  ['Stores','Add store','add','new store'],
  ['Employees','Add employee','add','new employee add technician'],
  ['Employees','Upload employees','import','import employees import staff'],
  ['Employees','Teams','teams','pair employees create team'],
  ['Employees','Inactive employees','inactive'],
  ['Employees','Support team · Warehouses, RMTs and contacts','support','support contacts add warehouse warehouses add rmt'],
  ['Areas & Maps','Future territory plan · Planning Scenario',null,'','Territory scenarios'],
  ...['PMT','BET','Calibration'].map(name=>['Areas & Maps','Fix assignments · '+name,name.toLowerCase(),'assign stores '+name]),
  [pmt,'Reverse route or create a custom route',null,'','PMT draft route editing'],
  ['Published schedules','PMT · Download Excel or PDF',null,'download schedule export schedule'],
  ['Published schedules','PMT · Schedule history and revisions','history','historical schedules past schedules previous schedules old schedules pmt history'],
  ['Schedule reconciliation','Schedule reconciliation · Review Schedule Changes · Review Assignment Changes'],
  ['Carryover & Backlog','PMT · Carryover & Backlog'],
  ['Report generation','Report downloads · PDF and Excel',null,'create report'],
  ['Call-Off & PTO','Record a call-off or PTO','add','time off sick leave vacation add event record pto call off add pto record absence log absence'],
  ['Site Visits','Plan Visits','plan'], ['Site Visits','Complete visit','complete'],
  ['Brand Enhancement','Log service completion','log'],
  ['Work Order Analytics','Work order explorer','explorer','find work orders'],
  ['Deferred Work Orders','Upload work orders','import','import deferred work orders'],
  ['Manager tools','Claim or release accounts','claims'],
]
export function dailyTasks(pages) {
  return shortcuts.filter(([page,,,,feature])=>pages.includes(page) && !feature)
    .map(([page,title,view])=>({page,title,open:()=>taskContext(view)}))
}
export function matchingTools(value,session,modules=session.modules) {
  const term=taskPhrase(value)
  if(!term) return []
  return shortcuts.filter(([page,title,,other,feature])=>
    modules[page] && permitted(session,page) && (!feature || modules[feature]) &&
    (normalize(title).includes(term) || other?.includes(term)))
    .map(([page,title,view])=>({page,title,kind:view==='support'?'Page':'Task',
      context:taskContext(view)}))
}
export function Navigation({session,page,navigate,expanded,toggleGroup,compact}) {
  const [query,setQuery] = useState('')
  const {favorites}=React.useContext(Daily)
  const visible = visibleGroups(session)
  const search = normalize(query)
  function go(id,context) {
    if(navigate(id,'',context)) setQuery('')
  }
  const link = ([id,Icon])=>{
    const active = page===id || (!search && id==='Forms & Assessments' && page==='New Site Turnover Survey') || (id===pmt && sections.includes(page))
    return <button key={id} className={'nav-link'+(active?' active':'')} title={label(id)}
      aria-current={active?'page':undefined} onClick={()=>go(id)}><Icon size={18}/><span>{label(id)}</span></button>
  }
  return <>
    {!compact && visible.length>0 && <label className="tool-search"><Search size={16}/>
      <input type="search" maxLength={120} aria-label="Find a Page or Tool" placeholder="Find a Page or Tool" value={query}
        onChange={event=>setQuery(event.target.value)} onKeyDown={event=>{
          if(event.key==='Escape' && query){event.stopPropagation();setQuery('')}
        }}/></label>}
    {!search && !compact && favorites.length>0 && <><p className="nav-label">Favorites</p>
      {favorites.map(id=><button className="nav-link" key={id} aria-label={'Favorite · '+label(id)} onClick={()=>go(id)}>
        <span>★</span>{label(id)}</button>)}</>}
    {search && !compact ? <>
      <p className="nav-label">Pages and tools</p>
      {recoveryHint(search) && <p role="status">{recoveryHint(search)}</p>}
      {[...modernPages].filter(id=>pageMatches(id,search,session,session.modules)).map(id=>link([id,Search]))}
      {matchingTools(search,session).map(({page,title,context})=>
        <button className="nav-link" key={title} onClick={()=>go(page,context)}>{title}</button>)}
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
