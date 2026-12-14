import React, {useContext, useEffect, useRef, useState} from 'react'
import {FileText, FileSpreadsheet} from 'lucide-react'
import {Button, Panel, Select} from './ui'
import {Availability, useEnabled} from './availability'
import {PreferenceOwner, preference, remember} from './preferences'
import {useResource} from './live'
import './SectionExports.css'

import catalog from './sectionCatalog.json'

const formats = [['pdf','PDF',FileText],['xlsx','Excel',FileSpreadsheet]]
export const catalogSections = (group, names = Object.keys(catalog[group].titles)) =>
  Object.fromEntries(names.map(key=>[group+'.'+key,catalog[group].titles[key]]))
const packageExtras = catalogSections('performance')
const Page = React.createContext(null)

export function exportFilters(params) {
  const filters = {}
  for (const key of new Set(params.keys())) {
    if (['page','size','summary_page','repeat_page','rev','revision','ranking_page','format'].includes(key)) continue
    const values = params.getAll(key)
    filters[key] = values.length > 1 ? values : values[0]
  }
  return filters
}

export function SectionPage({group, workspace, filters, names, children, ready=true}) {
  const [registrations, setViews] = useState({})
  const views = {
    ...(group==='orders' && {category:{analysis_mode:'Planned Maintenance'}}),
    ...Object.fromEntries(Object.values(registrations))
  }
  const scope = {...filters,views}
  const sections = catalogSections(group,names)
  if (group==='orders' && !views.category?.analysis_category) {
    for (const name of ['services','subcategories','category_detail']) delete sections['orders.'+name]
  }
  if (group==='equipment') {
    for (const [name, active] of Object.entries({store:views.store?.store, person:views.team?.technician, peer:views.history?.peer})) {
      if (!active) delete sections['equipment.'+name]
    }
  }
  return <Page.Provider value={{group,workspace,filters:scope,setViews,ready}}>
    {children}
    {ready && <SectionCenter workspace={workspace} context={group} filters={scope} sections={sections}/>}
  </Page.Provider>
}

// Nested sections register the same parameters sent to their authoritative readers.
export function ViewActions({name, view, params, disabled, only}) {
  const {group, workspace, filters, setViews, ready} = useContext(Page)
  const registration = React.useId()
  const settings = JSON.stringify(params instanceof URLSearchParams ? exportFilters(params) : params || {})
  useEffect(()=>{
    if (!view) return
    setViews(current=>({...current,[registration]:[view,JSON.parse(settings)]}))
    return ()=>setViews(current=>{
      const next = {...current}
      delete next[registration]
      return next
    })
  },[view,settings,setViews,registration])
  return <SectionActions workspace={workspace} filters={{...filters,views:view?{[view]:JSON.parse(settings)}:{}}}
    id={group+'.'+name} title={catalog[group].titles[name]} disabled={disabled || !ready} only={only}/>
}
const noop = () => {}

function Downloads({workspace, filters, ids, title, audience='internal', full=false, before, disabled, only, buildRequest}) {
  const owner = useContext(PreferenceOwner)
  const [state, setState] = useState({})
  const running = useRef(null)
  const choices = useContext(Availability)
  const revision = JSON.stringify([owner, workspace, filters, ids, audience, choices, disabled])
  useEffect(() => {
    setState({})
    return () => {
      running.current?.abort()
      running.current = null
    }
  }, [revision])

  async function generate(format) {
    if (running.current || !ids.length || disabled) return
    before?.()
    const job = new AbortController()
    running.current = job
    setState({busy: true})
    try {
      const manager = filters?.reporting_manager
      const query = manager ? '?' + new URLSearchParams({reporting_manager:manager}) : ''
      const payload = {filters, sections:ids, format, audience}
      const options = buildRequest ? buildRequest(payload) : {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)
      }
      const result = await fetch('/api/workspaces/' + (workspace || owner) + '/section-export' + query, {
        ...options, signal:job.signal,
      })
      if (!result.ok) {
        const body = await result.json().catch(()=>({}))
        throw new Error(body.error || 'Report unavailable. Check your connection and try again.')
      }
      const file = await result.blob()
      if (running.current !== job) return
      const link = document.createElement('a')
      link.download = result.headers.get('Content-Disposition')?.split('"')[1] || 'Field_Planner.' + format
      link.href = URL.createObjectURL(file)
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 30000)
      setState({done:result.headers.get('X-Report-Records')})
    } catch (error) {
      if (running.current === job) setState({error:error.message, format})
    } finally {
      if (running.current === job) running.current = null
    }
  }

  return <div className="report-actions" role="group" aria-label={title + ' downloads'}>
    {formats.filter(([key])=>!only || key===only).map(([key,label,Icon]) => {
      const action = full ? 'Download Full Report ' + label : 'Download ' + title + ' as ' + label
      return <button key={key} type="button" className={'button secondary export-' + key}
        title={action} aria-label={action} disabled={disabled || state.busy || !ids.length}
        onClick={()=>generate(key)}><Icon size={16}/>{full ? action : label}</button>
    })}
    {state.busy && <span role="status">Preparing report…</span>}
    {state.done && <small role="status">Download started · {state.done} records including detail</small>}
    {state.error && <span role="alert">{state.error} <Button type="button" onClick={()=>generate(state.format)}>Retry</Button></span>}
  </div>
}

export function SectionActions({id, title, ...props}) {
  return <Downloads {...props} ids={[id]} title={title || id}/>
}

function Composer({workspace, context, sections, filters, crossModule, close, buildRequest}) {
  const owner = useContext(PreferenceOwner)
  const enabled = useEnabled()
  const dialog = useRef(null)
  const prefs = 'report-sections:' + workspace + ':' + context
  const saved = preference(owner, prefs)
  const [keep, setKeep] = useState(Array.isArray(saved))
  const extras = crossModule && enabled('equipment')
  const snapshots = useResource(extras ? 'workspaces/' + workspace + '/equipment' : null, noop)
  const [snapshot, setSnapshot] = useState('')
  const [audience, setAudience] = useState('internal')
  const [warning, setWarning] = useState('')
  const available = {...sections, ...(extras && packageExtras)}
  if (audience === 'employee') delete available['gps.management_notes']
  if (!filters.schedule || (filters.service || 'PMT')!=='PMT' || !enabled('Published schedules')) delete available['performance.scheduled']
  const initial = Object.keys(sections)
  const [selection, choose] = useState(Array.isArray(saved) ? saved : initial)
  const ids = Object.keys(available).filter(id=>selection.includes(id))
  const views = new Set(ids.flatMap(id=>{
    const [group, name] = id.split('.')
    return [name, catalog[group]?.views?.[name]]
  }))
  const equipment = ids.some(id=>id.startsWith('performance.'))
  const scope = equipment ? {...filters, snapshot} : filters

  useEffect(() => {
    const element = dialog.current
    element.showModal()
    return ()=>element.close()
  }, [])

  function persist() {
    if (!remember(owner, prefs, keep ? ids : null)) setWarning('Browser preferences could not be saved.')
  }

  return <dialog className="section-composer" aria-label="Customize Report" ref={dialog} onCancel={close}>
    <h2>Customize Report</h2>
    <p>Workspace {workspace} · {Object.entries(filters).filter(([key,value])=>value && !['recipe','views','review','revision'].includes(key)).map(([key,value])=>
      key.replaceAll('_',' ') + ' ' + value).join(' · ') || 'All records'}</p>
    {Object.entries(filters.views || {}).filter(([key])=>views.has(key)).map(([key,view])=>{
      const values = Object.entries(view).filter(([k,v])=>v && !['recipe','review','revision'].includes(k)).map(([k,v])=>k.replaceAll('_',' ') + ' ' + v)
      return values.length ? <small key={key}>{key} · {values.join(' · ')}<br/></small> : null
    })}
    {crossModule && <>
      <Select label="Report audience" value={audience} onChange={setAudience} options={[
        {value:'internal',label:'Internal review'}, {value:'employee',label:'Employee'}]}/>
      <p>GPS uses calendar dates. Equipment uses full release months in the selected snapshot, including earlier open work where selected. Select a published PMT schedule for scheduled-month equipment progress.
        {audience==='employee' && ' Private locations, confidential attendance and restricted notes are excluded.'}</p>
    </>}
    <div className="filterbar">
      <Button type="button" onClick={()=>choose(Object.keys(available))}>Select All</Button>
      <Button type="button" onClick={()=>choose([])}>Clear All</Button>
      <Button type="button" onClick={()=>{ choose(initial); setKeep(false); remember(owner,prefs,null) }}>Restore Default</Button>
    </div>
    <fieldset><legend>{ids.length} sections selected</legend>
      {Object.entries(available).map(([id,title])=><label key={id}>
        <input type="checkbox" checked={ids.includes(id)} onChange={e=>choose(e.target.checked ?
          [...ids,id] : ids.filter(key=>key!==id))}/>{title}</label>)}
    </fieldset>
    {equipment && <Select label="Equipment snapshot" value={snapshot} onChange={setSnapshot}
      options={[{value:'',label:'Select a snapshot'}, ...(snapshots.data || []).map(row=>({
        value:String(row.id), label:row.cycle + ' · ' + row.date + ' · #' + row.id}))]}/>}
    {equipment && snapshots.error && <p role="alert">{snapshots.error}</p>}
    <label><input type="checkbox" checked={keep} onChange={e=>setKeep(e.target.checked)}/>Remember My Selection</label>
    {warning && <p role="alert">{warning}</p>}
    <div className="filterbar">
      <Downloads buildRequest={buildRequest} workspace={workspace} filters={scope} ids={ids} title="selected reports" before={persist}
        audience={audience} disabled={equipment && !snapshot}/>
      <Button type="button" onClick={close}>Cancel</Button>
    </div>
  </dialog>
}

export function SectionCenter(props) {
  const {workspace, filters, sections, context} = props
  const [open, setOpen] = useState(false)
  if (!Object.keys(sections).length) return null
  return <Panel title="Report downloads" className="section-center">
    <div className="filterbar">
      <Downloads full buildRequest={props.buildRequest} workspace={workspace} filters={filters} ids={Object.keys(sections)} title={context}/>
      <Button type="button" onClick={()=>setOpen(true)}>Customize Report</Button>
    </div>
    {open && <Composer {...props} close={()=>setOpen(false)}/>}
  </Panel>
}
