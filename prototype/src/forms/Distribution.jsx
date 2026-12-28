import React,{useState} from 'react'
import {Users,UserPlus,CalendarCheck,ChevronLeft,ChevronRight,MapPin,Check} from 'lucide-react'
import './distribution.css'

const permissions={
  edit:'Edit questionnaire',assign:'Assign forms',respond:'Respond on demand',review:'Review individual responses',
  aggregate:'See combined results',export:'Export authorized results',copy:'Copy as template'
}
const frequencies={once:'Once',daily:'Daily',weekly:'Weekly',monthly:'Monthly',quarterly:'Quarterly',half:'Every six months',annual:'Annually',custom:'Every few days'}
const modes={person:'Once per person',store:'Once per store',pair:'Once per person per store',unlimited:'Multiple responses on demand'}
const toggle=(items,v)=>items.includes(v)?items.filter(i=>i!==v):[...items,v]
const unique=values=>Array.from(new Set(values.filter(Boolean)))
const count=n=>n.toLocaleString()
function CheckBox({label,checked,click}){
  return <label className="fd-check"><input type="checkbox" checked={checked} onChange={click}/><span>{label}</span></label>
}
function People({people,ids,select,owner}){
  const [group,preset]=useState('')
  const [search,find]=useState('')
  const [page,to]=useState(0)
  const areas=people.filter(p=>p.hasStores)
  const names=new Map(people.map(p=>[p.id,p.name]))
  const groups=[]
  function groupBy(label,test){if(people.some(test)) groups.push([label,test])}
  function managed(p,id){
    const seen=new Set()
    let i=p.manager
    while(i&&!seen.has(i)){
      if(i===id)return true
      seen.add(i)
      i=people.find(m=>m.id===i)?.manager
    }
    return false
  }
  groupBy('My area',p=>p.area===owner)
  groupBy('My team',p=>p.manager===owner||p.area===owner&&p.id<0)
  groupBy('All accessible ASMs',p=>p.role==='User'&&p.hasStores)
  groupBy('Managers',p=>p.role==='Manager')
  groupBy('Coordinators',p=>p.role==='Coordinator')
  groupBy('Form respondents',p=>p.role==='Respondent')
  for(const service of unique(people.map(p=>p.service)))groupBy('Service · '+service,p=>p.service===service)
  for(const p of people.filter(x=>x.role==='Manager'))groupBy('Reports to '+p.name,r=>managed(r,p.id)||managed({manager:r.area},p.id))
  for(const team of unique(people.map(p=>p.team))) groupBy('Team · '+team,p=>p.team===team)
  for(const area of areas) groupBy('Area · '+area.name,p=>p.area===area.id)
  const visible=people.filter(p=>(!group||groups[group]?.[1](p))&&[p.name,p.team,p.service,p.role,names.get(p.area)].join(' ').toLowerCase().includes(search.trim().toLowerCase()))
  return <div className="fd-stack">
    <div className="fd-grid">
      <label>Group<select value={group} onChange={e=>{preset(e.target.value);to(0)}}>
        <option value="">All authorized people</option>{groups.map(([name],i)=><option key={i} value={i}>{name}</option>)}
      </select></label>
      <label>Find people<input type="search" value={search} onChange={e=>{find(e.target.value);to(0)}} placeholder="Name, role or team"/></label>
    </div>
    <div className="fa-row">
      <button disabled={!visible.length} onClick={()=>select(unique([...ids,...visible.map(p=>p.id)]))}>Select all {visible.length}</button>
      <button disabled={!ids.length} onClick={()=>select([])}>Clear</button>
      <b>{ids.length} selected</b>
    </div>
    <div className="fd-grid fd-scroll">
      {visible.slice(page*24,page*24+24).map(p=><CheckBox key={p.id} checked={ids.includes(p.id)} click={()=>select(toggle(ids,p.id))}
        label={<>{p.name}<small>{[p.role,p.team,p.area!==p.id&&names.get(p.area)].filter(Boolean).join(' · ')}</small></>}/>)}
      {!visible.length&&<small>No matching accounts</small>}
    </div>
    <Pager page={page} set={to} size={24} total={visible.length}/>
    {!!ids.length&&<details><summary>Check recipients ({ids.length})</summary><p className="fd-scroll">{ids.map(id=>names.get(id)).join(', ')}</p></details>}
  </div>
}
function Pager({page,set,size,total}){
  if(total<=size)return null
  return <div className="fa-row">
    <button aria-label="Previous page" disabled={!page} onClick={()=>set(page-1)}><ChevronLeft size={16}/></button>
    <span>{page+1} / {Math.ceil(total/size)}</span>
    <button aria-label="Next page" disabled={(page+1)*size>=total} onClick={()=>set(page+1)}><ChevronRight size={16}/></button>
  </div>
}
function Grants({form,request,refresh,run,busy}){
  const [ids,select]=useState([])
  const [rights,allow]=useState([])
  const [regional,scope]=useState(false)
  const people=form.people.filter(p=>p.id!==form.owner)
  const reportsOnly=rights.every(r=>['review','aggregate','export'].includes(r))
  const allowedScope=reportsOnly&&ids.every(i=>['Manager','Admin'].includes(people.find(p=>p.id===i)?.role))
  const exportOnly=rights.includes('export')&&!rights.includes('review')&&!rights.includes('aggregate')
  function save(users,rights,regional){
    if(!window.confirm((rights.length?'Replace permissions for ':'Remove permissions for ')+users.length+' account(s)? Existing assignments remain.'))return
    run(async()=>{
      await request('grant',{people:users,rights,regional})
      await refresh()
      select([]);allow([]);scope(false)
      return 'Access updated.'
    })
  }
  return <div className="fd-stack">
    <h3>Who can do what?</h3>
    <p>Assignments give access to the assigned task. Use these permissions for additional access.</p>
    <div className="fd-stack fd-scroll">
      {!form.grants.length&&<small>Only the owner has direct access.</small>}
      {form.grants.map(g=><div className="fa-row" key={g.user_id}>
        <span className="fd-grow"><b>{people.find(p=>p.id===g.user_id)?.name||'Unavailable account'}</b>
          <small>{g.rights.map(r=>permissions[r]).join(' · ')}{g.regional?' · Regional results':''}</small></span>
        {people.some(p=>p.id===g.user_id)&&<button onClick={()=>{select([g.user_id]);allow(g.rights);scope(g.regional)}}>Edit</button>}
        <button disabled={busy} onClick={()=>save([g.user_id],[],false)}>Remove</button>
      </div>)}
    </div>
    <People people={people} ids={ids} select={select} owner={form.owner}/>
    <div className="fd-grid">{Object.entries(permissions).map(([id,name])=><CheckBox key={id} checked={rights.includes(id)} click={()=>allow(toggle(rights,id))} label={name}/>)}</div>
    {exportOnly&&<small>Add individual or combined result access to enable export.</small>}
    {regional&&!allowedScope&&<small>For regional access select only managers or admins and result permissions.</small>}
    {(regional||rights.length>0&&allowedScope)&&<CheckBox checked={regional} click={()=>scope(!regional)} label="Limit results to each manager’s reporting area"/>}
    {rights.some(k=>['edit','copy'].includes(k))&&<small>Editors and template recipients can see grading keys.</small>}
    <div><button className="primary" disabled={!ids.length||!rights.length||busy||regional&&!allowedScope||exportOnly} onClick={()=>save(ids,rights,regional)}>Apply permissions to {ids.length}</button></div>
  </div>
}

function StorePicker({people,areas,payload,patch,request,run,busy}){
  const [options,set]=useState(null),[search,find]=useState('')
  const stores=payload.stores||[]
  const matches=(options||[]).filter(s=>String(s.store).includes(search.trim())||
      s.state?.toLowerCase().startsWith(search.trim().toLowerCase()))
  return <div className="fd-stack">
    <details>
      <summary><MapPin size={16}/> {areas.length} store portfolios</summary>
      <div className="fd-grid fd-scroll">
        {people.filter(p=>p.hasStores).map(p=><CheckBox key={p.id} checked={areas.includes(p.id)} label={p.name} click={()=>{
          patch({areas:toggle(areas,p.id),stores:[]});set(null)
        }}/>)}
      </div>
    </details>
    <div className="fa-row">
      <button disabled={!areas.length||busy} onClick={()=>run(async()=>set((await request('stores',{areas})).stores))}>Choose stores</button>
      <b>{stores.length?stores.length+' selected':'All stores in these portfolios'}</b>
    </div>
    {options&&<>
      <div className="fa-row">
        <input className="fd-grow" aria-label="Find store" placeholder="Store number or state" value={search} onChange={e=>find(e.target.value)}/>
        <button disabled={!matches.length} onClick={()=>patch({stores:unique([...stores,...matches.map(s=>s.store)])})}>Add all {count(matches.length)}</button>
        <button disabled={!stores.length} onClick={()=>patch({stores:[]})}>Clear</button>
      </div>
      <div className="fd-grid fd-scroll">{matches.slice(0,80).map(s=><CheckBox key={s.area+'-'+s.store} label={s.store+' · '+s.state} checked={stores.includes(s.store)} click={()=>patch({stores:toggle(stores,s.store)})}/>)}</div>
      {matches.length>80&&<small>Showing first 80. Search to narrow the list.</small>}
    </>}
  </div>
}
function Assign({form,run,request,busy,refresh}){
  const [state,set]=useState({people:[],mode:'person',frequency:'once',timezone:'America/New_York',count:2,days:14,late:true,reminder:3})
  const [plan,preview]=useState(null)
  const {mode,frequency}=state,sites=['store','pair'].includes(mode)
  const areas=state.areas??unique(form.people.filter(p=>state.people.includes(p.id)).map(p=>p.area)).filter(i=>form.people.some(p=>p.id===i&&p.hasStores))
  const payload={...state,areas,stores:sites?state.stores||[]:[]}
  function patch(v){preview(null);set({...state,...v})}
  const select=(k,label,options)=><label>{label}<select value={state[k]} onChange={e=>patch({[k]:e.target.value})}>
    {Object.entries(options).map(([id,name])=><option key={id} value={id}>{name}</option>)}
  </select></label>
  const field=(k,label,type)=><label>{label}<input type={type} value={state[k]??''} onChange={e=>patch({[k]:e.target.value})}/></label>
  if(form.status!=='published')return <p>Publish or reopen the form before issuing assignments.</p>
  return <div className="fd-stack">
    <h3>New assignment · Version {form.version}</h3>
    {select('mode','How many responses?',modes)}
    {mode==='store'&&<small>Each store goes to its selected owner or one selected participant in that area.</small>}
    {mode==='pair'&&<small>Every selected person receives every selected store.</small>}
    <People people={form.people} ids={state.people} owner={form.owner} select={people=>patch({people,areas:undefined,stores:[]})}/>
    {sites&&<StorePicker key={state.people.join()} areas={areas} people={form.people} payload={payload} patch={patch} request={request} run={run} busy={busy}/>}
    {mode!=='unlimited'?<>
      <div className="fd-grid">
        {select('frequency','Frequency',frequencies)}
        {frequency!=='once'&&field('count','Number of periods','number')}
        {frequency==='custom'&&field('days','Days between periods','number')}
        {field('start','Start','date')}{field('due','Due','date')}{field('close','Close submissions','date')}
      </div>
      <details>
        <summary>Time zone, reminders & late work</summary>
        <div className="fd-grid">
          {select('timezone','Time zone',Object.fromEntries((Intl.supportedValuesOf?.('timeZone')||['America/New_York','America/Chicago','America/Denver','America/Los_Angeles']).concat('UTC').map(k=>[k,k.replaceAll('_',' ')])))}
          {field('reminder','Remind days before due','number')}
        </div>
        <CheckBox checked={state.late} click={()=>patch({late:!state.late})} label="Allow late work until submissions close"/>
      </details>
      <small>All periods use today’s membership and version. Adjust unstarted tasks in Responsibilities. Up to 50,000 tasks per batch.</small>
    </>:<small>Grants direct response access without deadlines or completion targets.</small>}
    <div><button disabled={busy||!state.people.length||(sites&&!areas.length)} onClick={()=>run(async()=>preview(await request('plan',payload)))}>Preview assignments</button></div>
    {plan&&<div className="fd-preview fd-stack">
      <b>{count(plan.people)} people · {count(plan.stores)} stores · {count(plan.expected)} expected responses</b>
      {mode!=='unlimited'&&<p>{count(plan.added)} new tasks · {count(plan.duplicates)} duplicates prevented</p>}
      {plan.missing.length>0&&<div role="alert">{plan.missing.map((m,i)=><p key={i}>{m}</p>)}</div>}
      <button disabled={busy||!!plan.missing.length||(!plan.added&&mode!=='unlimited')} className="primary" onClick={()=>run(async()=>{
        const result=await request('assign',{...payload,proof:plan.proof})
        preview(null);await refresh()
        return mode==='unlimited'?'Response access granted.':count(result.added)+' assignments issued.'
      })}>{mode==='unlimited'?'Grant response access':'Issue assignments'}</button>
    </div>}
  </div>
}
function Tasks({form,request,run,busy}){
  const [data,set]=useState(null),[search,find]=useState('')
  const [transfer,edit]=useState(null),[person,choose]=useState('')
  function load(page){
    run(async()=>{
      const result=await request('responsibilities',{page:page+1,search})
      set({...result,page});edit(null)
    })
  }
  return <div className="fd-stack">
    <div className="fa-row">
      <input className="fd-grow" placeholder="Search person or store" aria-label="Search assignments" value={search} onChange={e=>{find(e.target.value);set(null)}}/>
      <button disabled={busy} onClick={()=>load(0)}>View assignments</button>
    </div>
    {data&&<>
      <small>{count(data.total)} assignments</small>
      {data.rows.map(r=><div className="fa-row" key={r.id}>
        <span className="fd-grow"><b>{[r.store,r.respondent].filter(Boolean).join(' · ')}</b>
          <small>{r.period} · {r.status}{r.due&&' · Due '+r.due}</small></span>
        {r.status==='open'&&<button disabled={busy} onClick={()=>{edit(r.id);choose('')}}>Reassign</button>}
        {transfer===r.id&&<>
          <select className="fd-grow" aria-label="New assignee" value={person} onChange={e=>choose(e.target.value)}>
            <option value="">Choose another person</option>
            {form.people.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <button disabled={!person||busy} onClick={()=>run(async()=>{
            await request('transfer',{id:r.id,user_id:Number(person)})
            edit(null)
            const fresh=await request('responsibilities',{search,page:data.page+1})
            set({...fresh,page:data.page})
            return 'Responsibility transferred.'
          })}>Confirm transfer</button>
        </>}
      </div>)}
      <Pager page={data.page} set={load} size={25} total={data.total}/>
    </>}
  </div>
}

export default function Distribution({form,request,refresh}){
  const can=form.owned||form.rights.includes('assign')
  const [tab,go]=useState(!form.owned||form.status==='published'?'assign':'grant')
  const [message,say]=useState(''),[error,fail]=useState(''),[busy,wait]=useState(false)
  async function run(work){
    if(busy)return
    say('');fail('');wait(true)
    try{say(await work()||'')}catch(e){fail(e.message)}finally{wait(false)}
  }
  const props={form,request,refresh,busy,run}
  if(!can&&!form.owned)return null
  return <div className="fd-stack fa-box fd">
    <div className="fa-row">
      {[['assign','Assign',UserPlus,can],['grant','Permissions',Users,form.owned],['tasks','Responsibilities',CalendarCheck,can&&form.status==='published']].map(([id,label,Icon,visible])=>visible&&
        <button key={id} disabled={busy} aria-pressed={tab===id} onClick={()=>{go(id);say('');fail('')}}><Icon size={16}/>{label}</button>)}
    </div>
    <fieldset disabled={busy}>
      {tab==='assign'&&<Assign {...props}/>}
      {tab==='grant'&&form.owned&&<Grants {...props}/>}
      {tab==='tasks'&&<Tasks {...props}/>}
    </fieldset>
    {error&&<p role="alert">{error}</p>}
    {message&&<p role="status"><Check size={16}/> {message}</p>}
    {busy&&<p role="status">Working…</p>}
  </div>
}
