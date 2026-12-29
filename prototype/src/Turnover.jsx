import DeletedSubmissions, {RemoveSubmission} from './DeletedSubmissions'
import React, {lazy, Suspense, useEffect, useRef, useState} from 'react'
import {Check, ChevronDown, ChevronLeft, ChevronRight, ClipboardCheck, FileSpreadsheet,
  FileText, History, ListChecks, MapPin, Minus, NotebookPen, Pencil, Plus, Search, SlidersHorizontal} from 'lucide-react'
import {api, post, useResource} from './live'
import {useEnabled} from './availability'
import {answered, applies, blank, progress, useWriter} from './turnoverDraft'
import './turnover.css'

const TemplateEditor=lazy(()=>import('./TurnoverAdmin'))
const title='New Site Turnover Survey'
const types=['New to Industry','Changeover']
const dateText=value=>value ? new Date(value.length===10 ? value+'T12:00' : value).toLocaleDateString('en-US',{month:'short',day:'numeric',year:'numeric'}) : 'Date pending'
const location=row=>[row.address,row.city,row.state].filter(Boolean).join(', ') || 'Address pending'
const questions=t=>t.sections.flatMap(s=>s.questions)
const params=values=>new URLSearchParams(Object.entries(values).filter(([,v])=>v!=='' && v!=null)).toString()
const scrollTop=()=>window.scrollTo({top:0,behavior:'instant'})
const Size=16

function Choices({options, value, choose, title}) {
  return <div role="group" aria-label={title} className="ts-options" data-size={options.length}>
    {options.map(o=><button key={o} aria-pressed={value===o} onClick={()=>choose(o)}>
      {value===o && <Check size={Size} strokeWidth={3} aria-hidden/>}{o}
    </button>)}
  </div>
}

function Quantity({value,choose,title}) {
  return <div className="ts-quantity">
    <button aria-label={'Decrease '+title} disabled={!value} onClick={()=>choose(value-1)}><Minus/></button>
    <input aria-label={title} inputMode="numeric" pattern="[0-9]*" value={value??''} placeholder="—"
      onChange={e=>{
        const v=e.target.value
        if (/^[0-9]{0,9}$/.test(v)) choose(v===''?null:Number(v))
      }}/>
    <button aria-label={'Increase '+title} disabled={value===999999999} onClick={()=>choose((value??0)+1)}><Plus/></button>
  </div>
}

function Question({q,row,change,respond,children}) {
  const [expanded,expand]=useState(false)
  const note=row.notes[q.id]||''
  const value=row.answers[q.id]
  const choose=v=>respond(q.id,v)
  return <section className="ts-question" data-q={q.id} tabIndex={-1}>
    <h3>{q.text}{q.required===false && <small>Optional</small>}</h3>
    {q.type==='text' && <textarea rows={2} aria-label={q.text} maxLength={500} placeholder="Your response"
      value={value??''} onChange={e=>choose(e.target.value)}/>}
    {q.type==='choice' && <Choices title={q.text} value={value} options={q.options} choose={choose}/>}
    {q.type==='quantity' && <Quantity title={q.text} value={value} choose={choose}/>}
    {q.type==='store' && <input aria-label={q.text} placeholder="Five-digit number" inputMode="numeric" autoComplete="off"
      pattern="[0-9]{5}" value={value||''} onChange={e=>{
        if (/^[0-9]{0,5}$/.test(e.target.value)) choose(e.target.value)
      }}/>}
    {q.type==='address' && <>
      <input aria-label={q.text} placeholder="Street address" autoComplete="off" maxLength={255} value={value||''} onChange={e=>choose(e.target.value)}/>
      <div className="ts-place">
        <input aria-label="City" placeholder="City" autoComplete="off" value={row.city} maxLength={120} onChange={e=>change({city:e.target.value})}/>
        <input aria-label="State" placeholder="State" autoComplete="off" value={row.state} maxLength={20} onChange={e=>change({state:e.target.value})}/>
      </div>
    </>}
    {children}
    {q.required===false && q.type==='choice' && value && <button className="ts-link" onClick={()=>choose(null)}>Clear answer</button>}
    <button className={'ts-note'+(note?' filled':'')} aria-expanded={expanded} onClick={()=>expand(!expanded)}>
      {note?<NotebookPen size={Size}/>:<Plus size={Size}/>}{expanded?'Close notes':note?'View notes':'Add notes'}
    </button>
    {expanded && <textarea autoFocus aria-label={'Notes for '+q.text} placeholder="Add a detail from the inspection" rows={3}
      maxLength={2000} value={note} onChange={e=>change({notes:{...row.notes,[q.id]:e.target.value}})}/>}
  </section>
}

function HistoryList({rows,open}) {
  return rows.map(r=><button className="ts-history" key={r.id} onClick={()=>open(r)}>
    <span>{dateText(r.survey_date)} · {r.survey_type||'Type pending'}<small>{r.status==='draft'?'In progress':'Completed'} · {r.asm}</small></span>
    <ChevronRight size={18}/>
  </button>)
}

function Review({template,row,jump}) {
  const [missing,filter]=useState(false)
  return <div className="ts-review">
    <div className="ts-box">
      <h2>Store {row.answers[1]||'number missing'}</h2>
      <p>{location({...row,address:row.answers[2]})}</p>
      <p>Surveying ASM · {row.asm}</p>
      <button className="ts-link" onClick={()=>jump(0,'meta')}>{dateText(row.survey_date)} · {row.survey_type||'Choose survey type'} <Pencil size={15}/></button>
    </div>
    <button className="ts-outline" aria-pressed={missing} onClick={()=>filter(!missing)}>
      <ListChecks size={18}/>{missing?'Show all responses':'Show unanswered only'}
    </button>
    {template.sections.map(({title,questions},i)=>{
      const list=questions.filter(q=>applies(q,row.answers) && (!missing || !answered(q,row.answers)))
      return list.length>0 && <section key={i} className="ts-box">
        <h3>{title}</h3>
        {list.map(q=><button className="ts-line" key={q.id} onClick={()=>jump(i,q.id)}>
          <span>{q.text}<b className={!answered(q,row.answers)?'ts-missing':''}>{answered(q,row.answers)?row.answers[q.id]:q.required===false?'Optional · no response':'Unanswered'}</b>
            {row.notes[q.id] && <small>{row.notes[q.id]}</small>}</span><Pencil size={16}/>
        </button>)}
      </section>
    })}
  </div>
}

function Editor({path,template,initial,exit,open,completed,preview=false}) {
  const enabled=useEnabled()
  const stores=enabled('Stores')
  const {row,change,c,state,send,complete}=useWriter(path,initial,completed,preview)
  const [menu,setMenu]=useState(false)
  const [leaving,leave]=useState(false)
  const [check,setCheck]=useState(null)
  const [retry,tryAgain]=useState(0)
  const [focus,setFocus]=useState('')
  const [known,accept]=useState(initial.version?initial.answers[1]:'')
  const number=row.answers[1]||''
  const section=row.section
  const sections=template.sections
  const review=section===sections.length
  const hasOptional=questions(template).some(q=>q.required===false)
  const stats=progress(questions(template),row.answers)
  const meta=!!(row.survey_type && row.survey_date)
  const allDone=stats.left===0 && meta
  const select=(i,question='')=>{
    setMenu(false)
    setFocus(question)
    if(i!==section) change({section:i})
    if (!question) scrollTop()
  }
  useEffect(()=>{
    if (!focus) return
    const node=document.querySelector('[data-q="'+focus+'"]')
    node?.focus({preventScroll:true})
    node?.scrollIntoView({block:'center'})
    setFocus('')
  },[section,focus])
  // Do not create the new store's draft until its history has been shown.
  useEffect(()=>{
    if (preview || number.length!==5 || number===known) return
    const controller=new AbortController()
    const get=query=>api(path+'?'+query,{signal:controller.signal})
    setCheck({loading:true})
    c.blocked=true
    Promise.all([get('number='+number+'&limit=5'),stores?get('lookup='+number).catch(()=>({failed:true})):{}])
      .then(([history,match])=>{
        if (controller.signal.aborted) return
        const rows=history.rows.filter(r=>r.id!==initial.id)
        const s=match.store
        setCheck({rows,match})
        if (!rows.length) accept(number)
        change(old=>s && !old.answers[2] && !old.city && !old.state ?
          {store_id:s.id,answers:{...old.answers,2:s.address},city:s.city,state:s.state}: {},rows.length>0)
      }).catch(e=>{
        if(!controller.signal.aborted) setCheck({error:e.message})
      })
    const online=()=>tryAgain(r=>r+1)
    window.addEventListener('online',online)
    return ()=>{controller.abort(); window.removeEventListener('online',online)}
  },[number,known,retry,initial.id,path,stores,change,c,preview])
  useEffect(()=>{
    if(leaving && state.label==='Saved') exit()
    if(state.message) leave(false)
  },[leaving,state,exit])
  function respond(id,value) {
    const answers={...row.answers,[id]:value}, notes={...row.notes}
    if(value==null) delete answers[id]
    for(const q of questions(template)) if(!applies(q,answers)){
      delete answers[q.id]
      delete notes[q.id]
    }
    if (id==='1') {
      setCheck(null)
      accept('')
      if(row.store_id) delete answers[2]
      change({answers,notes,store_id:null,...(row.store_id?{city:'',state:''}:{})},value.length===5 || !c.version)
    } else change({answers,notes})
  }
  function saveExit() {
    if(checkout){select(0,'1');return}
    if(c.blocked) c.blocked=false
    if(c.seq===c.ack && !c.pending) return exit()
    leave(true)
    send()
  }
  const store=check?.match?.store
  const checkout=!preview && number.length===5 && number!==known
  const waiting=!preview && (checkout || c.blocked)
  const label=sections[section]?.title||'Review survey'
  return <div className="ts-walk">
    <header className="ts-sticky">
      <div className="ts-between">
        <span className="ts-kicker">{number?'Store '+number:'New survey'} · {section+1} of 7</span>
        <span className="ts-status" role="status">{!preview && state.label==='Saved' && <Check size={16}/>}{preview?'Preview only':state.label}</span>
      </div>
      <button aria-expanded={menu} className="ts-jump" onClick={()=>setMenu(!menu)}>{label}<ChevronDown size={20}/></button>
      <progress max={stats.total} value={stats.done} aria-label="Survey progress"/>
      <div className="ts-between"><span>{stats.done} of {stats.total} {hasOptional?'required':'answered'}</span><span>{stats.left} remaining</span></div>
      {waiting && c.seq>0 && <p>{checkout ? (section===0?'Check store history before saving.':'Return to the store number to confirm its history.'):'Enter five digits to autosave, or use Save and exit.'}</p>}
      {state.label==='Waiting for connection' && <p>Keep this tab open. Saving resumes when you reconnect.</p>}
      {menu && <nav aria-label="Inspection sections">
        {[...sections,{title:'Review survey'}].map(({title,questions},i)=>{
          const p=questions && progress(questions,row.answers)
          const done=p?!p.left && (i!==0 || meta):allDone
          return <button key={i} aria-current={i===section?'step':undefined} onClick={()=>select(i)}>
            <span>{i+1}. {title}</span>{done?<Check aria-label="Complete" size={18}/>:p && <small>{p.done}/{p.total}</small>}
          </button>
        })}
      </nav>}
      {state.message && state.label!=='Waiting for connection' && <div className="ts-alert" role="alert">
        {state.message} {state.retry && <button className="ts-link" onClick={send}>Retry</button>}
        {state.unlink && <button className="ts-link" onClick={()=>{setCheck(null);change({store_id:null})}}>Keep address without linking</button>}
        {state.conflict && <button className="ts-link" onClick={()=>{if(window.confirm('Discard local changes and reopen the saved survey?')) open(row)}}>Reload saved survey</button>}
      </div>}
    </header>
    <fieldset disabled={state.locked||leaving} className="ts-fields">
      {section===0 && <div data-q="meta" className="ts-box ts-meta" tabIndex={-1}>
        {row.source_id && <p className="ts-linked">Revision draft · The original remains in survey history.</p>}
        <label>Survey date<input type="date" value={row.survey_date||''} onChange={e=>change({survey_date:e.target.value})}/></label>
        <h3>Survey type</h3>
        <Choices title="Survey type" options={types} value={row.survey_type} choose={v=>change({survey_type:v})}/>
      </div>}
      {!review && <div className="ts-box ts-group">
        {sections[section].questions.filter(q=>applies(q,row.answers)).map(q=>
          <Question key={q.id} q={q} row={row} change={change} respond={respond}>
            {q.id==='1' && <>
              {number && number.length<5 && <p>Enter all five digits, including leading zeros.</p>}
              {checkout && check?.loading && <p role="status">Checking survey history…</p>}
              {checkout && check?.error && <p role="alert">History unavailable. Keep this page open. <button className="ts-link" onClick={()=>tryAgain(retry+1)}>Retry</button></p>}
              {checkout && check?.rows?.length>0 && <div className="ts-alert">
                <b>Previous surveys for {number}</b>
                <HistoryList rows={check.rows} open={r=>{if(window.confirm('Leave your current edits and open this survey?')) open(r)}}/>
                <button className="ts-primary" onClick={()=>{accept(number);change({},false)}}>Start another survey</button>
              </div>}
              {row.store_id && <p className="ts-linked"><Check size={16}/>Linked to store {number}</p>}
              {store && !row.store_id && <button className="ts-link" onClick={()=>change({store_id:store.id})}>Link to store {number} · Keep this address</button>}
              {check?.match?.failed && <p>Directory unavailable. Enter the address manually and link later.</p>}
              {check?.match?.store===null && <p>New location · Enter the address below.</p>}
            </>}
          </Question>)}
      </div>}
      {!review && !sections[section].questions.length && <p className="ts-box">No questions in this section. Continue to the next section.</p>}
      {review && <>
        <Review template={template} row={row} jump={select}/>
        {allDone && <p className="ts-linked"><Check size={18}/>All {hasOptional?'required':'applicable'} questions answered</p>}
      </>}
    </fieldset>
    <footer className="ts-dock">
      <div>
        {preview ? <button className="ts-link" onClick={exit}>Exit preview</button> :
          <button className="ts-link" onClick={saveExit} disabled={state.locked||leaving||state.conflict||state.unlink}>Save and exit</button>}
        {!review && <button className="ts-link" onClick={()=>select(6)} disabled={state.locked}>Review survey<ListChecks size={17}/></button>}
        {review && !allDone && <button className="ts-link" onClick={()=>{
          const q=stats.active.find(q=>!answered(q,row.answers))
          if (!meta) select(0,'meta')
          else select(sections.findIndex(s=>s.questions.includes(q)),q.id)
        }}>Fix next missing</button>}
      </div>
      <div>
        <button className="ts-outline" disabled={!section||state.locked||leaving} onClick={()=>select(section-1)}><ChevronLeft size={18}/>Previous</button>
        {review && preview?<button className="ts-primary" onClick={exit}>Back to editor</button>:
          review?<button className="ts-primary" disabled={!allDone||waiting||state.locked||leaving||state.conflict||state.unlink} onClick={complete}>Complete Survey</button>:
          <button className="ts-primary" disabled={state.locked||leaving} onClick={()=>select(section+1)}>Next<ChevronRight size={18}/></button>}
      </div>
    </footer>
  </div>
}

function TemplatePreview({template,exit}){
  const [sample]=useState(()=>blank('Sample ASM'))
  return <Editor preview template={template} initial={sample} exit={exit}/>
}

function DownloadButton({path,format,onExpired,children}) {
  const [busy,working]=useState(false)
  const [error,fail]=useState('')
  async function download(){
    if(busy) return
    working(true)
    fail('')
    try {
      const response=await fetch('/api/'+path+(path.includes('?')?'&':'?')+'export='+format)
      if(response.status===401) return onExpired()
      if(!response.ok) throw new Error((await response.json()).error)
      const file=await response.blob()
      const a=document.createElement('a')
      a.download=response.headers.get('content-disposition')?.match(/filename="([^"]+)"/)?.[1] || 'Surveys.'+format
      a.href=URL.createObjectURL(file)
      a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),60000)
    } catch(e){fail(e.message || 'Could not download. Please retry.')}
    finally{working(false)}
  }
  return <>
    <button className="ts-outline" disabled={busy} onClick={download}>
      {format==='pdf'?<FileText size={18}/>:<FileSpreadsheet size={18}/>}{busy?'Preparing…':children}
    </button>
    {error && <span className="ts-alert" role="alert">{error}</span>}
  </>
}

function Details({path,scope,row,template,canEdit,open,act,exit,fresh,start,onExpired,busy,canRemove,changeSubmission}) {
  const stores=useEnabled()('Stores')
  const {data,error}=useResource(path+'?'+params({...scope,number:row.store_number,limit:5}),onExpired)
  const lookup=useResource(canEdit && stores && !row.store_id?path+'?lookup='+row.store_number:null,onExpired)
  const exportPath=path+'?'+params({...scope,id:row.id})
  const [showAll,expand]=useState(false)
  const [extended,setExtended]=useState([])
  const [issue,notify]=useState('')
  async function more(){
    try {
      const r=await api(path+'?'+params({...scope,number:row.store_number,offset:data.rows.length+extended.length}))
      setExtended([...extended,...r.rows])
    } catch(e){notify(e.message)}
  }
  return <div className="ts-detail">
    <button className="ts-link" onClick={exit}><ChevronLeft size={17}/>Return to surveys</button>
    {fresh && <div className="ts-success" role="status"><ClipboardCheck/>Survey completed and saved</div>}
    <div className="ts-box">
      <div className="ts-between"><span className="ts-kicker">Store overview</span><span className="ts-pill"><Check size={14}/>Completed</span></div>
      <h1>Store {row.store_number}</h1>
      <p>{location(row)}</p>
      <p>{row.survey_type} · {dateText(row.survey_date)}</p>
      <p>Completed by {row.asm} · Template v{row.template_version}</p>
      {row.source_id && <button className="ts-link" onClick={()=>open({id:row.source_id})}>View original survey</button>}
      <div className="ts-actions">
        <DownloadButton path={exportPath} format="xlsx" onExpired={onExpired}>Export Excel</DownloadButton>
        <DownloadButton path={exportPath} format="pdf" onExpired={onExpired}>Export PDF</DownloadButton>
      </div>
    {row.status==='completed' && canRemove && <RemoveSubmission key={row.id} turnover
      label={'the survey for store '+row.store_number+' from '+row.survey_date}
      remove={()=>changeSubmission(row,'delete')}/>}
      {canEdit && <div className="ts-actions">
        <button className="ts-link" disabled={busy} onClick={()=>act('revise')}><Pencil size={16}/>Revise</button>
        <button className="ts-link" onClick={()=>start(row.store_number)}><Plus size={16}/>New Survey</button>
      </div>}
      {lookup.data?.store && <div className="ts-alert">
        <p>Directory match · {location(lookup.data.store)}</p>
        <button className="ts-link" disabled={busy} onClick={()=>act('link',lookup.data.store.id)}>Link store and keep surveyed address</button>
      </div>}
      {lookup.error && <p>{lookup.error}</p>}
    </div>
    <div className="ts-between"><h2>Survey details</h2>
      <button className="ts-link" onClick={()=>expand(!showAll)}>{showAll?'Collapse all':'View Survey'}</button>
    </div>
    {template.sections.map(s=><details className="ts-box" key={s.title} open={showAll}>
      <summary>{s.title}</summary>
      {s.questions.map(q=><div key={q.id} className="ts-line"><span>{q.text}
        <b>{applies(q,row.answers)?(row.answers[q.id]??'Optional · no response'):'Not applicable'}</b>
        {row.notes[q.id] && <small>{row.notes[q.id]}</small>}</span></div>)}
    </details>)}
    <details className="ts-box"><summary>Notes ({Object.keys(row.notes).length})</summary>
      {questions(template).filter(q=>row.notes[q.id]).map(q=><div className="ts-line" key={q.id}>
        <span>{q.text}<small>{row.notes[q.id]}</small></span></div>)}
    </details>
    <section className="ts-box"><h2><History size={18}/> Survey history</h2>
      {(error||issue) && <p role="alert">{error||issue}</p>}
      {data && <>
        <HistoryList rows={[...data.rows,...extended]} open={open}/>
        {data.total>data.rows.length+extended.length && <button className="ts-link" onClick={more}>More history</button>}
      </>}
    </section>
  </div>
}

function Card({row,open,managed}) {
  const draft=row.status==='draft'
  return <button className="ts-card" onClick={()=>open(row)}>
    <span className="ts-between"><strong>{row.store_number?'Store '+row.store_number:'New store'}</strong>
      <span className={'ts-pill'+(draft?' draft':'')}>{!draft && <Check size={14}/>}{draft?'In progress':'Completed'}</span>
    </span>
    <span className="ts-address"><MapPin size={16}/>{location(row)}</span>
    {managed && <span>{[row.asm,row.region].filter(Boolean).join(' · ')}</span>}
    <span>{row.survey_type||'Type pending'} · {dateText(row.survey_date)}</span>
    {draft && <progress aria-label="Answers saved" max={row.applicable} value={row.answered}/>}
    <span className="ts-between">
      <small>{draft?row.answered+' of '+row.applicable+' answered':'Completed '+dateText(row.completed_at)}</small>
      <b>{draft?'Continue':'View'}<ChevronRight size={16}/></b>
    </span>
  </button>
}

function Filters({filter,set,data,managed}) {
  const [search,write]=useState(filter.q||'')
  const [more,toggle]=useState(false)
  useEffect(()=>{
    if(search===(filter.q||'')) return
    const timer=setTimeout(()=>set({q:search}),250)
    return ()=>clearTimeout(timer)
  },[search,filter.q])
  const scoped=(key,label,rows)=> <label>{label}<select aria-label={label} value={filter[key]||''} onChange={e=>set({[key]:e.target.value,...(key==='region'?{asm:''}:{})})}>
    <option value="">All {key==='asm'?'ASMs':'regions'}</option>
    {rows?.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}
  </select></label>
  const active=Object.keys(filter).filter(k=>k!=='q' && filter[k]).length
  return <div className="ts-filter">
    <div className="ts-filterline">
      <label><Search size={18}/><input placeholder="Search surveys" type="search"
        aria-label="Search surveys" maxLength={255} value={search} onChange={e=>write(e.target.value)}/></label>
      <button className="ts-outline" aria-expanded={more} onClick={()=>toggle(!more)}><SlidersHorizontal size={17}/>Filters{active?' · '+active:''}</button>
    </div>
    {more && <div className="ts-extra ts-box">
      {managed && scoped('region','Region',data?.regions)}
      {managed && scoped('asm','ASM',data?.workspaces)}
      <label>Survey type<select aria-label="Survey type" value={filter.type||''} onChange={e=>set({type:e.target.value})}>
        <option value="">All types</option>{types.map(t=><option key={t}>{t}</option>)}
      </select></label>
      {!managed && <label>Status<select aria-label="Status" value={filter.status||''} onChange={e=>set({status:e.target.value})}>
        <option value="">All surveys</option><option value="completed">Completed</option><option value="draft">In progress</option>
      </select></label>}
      {['from','to'].map(k=><label key={k}>{k==='from'?'From':'To'}<input type="date" value={filter[k]||''} onChange={e=>set({[k]:e.target.value})}/></label>)}
      <button className="ts-link" onClick={()=>{write('');set(null)}}>Clear filters</button>
    </div>}
  </div>
}

const limit=12
export default function Turnover({workspace,actor,onExpired,initial,navigate}) {
  const enabled=useEnabled()
  const leadership=enabled('Manager tools') && ['Manager','Admin'].includes(actor.role)
  const canRemove=(actor.role==='Admin' && enabled('Admin controls')) || (actor.role==='Manager' && leadership)
  async function changeSubmission(item, action) {
    await post('workspaces/'+item.workspace_id+'/turnover',{action,id:item.id,version:item.version})
    page(0)
    if(action==='delete') exit()
    else refresh(r=>r+1)
  }
  const managed=Boolean(leadership && initial?.managed)
  const path=managed?'managed-turnover':'workspaces/'+workspace+'/turnover'
  const [filter,setFilter]=useState(initial?.storeNumber?{q:String(initial.storeNumber).padStart(5,'0')}:{})
  const [offset,page]=useState(0)
  const [row,show]=useState(null)
  const [admin,edit]=useState(false)
  const [fresh,setFresh]=useState(false)
  const [revision,refresh]=useState(0)
  const [error,fail]=useState('')
  const [busy,wait]=useState(false)
  const lock=useRef(false)
  const action=useRef(null)
  const scope=managed?{manager:initial.manager,region:filter.region,asm:filter.asm}:{}
  const query=params({...filter,...scope})
  const list=useResource(path+'?'+params({...filter,...scope,offset,limit,revision}),onExpired,true)
  const data=list.data
  const canEdit=data?.editable && !managed
  const restricted=managed || !canEdit
  const counts=data?.counts
  function set(next) {setFilter(old=>next?{...old,...next}:{}); page(0)}
  function exit(){
    edit(false);show(null);fail('');setFresh(false);action.current=null
    refresh(r=>r+1);scrollTop()
  }
  function start(number=''){
    // A list can stay open while an Admin publishes another version.
    request(async()=>{
      const {template}=await api(path+'?template=1&limit=1')
      return {...blank(actor.name,number),template,template_version:template.version,status:'draft'}
    })
  }
  async function request(fn,completed=false){
    if(lock.current) return
    lock.current=true; wait(true); fail('')
    try {
      const record=await fn()
      show(record);setFresh(completed);action.current=null;scrollTop()
    }catch(e){
      if(e.status===401) onExpired()
      else fail(e.message)
    }finally{lock.current=false;wait(false)}
  }
  function open(item) {
    request(()=>api(path+'?'+params({...scope,id:item.id})))
  }
  function act(kind,store_id) {
    if (lock.current) return
    if (action.current?.action!==kind) action.current={request_id:crypto.randomUUID(),action:kind,
      ...(kind==='revise'?{source_id:row.id,id:crypto.randomUUID(),version:0}:{id:row.id,version:row.version,store_id})}
    request(()=>post(path,action.current))
  }
  const stat=(label,value,criteria,selected)=> <button key={label} aria-pressed={selected} onClick={()=>set(selected?{status:'',type:''}:criteria)}>
    <strong>{value}</strong>{label}
  </button>
  const alert=error && <p role="alert" className="ts-alert">{error}</p>
  if(admin) return <Suspense fallback={<p>Loading questions…</p>}><TemplateEditor Preview={TemplatePreview} exit={exit} onExpired={onExpired}/></Suspense>
  if(row) return <div className="ts-root" aria-label={title}>{alert}
    {row.status==='draft' ? <Editor key={row.id+':'+row.version} {...{path,initial:row,exit,open}}
      template={row.template} completed={r=>{show(r);setFresh(true);scrollTop()}}/> :
      <Details key={row.id+':'+row.version} {...{path,scope,row,canEdit,open,act,exit,fresh,start,onExpired,busy,canRemove,changeSubmission}} template={row.template}/>}

  </div>
  return <div className="ts-root ts-landing">
    <div className="ts-heading">
      <div>{!managed && !restricted && enabled('Forms & Assessments')
          ? <button className="ts-link" onClick={()=>navigate('Forms & Assessments')}><ChevronLeft size={17}/>My Forms</button>
          : <div className="ts-kicker"><ClipboardCheck size={18}/>{managed?'Manager Tools':'Additional Tools'}</div>}
        <h1>{managed?'New Site Turnover Surveys':title}</h1></div>
      {canEdit && <button className="ts-primary" disabled={busy || list.pending||!!list.error} onClick={()=>start(initial?.storeNumber && /^\d{1,5}$/.test(initial.storeNumber)?String(initial.storeNumber).padStart(5,'0'):'')}><Plus size={20}/>New Survey</button>}
    </div>
    {(leadership || actor.role==='Admin') && <div className="ts-actions">
      {managed && <button className="ts-link" onClick={()=>navigate(title,'',{managed:false})}><ChevronLeft size={17}/>Workspace surveys</button>}
      {leadership && !managed && <button className="ts-link" onClick={()=>navigate(title,'',{managed:true})}>
        View managed surveys<ChevronRight size={17}/></button>}
      {actor.role==='Admin' && enabled('Admin controls') && <button className="ts-link" onClick={()=>edit(true)}><Pencil size={16}/>Edit questions</button>}
    </div>}
    {alert}
    {busy && <p role="status">Opening survey…</p>}
    {counts && <div className="ts-stats">
      {!restricted && stat('All surveys',counts.completed+counts.draft,{status:''},!filter.status)}
      {stat('Completed',counts.completed,{status:'completed',type:''},filter.status==='completed' && !filter.type)}
      {restricted?<span><strong>{counts.draft}</strong>In progress · area total</span>:stat('In progress',counts.draft,{status:'draft'},filter.status==='draft')}
      {restricted && types.map((t,i)=>stat(t,i?counts.changeover:counts.nti,{type:t},filter.type===t))}
    </div>}
    {canRemove && <DeletedSubmissions key={JSON.stringify(scope)}
      load={async offset=>(await api(path+'?'+params({...scope,deleted:1,offset,limit:21}))).rows}
      purge={actor.role==='Admin' ? (item,confirmation)=>post('workspaces/'+item.workspace_id+'/turnover',
        {action:'purge',id:item.id,version:item.version,...confirmation}) : undefined}
      restore={item=>changeSubmission(item,'restore')}/>}
    <Filters {...{filter,set,data,managed}}/>
    {list.error ? <div className="ts-alert" role="alert">{list.error} <button className="ts-link" onClick={exit}>Retry</button></div> :
      list.pending ? <p role="status">Loading surveys…</p> :
      data && <>
        <div className="ts-between"><h2>{restricted?'Recently completed':'Surveys'} · {data.total}</h2>
          {!!data.total && <DownloadButton path={path+'?'+query} format="xlsx" onExpired={onExpired}>Export list</DownloadButton>}
        </div>
        {data.rows.length?<div className="ts-cards" aria-busy={busy}>
          {data.rows.map(r=><Card key={r.workspace_id+':'+r.id} row={r} open={open} managed={restricted}/>)}
        </div>:<div className="ts-empty ts-box"><ClipboardCheck size={36}/>
          <h2>{Object.values(filter).some(Boolean)?'No matching surveys':restricted?'No completed surveys yet':'No surveys yet'}</h2>
          {canEdit && !Object.values(filter).some(Boolean) && <p>Use New Survey to start a property walkthrough.</p>}
        </div>}
        {(data.total>limit || offset>0) && <div className="ts-actions">
          <button className="ts-outline" disabled={!offset} onClick={()=>{page(offset-limit);scrollTop()}}>Previous page</button>
          <button className="ts-outline" disabled={offset+limit>=data.total} onClick={()=>{page(offset+limit);scrollTop()}}>Next page</button>
        </div>}
      </>}
  </div>
}
