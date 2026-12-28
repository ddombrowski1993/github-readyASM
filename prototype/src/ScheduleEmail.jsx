import React, {useContext, useEffect, useRef, useState} from 'react'
import {Mail, Download, Copy, X} from 'lucide-react'
import {Button, IconButton} from './ui'
import {PreferenceOwner, preference, remember} from './preferences'
import './scheduleEmail.css'

const defaults = {
  intro:'Please review your store assignments below and let me know if any stops need attention.',
  closing:'Thank you for your help.', signature:'', maps:'none', compact:false,
  fields:['name','scheduled','released','remaining','stop','store','city','month','date','carry','totals']
}
const labels = {name:'Technician name', scheduled:'Scheduled store count', released:'Released store count',
  remaining:'Unscheduled stores', totals:'Team totals', stop:'Stop number', store:'Store number',
  address:'Street address', city:'City and state', month:'Scheduled month', date:'Scheduled date',
  carry:'Carryover label', miles:'Estimated mileage', time:'Estimated drive time', notes:'Scheduling notes'}
const toggle = (list,key)=>list.includes(key)?list.filter(v=>v!==key):[...list,key]
const monthLabel = value=>new Date(value+'-01T12:00:00Z').toLocaleString('en-US',{month:'long',year:'numeric',timeZone:'UTC'})

function Scope({all,choices,chosen,change,chronological=false}) {
  return <details>
    <summary>{chosen.length ? chosen.map(key=>choices[key]).join(', ') : all}</summary>
    <button type="button" className="mail-reset" onClick={()=>change([])}>Use {all.toLowerCase()}</button>
    <div className="mail-checks">{Object.entries(choices).sort(([a,x],[b,y])=>chronological?a.localeCompare(b):x.localeCompare(y)).map(([id,name])=>
      <label key={id}><input type="checkbox" checked={chosen.includes(id)} onChange={()=>change(toggle(chosen,id))}/>{name}</label>)}</div>
    <small>With no boxes checked, the whole list is included.</small>
  </details>
}

function Composer({service,path,run,workspace,close,onExpired,team}) {
  const dialog=useRef(null)
  const owner=useContext(PreferenceOwner)
  const key='schedule-email-v1-'+workspace+'-'+service
  const [template,edit]=useState(()=>{
    const saved=preference(owner,key)
    return Array.isArray(saved?.fields)?{...defaults,...saved}:defaults
  })
  const [catalog,setCatalog]=useState()
  const [people,select]=useState([])
  const [months,period]=useState([])
  const [preview,show]=useState()
  const [message,notify]=useState('')
  const [error,fail]=useState('')
  const [busy,wait]=useState(false)
  const request=useRef()
  const pmt=service==='PMT', bet=service==='BET'
  const update=change=>{edit({...template,...change});notify('');fail('')}
  const output=async(action)=>{
    const controller=new AbortController()
    request.current=controller
    wait(true);notify('');fail('')
    try {
      const copying=action==='formatted'||action==='plain'
      const body=action==='options'?{action}:{...template,people,months,version:catalog.version,action:copying?'verify':action}
      const response=await fetch('/api/'+path+'/email'+(team?'?team='+encodeURIComponent(team):''),{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal:controller.signal,cache:'no-store'
      })
      if(response.status===401){onExpired();return}
      if(!response.ok){
        if([403,404,409].includes(response.status)){setCatalog(null);show(null)}
        throw new Error((await response.json()).error||'Check the selected run and try again.')
      }
      if(copying){
        const text=preview.subject+'\n\n'+preview.text
        try {
          if(action==='formatted'){
            const html='<strong>'+preview.subject+'</strong>'+preview.html
            await navigator.clipboard.write([new ClipboardItem({'text/plain':new Blob([text],{type:'text/plain'}),
              'text/html':new Blob([html],{type:'text/html'})})])
          } else await navigator.clipboard.writeText(text)
          notify('Copied with subject on the first line. Check formatting and add any missing maps before sending.')
        } catch {
          try {await navigator.clipboard.writeText(text);notify('Formatting unavailable. Copied plain text.')}
          catch {fail('Clipboard blocked. Select the plain text below or download the email draft.')}
        }
      } else if(action==='options') setCatalog(await response.json())
      else if(action==='preview') show(await response.json())
      else {
        const link=document.createElement('a')
        link.href=URL.createObjectURL(await response.blob())
        link.download=service+'-schedule-'+run+(action==='maps'?'.zip':'.eml')
        link.click()
        setTimeout(()=>URL.revokeObjectURL(link.href),30000)
      }
    } catch(e){if(!controller.signal.aborted)fail(e.message)}
    finally{if(!controller.signal.aborted)wait(false)}
  }
  useEffect(()=>{
    const element=dialog.current
    element.showModal()
    output('options')
    return ()=>{request.current?.abort();element.close()}
  },[])
  useEffect(()=>{
    dialog.current.scrollTo(0,0)
    dialog.current.querySelector('main')?.scrollTo(0,0)
  },[preview])
  const allowed=field=>{
    if(['remaining','released'].includes(field))return pmt&&!months.length
    if(field==='date')return catalog.dated
    if(field==='carry')return pmt
    return true
  }
  function save(reset){
    if(reset)edit(defaults)
    const ok=remember(owner,key,reset?null:template)
    notify(ok?(reset?'Default template restored.':'Template saved for this account and workspace on this browser.'):'Browser storage unavailable.')
  }
  return <dialog className="schedule-mail" ref={dialog} aria-labelledby="mail-heading" onCancel={close}>
    <header><div><h2 id="mail-heading">{preview?'Preview Email':'Draft Schedule Email'}</h2>
      <small>{service} · Published run #{run} · Run dates{catalog?' · '+catalog.period.join(' – '):''}</small></div>
      <IconButton icon={X} label="Close email draft" onClick={close}/></header>
    <main>
      {preview?<><h3>{preview.subject}</h3>
        <p>No recipients added. Review before sending. {preview.maps>0?'Use the .eml file to retain maps. Pasting may omit images or attachments.':''}</p>
        {preview.warnings.map((warning,i)=><p key={i} role="alert">{warning}</p>)}
        <div className="mail-paper" dangerouslySetInnerHTML={{__html:preview.html}}/>
        <details><summary>Plain text for manual copying</summary>
          <textarea aria-label="Plain text email" rows={8} readOnly onFocus={e=>e.target.select()} value={preview.subject+'\n\n'+preview.text}/></details>
      </>:catalog?<fieldset disabled={busy}>
        <div className="mail-grid">
          <Scope all={team?'Selected BET team':'Full team'} choices={catalog.people} chosen={people} change={select}/>
          <Scope chronological all="Full cycle" choices={Object.fromEntries(catalog.months.map(m=>[m,monthLabel(m)]))} chosen={months} change={period}/>
        </div>
        <small>{pmt?'Full cycle includes saved stops and unscheduled backlog. Selecting months includes only dated or monthly assignments.':'Includes saved visits in date and stop order.'} Completed stops retain their status.</small>
        <label>Introduction<textarea aria-label="Introduction" rows={2} maxLength={3000} value={template.intro} onChange={e=>update({intro:e.target.value})}/></label>
        <div className="mail-grid">{['closing','signature'].map(k=><label key={k}>{k==='closing'?'Closing':'Signature'}
          <textarea rows={2} maxLength={3000} value={template[k]} onChange={e=>update({[k]:e.target.value})}/></label>)}</div>
        <div className="mail-grid">
          <label>Route maps<select value={template.maps} onChange={e=>update({maps:e.target.value})}>
            <option value="none">No maps</option><option value="attached">PNG attachments</option><option value="inline">Compact inline images</option>
          </select></label>
          <label>Table spacing<select value={template.compact?'compact':'regular'} onChange={e=>update({compact:e.target.value==='compact'})}>
            <option value="regular">Standard</option><option value="compact">Compact</option>
          </select></label>
        </div>
        {template.maps!=='none'&&<small>Store locations only. Numbers follow saved order. Use attachments for longer routes.</small>}
        <details><summary>Included schedule information</summary>
          <div className="mail-checks">{Object.entries(labels).filter(([k])=>allowed(k)).map(([k,name])=>
            <label key={k}><input type="checkbox" checked={template.fields.includes(k)} onChange={()=>update({fields:toggle(template.fields,k)})}/>{bet&&k==='name'?'Team name':name}</label>)}</div>
          <small>Travel estimates use straight-line store distances and 35 mph. Check notes for private details before sharing. {pmt?'Carryover appears only when marked in saved notes.':''}</small>
        </details>
        <div className="mail-actions"><button className="mail-reset" onClick={()=>save(false)}>Remember template on this device</button>
          <button className="mail-reset" onClick={()=>save(true)}>Restore Default Template</button></div>
      </fieldset>:!error&&<p>Reading published assignments…</p>}
    </main>
    <footer>
      {error&&<p role="alert">{error}</p>}{message&&<p role="status">{message}</p>}
      <div className="mail-actions">
        {preview?<><Button disabled={busy} onClick={()=>{show(null);notify('');fail('')}}>Edit</Button>
          <Button icon={Copy} disabled={busy} onClick={()=>output('formatted')}>Copy Formatted Email</Button>
          <Button disabled={busy} onClick={()=>output('plain')}>Copy Plain Text</Button>
          {!!preview.maps&&<Button disabled={busy} onClick={()=>output('maps')}>Download Associated Route Maps</Button>}
          <Button variant="primary" icon={Download} disabled={busy} onClick={()=>output('eml')}>Download Email Draft (.eml)</Button>
        </>:catalog&&<Button variant="primary" disabled={busy} onClick={()=>output('preview')}>{busy?'Preparing…':'Preview Email'}</Button>}
        <Button onClick={close}>Cancel</Button>
      </div>
    </footer>
  </dialog>
}

export default function ScheduleEmail(props){
  const [open,setOpen]=useState(false)
  return <><Button icon={Mail} disabled={props.disabled} onClick={()=>setOpen(true)}>Draft Schedule Email</Button>
    {open&&<Composer {...props} close={()=>setOpen(false)}/>}</>
}
