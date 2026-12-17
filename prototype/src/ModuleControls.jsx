import {PageHint} from './ContextHelp'
import React, { useEffect, useState } from 'react'
import { Button, Panel, SearchBox, Select } from './ui'
import { Pending, post, useResource } from './live'
import { label } from './availability'

export default function ModuleControls({onExpired, onChanged, standalone, personal, session}) {
  const [open,setOpen] = useState(standalone)
  if (personal) return <>
    <div className="page-title"><h1>My Settings</h1><PageHint/></div>
    <Panel title="Manage modules" subtitle={'Only for '+session.user.name+' · All your workspaces'}>
      <Choices personal onExpired={onExpired} onChanged={onChanged}/>
    </Panel>
  </>
  return <Panel title="Module & Feature Management" subtitle="Administrator settings · Changes apply to every account and workspace."
    action={standalone ? <PageHint/> : <Button aria-expanded={!!open} onClick={()=>setOpen(!open)}>{open?'Close management':'Manage modules'}</Button>}>
    {(standalone || open) && <Choices onExpired={onExpired} onChanged={onChanged}/>}
  </Panel>
}

function Choices({onExpired,onChanged,personal=false}) {
  const [revision, refresh] = useState(0)
  const [query, search] = useState('')
  const [filter, setFilter] = useState('All')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState('')
  const [saved, setSaved] = useState('')
  const path = personal ? 'my-modules' : 'modules'
  const {data,error,pending} = useResource(path+'?rev='+revision,onExpired,true)
  useEffect(()=>{
    if(!personal) return
    const reload=()=>refresh(r=>r+1)
    window.addEventListener('focus',reload)
    const timer=setInterval(reload,60000)
    return ()=>{window.removeEventListener('focus',reload); clearInterval(timer)}
  },[personal])
  if (!data) return <><Pending error={error}/>{error && <Button onClick={()=>refresh(revision+1)}>Retry</Button>}</>
  const categories = Object.entries(data.catalog)
  const values = categories.flatMap(([,items])=>Object.keys(items).map(key=>data.choices[key]))
  const count = values.filter(Boolean).length
  const groups = categories.map(([category, entries]) => [category,
    Object.entries(entries).filter(([key, description]) =>
      (filter === 'All' || data.choices[key] === (filter === 'Enabled')) &&
      [category,key,label(key),description].join(' ').toLowerCase().includes(query.trim().toLowerCase()))])
  async function change(module,enabled) {
    if (busy || pending) return
    const confirm = module === '*'
    if (confirm && !window.confirm(personal ? 'Reset your choices to use all modules allowed by your administrator?'
      : 'Enable all disabled modules for every account and workspace? Existing permissions will still apply.')) return
    setBusy(true)
    setFailure('')
    setSaved('')
    try {
      const result = await post(path,{module,enabled,...(personal ? {previous:data.hidden} : {confirm,previous:data.choices})})
      onChanged(result.effective || result.choices,result.hidden)
      if(personal) setSaved(confirm?'My defaults restored':label(module)+' '+(enabled?'enabled':'disabled')+' for me')
      refresh(r=>r+1)
    } catch (error) {
      if (error.status === 401) onExpired()
      else setFailure(error.message)
    } finally { setBusy(false) }
  }
  return <>
    <p>{personal ? 'Choose what you use. Changes save automatically and keep your records intact. You can always return to My Settings. Only an administrator can unlock restricted modules.'
      : 'Disabling a module overrides personal settings without deleting records. Enabling it restores availability for authorized accounts while keeping their personal choices. Use My Settings for your own account.'}</p>
    <div className="filterbar">
      <SearchBox placeholder="Search modules" value={query} onChange={search}/>
      <Select label="Module status" value={filter} options={['All','Enabled','Disabled']} onChange={setFilter}/>
      <Button disabled={busy || pending} onClick={()=>{setFailure('');setSaved('');refresh(revision+1)}}>Refresh</Button>
      <Button disabled={busy || pending || (personal ? !data.hidden.length : count===values.length)} onClick={()=>change('*',true)}>
        {personal?'Reset my modules':'Enable All Modules'}</Button>
    </div>
    <p role="status">{values.length} total · {count} enabled · {values.length-count} disabled{busy ? ' · Saving…' : saved && ' · '+saved}</p>
    {(failure || error) && <p role="alert">{failure || error}</p>}
    {!groups.some(([,items])=>items.length) && <p>No modules match these filters.</p>}
    {groups.map(([category, entries])=> entries.length > 0 && <section key={category}><h3>{category}</h3>
      {entries.map(([key, description]) => {
        const parent = data.parents[key]
        const locked = personal && (data.locked.includes(key) || data.locked.includes(parent))
        const blocked = personal && parent && !data.choices[parent]
        return <div key={key} className="module-choice">
          <div><b>{label(key)}</b><p>{description}</p>
            {locked ? <small>Disabled by an administrator</small> :
              parent && <small>Requires {label(parent)} · {data.choices[parent]?'enabled':'disabled'}</small>}</div>
          <Button role="switch" aria-label={label(key)} aria-checked={data.choices[key]}
            disabled={busy || pending || !!error || locked || blocked}
            variant={data.choices[key]?'primary':'secondary'} onClick={()=>change(key,!data.choices[key])}>
            {locked?'Locked':data.choices[key]?'Enabled':'Disabled'}</Button>
        </div>
      })}
    </section>)}
    {!personal && <details><summary>Change history · most recent 200</summary>
      {!data.history.length && <p>No availability changes recorded.</p>}
      {data.history.map(event=><p key={event.time+event.module}>{new Date(event.time).toLocaleString()} · {event.actor} · {label(event.module)} · {event.previous?'Enabled':'Disabled'} → {event.enabled?'Enabled':'Disabled'}</p>)}
    </details>}
  </>
}
