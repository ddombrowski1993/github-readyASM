import React,{useEffect,useRef,useState} from 'react'
import {Button,Select} from './ui'
import {Pending,post,useResource} from './live'
import {useDraftGuard} from './draftGuard'
import SectionActions from './SectionActions'

const kinds = {RMT:'RMT',Warehouse:'warehouse',Contact:'contact'}
const services = ['PMT','BET','Calibration']
const priority = row => row.kind==='RMT' ? row.coverage : row.role || row.area
const supportOrder = row => row.kind==='RMT' ? (row.coverage==='Primary'?0:1) : row.kind==='Warehouse'?2:3
const address = r => [r.address,r.city,r.state,r.zip].filter(Boolean).join(', ')

function Contact({row}) {
  return <>{row.name}{row.availability && row.availability!=='Current' && ' · '+row.availability} {row.phone && <a href={'tel:'+row.phone}>{row.phone}</a>} {row.email && <a href={'mailto:'+row.email}>{row.email}</a>}</>
}

function Card({row,edit,selected}) {
  const [copied,notify] = useState('')
  return <details className="panel support-card" open={selected || undefined}>
    <summary>{[row.kind,row.name,priority(row),
      row.availability!=='Current' && row.availability].filter(Boolean).join(' · ')}</summary>
    {row.relationship?.length>0 && <p>{row.relationship.map(role=>role==='Assigned'?'Direct assignment':role).join(' · ')}</p>}
    <p><Contact row={row}/></p>
    {row.kind==='Warehouse' && <p>{row.latitude!=null && row.longitude!=null
      ? 'Coordinates · '+row.latitude+', '+row.longitude : 'No coordinates · This warehouse has no map pin.'}</p>}
    {address(row) && <p>{address(row)} <Button onClick={async()=>{
      try {await navigator.clipboard.writeText(address(row));notify('Address copied')}
      catch {notify('Select the address to copy it manually.')}
    }}>Copy address</Button> {copied}</p>}
    <p>{(row.kind==='Warehouse'?[row.area,row.hours]:[row.area,row.services.join(', ') || 'All services',row.start && 'From '+row.start,row.end && 'Through '+row.end]).filter(Boolean).join(' · ')}</p>
    {row.links.map(link=><p key={link.id}>{link.roles.join(' · ')} · <Contact row={link}/></p>)}
    {row.facilities.length>0 && <p>Facilities · {row.facilities.join(', ')}</p>}
    {row.base_label && <p>GPS work base · {row.base_label}</p>}
    <p>{row.notes}</p>
    {edit && <>
      <Button onClick={()=>edit(row)}>Edit {kinds[row.kind]}</Button>
      <details><summary>Change history</summary>{row.history.map(r=><p key={r.at}>{r.at} · {r.actor} · {r.action} {r.fields.join(', ')}</p>)}</details>
    </>}
  </details>
}

function Links({title,choices,value,change,existing}) {
  const [q,search]=useState('')
  const unavailable=value.filter(id=>!choices.some(p=>p.id===id))
  const groups=new Map()
  for(const person of choices){
    if(!person.name.toLowerCase().includes(q.trim().toLowerCase()))continue
    const key=(person.group || person.name).trim().replace(/\s+/g,' ').toLowerCase()
    if(!groups.has(key))groups.set(key,[])
    groups.get(key).push(person)
  }
  const option=r=><label key={r.id} className="checkbox-row"><input type="checkbox" checked={value.includes(r.id)}
    onChange={e=>change(e.target.checked?[...value,r.id]:value.filter(k=>k!==r.id))}/>{r.name}</label>
  return <details><summary>{title} · {value.length}</summary>
    {unavailable.map(id=><p key={id}>Previously linked · {existing.find(p=>p.id===id)?.name || id} · Unavailable
      <Button type="button" onClick={()=>change(value.filter(k=>k!==id))}>Remove link</Button></p>)}
    <label>Find {title.toLowerCase()} <input type="search" value={q} onChange={e=>search(e.target.value)}/></label>
    <div style={{maxHeight:200,overflow:'auto'}}>{[...groups].map(([key,group])=>group.length===1?option(group[0]):
      <details key={key}><summary>{group[0].group || group[0].name} · {group.length} records · {group.filter(p=>value.includes(p.id)).length} selected</summary>
        {group.map(option)}</details>)}
      {!groups.size && <p>No available matches.</p>}
    </div>
  </details>
}

function draftRecord(initial,data){
  const row={assignments:[],associates:[],services:[],coverage:initial.kind==='RMT'?'Primary':'',active:true,...initial}
  if(row.kind!=='Warehouse')return row
  const assigned=new Set(row.assignments)
  const activeTeams=new Set(data.teams.map(t=>t.id))
  const current=new Set(data.employees.map(p=>p.id))
  for(const p of data.rows)if(p.kind==='Contact' && p.availability==='Current')current.add(p.id)
  return {...row,start:'',end:'',services:[],manager:current.has(row.manager)?row.manager:'',
    associates:row.associates.filter(id=>current.has(id)),
    assignments:data.employees.filter(p=>assigned.has(p.id) || (assigned.has('t'+p.team) &&
      activeTeams.has('t'+p.team))).map(p=>p.id)}
}

function Editor({workspace,initial,data,save,busy,cancel,message}) {
  const [looking,lookup]=useState(false)
  const [result,describe]=useState('')
  async function coordinates(){
    if(!window.confirm('Look up this business facility using the configured address service? Only submit public business addresses.'))return
    lookup(true)
    try {
      const {address,city,state,zip}=r
      const match=await post('workspaces/'+workspace+'/stores/coordinates',{address,city,state,zip,include_match:true})
      if(match.latitude==null)describe('No match found. Check the address or enter coordinates manually.')
      else if(window.confirm(match.match+' · '+match.quality+' · '+match.latitude+', '+match.longitude+'. Use these coordinates?')){
        set({...r,latitude:match.latitude,longitude:match.longitude})
        describe('Check the coordinates before saving the warehouse.')
      }
    } catch(err){describe(err.message)}
    finally {lookup(false)}
  }
  const [r,set]=useState(()=>draftRecord(initial,data))
  const [find,search]=useState('')
  const update=(key,value)=>set({...r,[key]:value})
  const warehouse=r.kind==='Warehouse'
  const input=(key,label,type='text')=><label className="select-control">{label}<input type={type} value={r[key]??''}
    step={type==='number'?'any':undefined} onChange={e=>update(key,e.target.value)}/></label>
  const staff=data.employees.map(p=>({...p,group:p.name,name:p.name+' · Employee #'+p.id.slice(1)}))
  const existing=initial.links || []
  // A contact linked to an employee is another path to the same person.
  // Keep the saved contact ID on edits so its coverage history remains intact.
  const contacts=data.rows.filter(p=>p.kind==='Contact' && p.availability==='Current')
  const identities=new Map(contacts.map(p=>[p.id,p.identity || p.id]))
  const identity=id=>identities.get(id) || id
  const people=new Map(staff.map(p=>[p.id,p]))
  for(const p of contacts){
    if(p.id!==r.id && (!p.identity || p.id===r.manager || r.associates.includes(p.id))){
      people.set(identity(p.id),{...p,group:p.name,name:p.name+' · '+(p.role||p.email||p.phone||'Contact')})
    }
  }
  const managers=[...people.values()].filter(p=>!r.associates.some(id=>identity(id)===identity(p.id)))
  const associates=[...people.values()].filter(p=>identity(p.id)!==identity(r.manager))
  const errorRef=useRef(null)
  useEffect(()=>{if(message)errorRef.current?.focus()},[message])
  return <form onSubmit={e=>{
    e.preventDefault()
    const changed=(r.base_id??null)!==(initial.base_id??null)
    if(changed && !window.confirm('Confirm this GPS work base change? This link does not establish a visit or change routing or commute calculations.'))return
    save({...r,confirm_base:changed,...Object.fromEntries(['latitude','longitude'].map(k=>[k,r[k]===''||r[k]==null?null:Number(r[k])]))})
  }}>
    <fieldset className="support-editor" disabled={busy||looking}>
      <legend>{r.id?'Edit':'Add'} {kinds[r.kind]}</legend>
      {warehouse && <p>Only the warehouse name is required.</p>}
      <div className="filterbar">
        {!warehouse && <>
          <label>Find existing employee <input type="search" value={find} onChange={e=>search(e.target.value)}/></label>
          <Select label="Employee identity" value={r.identity||''} options={[{value:'',label:'Independent business contact'},
            ...(r.identity && !staff.some(p=>p.id===r.identity)?[{value:r.identity,label:r.name+' · Previously linked'}]:[]),
            ...staff.filter(x=>x.id===r.identity || x.name.toLowerCase().includes(find.toLowerCase())).map(x=>({label:x.name,value:x.id}))]}
            onChange={value=>set({...r,identity:value,name:'',email:'',phone:''})}/>
        </>}
        {!r.identity && <>{input('name',warehouse?'Warehouse name':'Business name')}{input('phone','Business phone','tel')}{input('email','Business email','email')}</>}
        {r.kind==='Contact' && input('role','Contact role')}
        {r.kind==='RMT' && <Select label="Coverage priority" options={['Primary','Backup']} value={r.coverage} onChange={v=>update('coverage',v)}/>}
        {warehouse && <>
          {input('address','Facility address')}{input('city','Facility city')}{input('state','Facility state')}{input('zip','Facility ZIP')}
          {input('latitude','Facility latitude','number')}{input('longitude','Facility longitude','number')}{input('hours','Business hours')}
          <Button type="button" onClick={coordinates}>{looking?'Looking up…':'Look up facility coordinates'}</Button>
          <span role="status">{result}</span>
          {data.bases && <Select label="GPS warehouse work base" value={String(r.base_id||'')}
            options={[{value:'',label:'No link'},...(initial.base_id && !data.bases[initial.base_id]?[{value:String(initial.base_id),label:'Review expired or changed link'}]:[]),
              ...Object.entries(data.bases).map(([value,name])=>({value,label:name+' · #'+value}))]}
            onChange={v=>update('base_id',v?Number(v):null)}/>}
          <Select label="Warehouse manager" value={r.manager||''} options={[{value:'',label:'Unassigned'},
            ...(r.manager && !managers.some(p=>p.id===r.manager)?[{value:r.manager,label:(existing.find(p=>p.id===r.manager)?.name||'Manager')+' · Previously linked'}]:[]),
            ...managers.map(p=>({value:p.id,label:p.name}))]} onChange={v=>update('manager',v)}/>
        </>}
        {input('area','Coverage areas')}
        {!warehouse && <>{input('start','Coverage starts','date')}{input('end','Coverage ends','date')}</>}
        {input('notes','Operational notes')}
      </div>
      {!warehouse && <><p>Leave services unchecked to cover all services. The first and last dates both count.</p>
      <div className="filterbar">{services.map(s=><label key={s} className="checkbox-row">
        <input type="checkbox" checked={r.services.includes(s)} onChange={e=>update('services',e.target.checked?[...r.services,s]:r.services.filter(v=>v!==s))}/>{s}</label>)}</div></>}
      {warehouse && <><p>Choose a manager and other associates. Under Assigned technicians, select the people this warehouse supports.</p>
        {initial.assignments?.some(id=>id.startsWith('t')) && <p role="status">Review the active members selected below. Saving replaces previous team assignments with the checked individuals.</p>}
        {initial.id && <p>Saving keeps only the people selected here. Inactive links are removed.</p>}
        {(initial.start || initial.end || initial.services?.length) && <p role="status">Saving removes the previous date and service restrictions for this warehouse.</p>}
        <Links title="Associates" choices={associates} existing={existing} value={r.associates} change={v=>update('associates',v)}/></>}
      <Links title={warehouse?'Assigned technicians':'Assigned technicians and teams'} existing={existing} choices={warehouse?staff:[...staff,...data.teams.map(t=>({...t,name:'Team · '+t.name}))]}
        value={r.assignments} change={v=>update('assignments',v)}/>
      {message && <p className="support-error" role="alert" tabIndex={-1} ref={errorRef}>{message}</p>}
      <div className="filterbar">
        <Button type="button" onClick={cancel}>Cancel contact edit</Button>
        <Button variant="primary" type="submit">{busy?'Saving…':'Save '+kinds[r.kind]}</Button>
        {r.id && <Button type="button" onClick={()=>{if(window.confirm((r.active?'Archive ':'Restore ')+r.name+'?')) save({...initial,active:!initial.active})}}>
          {r.active?'Archive':'Restore'} {kinds[r.kind]}</Button>}
      </div>
    </fieldset>
  </form>
}

export default function SupportContacts({workspace,onExpired,employee,initial,visible=true}) {
  const [open,toggle]=useState(!employee)
  const [rev,refresh]=useState(0)
  const [kind,filter]=useState('')
  const [q,search]=useState('')
  const [busy,wait]=useState(false)
  const [message,notify]=useState('')
  const [saved,receipt]=useState(null)
  const notice=useRef(null)
  const [form,edit]=useState(null)
  const [archived,archive]=useState(false)
  const [filterService,chooseService]=useState(null)
  const path='workspaces/'+workspace+'/support'
  // Recheck the roster on return from Employees or Teams without losing a draft.
  const {data,error}=useResource(open && visible?path+'?rev='+rev+(employee?'&employee='+employee:''):null,onExpired,!!form)
  const confirmed=saved && data?.rows.find(r=>r.id===saved.id && r.version===saved.version)
  const selected=saved?.id || initial
  useEffect(()=>{
    if(saved && (data || error)) {
      notice.current?.focus()
      notice.current?.scrollIntoView({block:'center'})
    }
  },[saved,data,error])
  function start(row){
    receipt(null)
    notify('')
    edit(row)
  }
  useDraftGuard(()=>!!form)
  const service=filterService ?? data?.service ?? ''
  const rows=data?.rows.filter(r=>(archived||r.active)&&(!kind||r.kind===kind)&&
    (r.kind==='Warehouse'||!service||!r.services.length||r.services.includes(service))&&
    [r.name,r.role,r.number,r.reference,r.email,r.phone,r.area,address(r),...r.links.map(p=>p.name)].join(' ').toLowerCase().includes(q.trim().toLowerCase()))
  const primary=rows?.filter(r=>r.kind==='RMT'&&r.coverage==='Primary').sort((a,b)=>a.name.localeCompare(b.name))||[]
  const warnings=[...new Set(rows?.flatMap(r=>r.warnings))]
  async function save(row) {
    if(busy)return
    notify('')
    wait(true)
    try {
      // Derived links and accumulated history can exceed the request size limit.
      const {links,history,warnings,facilities,availability,base_label,...fields}=row
      const result=await post(path,fields)
      receipt(result)
      refresh(v=>v+1);edit(null);search('');filter('');archive(!row.active)
    } catch(e) {
      if(e.status===401)onExpired()
      else notify('Could not confirm save. '+e.message)
    }
    finally {wait(false)}
  }
  return <>
    {employee && <Button type="button" aria-expanded={open} onClick={()=>toggle(!open)}>Support Contacts</Button>}
    {open && <SectionActions title="Support Contacts" help={employee ? "Check current RMT and warehouse coverage before calling. Choose a service to see direct and team links. If two primaries appear after a team move, verify the assignment with your manager. Changing this filter leaves the directory and schedules unchanged." : "Use business contacts for support and warehouse coverage. Link employees or teams and enter effective dates. For example, select Backup for a second RMT. Saving leaves login roles, assignments and schedules unchanged."}>
      {saved && <div className="support-receipt" tabIndex={-1} ref={notice} role="status">
        {confirmed ? <>
          <strong>{confirmed.active?'Saved':'Archived'} · {confirmed.name}</strong>
          {confirmed.kind==='Warehouse' && <div>
            {confirmed.assignments.length} direct assignment{confirmed.assignments.length===1?'':'s'} · {confirmed.associates.length} associate{confirmed.associates.length===1?'':'s'}
            <Button onClick={()=>start({kind:'Warehouse'})}>Add another warehouse</Button>
          </div>}
        </> : !data && !error ? 'Checking saved details…' : <>
          Save accepted. Could not verify the latest details. Refresh before adding another copy.
          <Button onClick={()=>refresh(v=>v+1)}>Refresh directory</Button>
        </>}
      </div>}
      {!data?<Pending error={error}/>:form?<Editor workspace={workspace} initial={form} data={data} save={save} busy={busy} message={message || error} cancel={()=>start(null)}/>:<>
        {!employee && <div className="filterbar support-add" role="group" aria-label="Add to support team">
          {['Warehouse','RMT','Contact'].map(key=><Button key={key} variant={key==='Warehouse'?'primary':'secondary'}
            onClick={()=>start({kind:key})}>Add {kinds[key]}</Button>)}
        </div>}
        {!employee && <div className="filterbar">
          <label>Search support contacts <input type="search" value={q} onChange={e=>search(e.target.value)}/></label>
          <Select label="Support type" value={kind} onChange={filter} options={[{value:'',label:'All contacts'},{value:'RMT',label:'RMTs'},{value:'Warehouse',label:'Warehouses'},{value:'Contact',label:'People'}]}/>
          <label><input type="checkbox" checked={archived} onChange={e=>archive(e.target.checked)}/> Include archived</label>
          {(q||kind||archived) && <Button onClick={()=>{search('');filter('');archive(false)}}>Reset contact filters</Button>}
        </div>}
        {employee && <div className="support-summary">
          <Select label="Support service" value={service} onChange={chooseService}
            options={[{value:'',label:'All services'},...services]}/>
          <p>Current coverage · {data.today} · Includes direct links and current team membership.</p>
          {(service?[service]:services).map(s=>{
            const owners=primary.filter(r=>!r.services.length || r.services.includes(s))
            return <p key={s} role="status">{s} · {owners.length===0?'No current primary RMT linked':
              (owners.length>1?'Overlapping primary coverage. Verify before calling':'Primary RMT')+' · '+owners.map(r=>r.name).join(', ')}</p>
          })}
          {!rows.some(r=>r.kind==='Warehouse') && <p>No current warehouse linked for this selection.</p>}
        </div>}
        {warnings.map(text=><p className="task-help" role="status" key={text}>{text}</p>)}
        {!employee && <p role="status">{rows.length} matching contact{rows.length===1?'':'s'} · {data.today}</p>}
        {[...rows].sort((a,b)=>Number(b.id===selected)-Number(a.id===selected) || (employee?supportOrder(a)-supportOrder(b):0) || a.name.localeCompare(b.name)).map(r=><Card selected={r.id===selected} row={r} key={r.id} edit={!employee && start}/>)}
        {!rows.length && <p>No matching support contacts.</p>}
      </>}
    </SectionActions>}
  </>
}
