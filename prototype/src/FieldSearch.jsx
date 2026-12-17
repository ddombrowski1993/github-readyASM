import React,{useEffect,useRef,useState} from 'react'
import {Search,X} from 'lucide-react'
import {IconButton} from './ui'
import {modernPages,permitted} from './navigation'
import {label} from './availability'
import {api,useResource} from './live'
import './fieldSearch.css'

const aliases = {
  'My Settings':'manage my modules personal modules preferences',
  'Schedule reconciliation':'review assignment changes schedule conflicts duplicate repair',
  'Carryover & Backlog':'rollover prior cycle work',
  'Areas & Maps':'areas assignments territory map',
  'GPS Activity & Store Visits':'drive time driving share vehicle visits mileage trip timeline',
  'Published schedules':'saved routes published plans',
  equipment:'pm work order analytics equipment reports snapshot comparison since last report',
  Employees:'technicians staff directory',
}
const tools = [
  ['Schedule reconciliation','reassign remaining work',['equipment','Published schedules']],
  ['Carryover & Backlog','unfinished stores final equipment report',['equipment','Published schedules']],
  ['Areas & Maps','balance territories simulate staffing changes planning scenarios',['Territory scenarios']],
  ['Published schedules','remaining work schedule map',['equipment']],
  ['PMT Monthly Scheduler','custom route reverse route',['PMT draft route editing']],
]
const normalize = text=>text.toLowerCase().replace(/[^\p{Letter}\p{Number}]+/gu,' ').trim()
function pageMatches(page,value,session,modules){
  if((page!=='My Settings' && !modules[page]) || !permitted(session,page))return false
  const term=normalize(value)
  if(!term)return false
  return [label(page),page,aliases[page]].some(v=>v && normalize(v).includes(term)) ||
    tools.some(([id,terms,requires])=>id===page && terms.includes(term) && requires.every(key=>modules[key]))
}
const matchKey = r => JSON.stringify([r.kind,r.page,r.id,r.title])
function destination(row) {
  switch(row.kind) {
    case 'Help':return {topic:row.title}
    case 'Employee':return {query:row.title,record:{id:row.id,full_name:row.title}}
    case 'Store':return {query:row.title,record:{id:row.id,store_number:row.title}}
    case 'Team':return {view:'teams',query:row.title,teamId:row.id}
    case 'RMT':case 'Warehouse':case 'Contact':return {support:row.id}
    case 'Vehicle':return {profile:row.id,vehicle:row.title}
    case 'Equipment order':return {snapshot:row.id,order:row.title}
    case 'Work order':return {view:'explorer',query:row.title}
    default:return {}
  }
}

function SearchDialog({workspace,session,navigate,onExpired,close}) {
  const dialog=useRef(null)
  const [text,set]=useState('')
  const [query,debounce]=useState('')
  const [index,select]=useState(0)
  const [topics,help]=useState([])
  const [problem,fail]=useState('')
  const [busy,wait]=useState(false)
  const value=text.trim().toLowerCase()
  useEffect(()=>{dialog.current.showModal();import('./helpContent.json').then(r=>help(r.default.sections))},[])
  useEffect(()=>{
    select(0);fail('')
    const timer=setTimeout(()=>debounce(value),200)
    return ()=>clearTimeout(timer)
  },[value])
  const path=value && query===value?'workspaces/'+workspace+'/search?q='+encodeURIComponent(query):null
  const {data,error}=useResource(path,onExpired)
  const enabled=(key,modules)=>!key || key==='My Settings' || (modules[key] && permitted(session,key))
  const pages=data?[...modernPages].filter(p=>pageMatches(p,value,session,data.modules))
    .map(page=>({page,title:label(page),kind:'Page'})):[]
  if(data && enabled('Employees',data.modules) && ['support team','support contacts','add warehouse','warehouses','add rmt'].some(term=>term.includes(value)))
    pages.push({page:'Employees',kind:'Page',title:'Support team · Warehouses, RMTs and contacts',support:true})
  const guides=data?.modules.Help?topics.filter(t=>enabled(t.module,data.modules)&&enabled(t.requires,data.modules)&&
    t.title.toLowerCase().includes(value)).slice(0,5).map(t=>({kind:'Help',page:'Help',title:t.title,topic:t})):[]
  const rows=data?[...data.rows.filter(r=>r.exact),...pages,...data.rows.filter(r=>!r.exact),...guides]:[]
  const groups = []
  rows.forEach((row,i)=>{
    const title=(row.exact?'Exact matches · ':'')+row.kind
    if(groups.at(-1)?.title!==title)groups.push({title,items:[]})
    groups.at(-1).items.push({row,i})
  })
  const active=rows[index]
  useEffect(()=>{dialog.current.querySelector('[aria-selected=true]')?.scrollIntoView({block:'nearest'})},[index,data])
  async function open(row){
    if(!row||busy)return
    wait(true)
    try {
      const fresh=await api(path)
      if(!dialog.current?.open)return
      if((row.kind==='Page' && !row.support && !pageMatches(row.page,value,session,fresh.modules))||
        !enabled(row.page,fresh.modules)||!enabled(row.topic?.module,fresh.modules)||!enabled(row.topic?.requires,fresh.modules)||
        (row.id!=null&&!fresh.rows.some(r=>matchKey(r)===matchKey(row)))) {
        fail('This result is no longer available. Search again.');return
      }
      const context=row.support?{view:'support'}:destination(row)
      if(navigate(row.page,['PMT schedule','BET schedule','Calibration schedule'].includes(row.kind)?String(row.id):'',{...context,searchId:Date.now()})) close()
    } catch(e){if(e.status===401)onExpired();else fail(e.message)}
    finally{wait(false)}
  }
  return <dialog className="field-search" ref={dialog} aria-label="Search Field Planner" onCancel={close}>
    <div className="filterbar"><Search size={20}/>
      <input autoFocus type="text" role="combobox" aria-label="Search Field Planner" aria-expanded={!!rows.length}
        aria-controls="field-results" aria-activedescendant={active?'result-'+index:undefined} disabled={busy}
        placeholder="Search Field Planner" maxLength={120} value={text} onChange={e=>set(e.target.value)}
        onKeyDown={e=>{
          if(e.key==='Enter'){e.preventDefault();open(active)}
          if(rows.length && ['ArrowUp','ArrowDown'].includes(e.key)){
            e.preventDefault();select((index+(e.key==='ArrowUp'?-1:1)+rows.length)%rows.length)
          }
        }}/>
      <IconButton label="Close search" icon={X} onClick={close}/>
    </div>
    {!value && <p>Find a page, help topic, person, store, warehouse, work order, vehicle or schedule.</p>}
    {(error||problem) && <p role="alert">{error||problem}</p>}
    {data && !rows.length && <p role="status">No matching records in this workspace.</p>}
    <div id="field-results" role="listbox" aria-label="Search results">
      {groups.map(group=><div role="group" aria-label={group.title} key={group.title}>
        <div className="search-group-title" aria-hidden="true">{group.title}</div>
        {group.items.map(({row,i})=><button key={matchKey(row)} id={'result-'+i} role="option" aria-selected={i===index}
        type="button" disabled={busy} onClick={()=>open(row)}>
        <small>{row.kind}</small><strong>{row.title}</strong><span>{row.subtitle}</span>
        </button>)}
      </div>)}
    </div>
  </dialog>
}

export default function FieldSearch(props) {
  const [open,toggle]=useState(false)
  useEffect(()=>{
    const shortcut=e=>{
      if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k' && !e.altKey){
        e.preventDefault();toggle(true)
      }
    }
    window.addEventListener('keydown',shortcut)
    return ()=>window.removeEventListener('keydown',shortcut)
  },[])
  return <>
    <button className="open-field-search" aria-label="Search Field Planner" title="Search Field Planner (Ctrl or ⌘ + K)" onClick={()=>toggle(true)}>
      <Search size={18}/><span>Search Field Planner</span>
    </button>
    {open && <SearchDialog {...props} close={()=>toggle(false)}/>}
  </>
}
