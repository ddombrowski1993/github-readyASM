import {PageHint} from './ContextHelp'
import React, { useState } from 'react'
import { Button, Panel, SearchBox, Select } from './ui'
import { Pending, post, useResource } from './live'
import { label } from './availability'

export default function ModuleControls({onExpired, onChanged, standalone}) {
  const [open,setOpen] = useState(standalone)
  return <Panel title="Module & Feature Management" subtitle="Global availability for every account and workspace on Render."
    action={standalone ? <PageHint/> : <Button aria-expanded={!!open} onClick={()=>setOpen(!open)}>{open?'Close management':'Manage modules'}</Button>}>
    {(standalone || open) && <Choices onExpired={onExpired} onChanged={onChanged}/>}
  </Panel>
}

function Choices({onExpired,onChanged}) {
  const [revision, refresh] = useState(0)
  const [query, search] = useState('')
  const [filter, setFilter] = useState('All')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState('')
  const {data,error} = useResource('modules?rev='+revision,onExpired)
  if (!data) return <><Pending error={error}/>{error && <Button onClick={()=>refresh(revision+1)}>Retry</Button>}</>
  const values = Object.values(data.choices)
  const count = values.filter(Boolean).length
  const groups = Object.entries(data.catalog).map(([category, entries]) => [category,
    Object.entries(entries).filter(([key, description]) =>
      (filter === 'All' || data.choices[key] === (filter === 'Enabled')) &&
      [category,key,label(key),description].join(' ').toLowerCase().includes(query.trim().toLowerCase()))])
  async function change(module,enabled) {
    if (busy) return
    const confirm = module === '*'
    if (confirm && !window.confirm('Enable all disabled modules for every account and workspace? Existing permissions will still apply.')) return
    setBusy(true)
    setFailure('')
    try {
      const result = await post('modules',{module,enabled,confirm,previous:data.choices})
      onChanged(result.choices)
      refresh(revision+1)
    } catch (error) {
      if (error.status === 401) onExpired()
      else setFailure(error.message)
    } finally { setBusy(false) }
  }
  return <>
    <p>Disabling hides access without deleting records or changing permissions. Shared calculations remain available. PMT imports require the scheduler. Account security and this page remain accessible.</p>
    <div className="filterbar">
      <SearchBox placeholder="Search modules" value={query} onChange={search}/>
      <Select label="Module status" value={filter} options={['All','Enabled','Disabled']} onChange={setFilter}/>
      <Button disabled={busy} onClick={()=>{setFailure('');refresh(revision+1)}}>Refresh</Button>
      <Button disabled={busy || count===values.length} onClick={()=>change('*',true)}>Enable All Modules</Button>
    </div>
    <p role="status">{values.length} total · {count} enabled · {values.length-count} disabled{busy && ' · Saving…'}</p>
    {failure && <p role="alert">{failure}</p>}
    {!groups.some(([,items])=>items.length) && <p>No modules match these filters.</p>}
    {groups.map(([category, entries])=> entries.length > 0 && <section key={category}><h3>{category}</h3>
      {entries.map(([key, description]) => <div key={key} className="module-choice">
        <div><b>{label(key)}</b><p>{description}</p>
          {data.parents[key] && <small>Requires {label(data.parents[key])} · {data.choices[data.parents[key]]?'enabled':'disabled'}</small>}</div>
        <Button role="switch" aria-label={label(key)} aria-checked={data.choices[key]} disabled={busy}
          variant={data.choices[key]?'primary':'secondary'} onClick={()=>change(key,!data.choices[key])}>
          {data.choices[key]?'Enabled':'Disabled'}</Button>
      </div>)}
    </section>)}
    <details><summary>Change history · most recent 200</summary>
      {!data.history.length && <p>No availability changes recorded.</p>}
      {data.history.map(event=><p key={event.time+event.module}>{new Date(event.time).toLocaleString()} · {event.actor} · {label(event.module)} · {event.previous?'Enabled':'Disabled'} → {event.enabled?'Enabled':'Disabled'}</p>)}
    </details>
  </>
}
