import ScheduleEmail from './ScheduleEmail'
import {SectionHint} from './ContextHelp'
import React, { useContext, useEffect, useRef, useState } from 'react'
import { Download, FileSpreadsheet, FileText } from 'lucide-react'
import { useEnabled } from './availability'
import { api, Pending, useResource } from './live'
import { preference, PreferenceOwner, remember } from './preferences'
import { Button, Panel, Select } from './ui'
import { PackagePreview } from './PmtReconciliation'

const preferenceKey = 'pmt-excel-columns'
const basic = ['Technician','Month','Store/Site Number']

function ExcelOptions({columns, busy, failure, close, download}) {
  const owner = useContext(PreferenceOwner)
  const saved = preference(owner, preferenceKey)
  const prior = Array.isArray(saved) ? columns.filter(key => saved.includes(key)) : []
  const [selection, select] = useState(prior.length ? prior : columns)
  const [persist, setPersist] = useState(Boolean(prior.length))
  const dialog = useRef(null)
  useEffect(() => {
    const element = dialog.current
    element.showModal()
    return () => element.close()
  }, [])
  async function generate() {
    if (await download(selection)) {
      remember(owner, preferenceKey, persist ? selection : null)
      close()
    }
  }
  return <dialog className="excel-options" aria-labelledby="excel-options-title" ref={dialog}
    onCancel={event => {event.preventDefault(); if (!busy) close()}}>
    <h2 id="excel-options-title">Full Team Excel</h2>
    <p>Choose columns for every technician and month. Route details use the original route sheet headings.
      Limited selections omit route images to keep unselected information out of the workbook.</p>
    <div className="filterbar">
      <Button disabled={busy} onClick={()=>select(columns)}>Select All</Button>
      <Button disabled={busy} onClick={()=>select([])}>Clear All</Button>
      <Button disabled={busy} onClick={()=>select(basic)}>Basic Schedule</Button>
      <Button disabled={busy} onClick={()=>select(columns)}>Full Schedule</Button>
    </div>
    <div className="excel-fields">{columns.map(name=><label key={name}>
      <input type="checkbox" checked={selection.includes(name)} disabled={busy}
        onChange={e=>select(e.target.checked ? [...selection,name] : selection.filter(key=>key!==name))}/>{name}
    </label>)}</div>
    <p role="status">{selection.length} of {columns.length} columns selected</p>
    <label><input type="checkbox" checked={persist} disabled={busy} onChange={e=>setPersist(e.target.checked)}/> Remember My Selection</label>
    {failure && <p role="alert">{failure}</p>}
    <div className="filterbar">
      <Button variant="primary" disabled={busy || !selection.length} icon={Download} onClick={generate}>{busy ? 'Preparing workbook…' : 'Download Excel'}</Button>
      <Button disabled={busy} onClick={close}>Cancel</Button>
    </div>
  </dialog>
}

function saveFile(blob, name) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = name
  link.click()
  setTimeout(()=>URL.revokeObjectURL(link.href), 30000)
}

async function checkVersion(path, version, signal) {
  const active = await api(path+'?variant=active&version='+encodeURIComponent(version), {signal,cache:'no-store'})
  if (active?.version !== version || !active.valid || !active.saved) {
    const error = new Error('Could not verify the selected schedule. Reload the export center before rebuilding.')
    error.status = 409
    throw error
  }
}

function Actions({workspace, path, run, review, onExpired, reconcile, reload}) {
  const [snapshot, setSnapshot] = useState('')
  const [pdf, setPdf] = useState(null)
  const [options, configure] = useState(false)
  const [busy, setBusy] = useState('')
  const [failure, fail] = useState('')
  const current = useRef(null)
  useEffect(()=>()=>current.current?.abort(),[])
  useEffect(()=>{
    if (!pdf || busy || options) return
    const controller = new AbortController()
    let checking = false
    async function revalidate() {
      if (checking || current.current || document.hidden) return
      checking = true
      try {
        await checkVersion(path,review.version,controller.signal)
      } catch (error) {
        if (controller.signal.aborted || current.current) return
        if (error.status === 401) onExpired()
        else {
          setPdf(null)
          fail(error.message || 'Unable to verify the PDF. Reload the export center and rebuild.')
        }
      } finally { checking = false }
    }
    window.addEventListener('focus',revalidate)
    document.addEventListener('visibilitychange',revalidate)
    return ()=>{
      controller.abort()
      window.removeEventListener('focus',revalidate)
      document.removeEventListener('visibilitychange',revalidate)
    }
  },[pdf,busy,options,path,review.version,onExpired])
  const preview = 'workspaces/'+workspace+'/pmt-reconciliation/'+run+'/history?'
  const comparison = useResource(reconcile ? preview+new URLSearchParams({snapshot,format:'preview'}) : null,onExpired)
  async function build(kind, columns) {
    if (current.current) return false
    const request = new AbortController()
    current.current = request
    setBusy(kind)
    fail('')
    if (kind === 'pdf') setPdf(null)
    try {
      const signal = request.signal
      if (kind === 'download') {
        await checkVersion(path,review.version,signal)
        if (!signal.aborted) saveFile(pdf,'pmt-team-'+run+'.pdf')
        return true
      }
      const params = new URLSearchParams({variant:'route-report',format:kind,version:review.version})
      for (const name of columns || []) params.append('column',name)
      const url = kind === 'package' ? preview+new URLSearchParams({snapshot,format:'package'}) : path+'?'+params
      const response = await fetch('/api/'+url, {signal,cache:'no-store'})
      if (response.status === 401) { onExpired(); return false }
      if (!response.ok) {
        const body = await response.json().catch(()=>({}))
        const error = new Error(body.error || 'Export failed. Review the selected plan and try again.')
        error.status = response.status
        throw error
      }
      const blob = await response.blob()
      const signature = await blob.slice(0,4).text()
      if (kind === 'pdf' ? signature !== '%PDF' : !signature.startsWith('PK')) throw new Error('Invalid export. Reload the schedule and try again.')
      await checkVersion(path,review.version,signal)
      if (signal.aborted) return false
      if (kind === 'pdf') setPdf(blob)
      else saveFile(blob,(kind === 'package' ? 'pmt-reconciliation-' : 'pmt-team-')+run+'.xlsx')
      return true
    } catch(error) {
      if (!request.signal.aborted) {
        if (error.status === 401) onExpired()
        else {
          // Workbook generation can fail independently. A retained PDF still
          // needs a fresh, matching schedule check on every download.
          if (kind === 'download' || [403,404,409].includes(error.status)) setPdf(null)
          fail(error.message)
        }
      }
      return false
    } finally {
      current.current = null
      if (!request.signal.aborted) setBusy('')
    }
  }
  const blocked = !!busy || !review.valid || !review.saved
  return <>
    <p>Published run #{run} · {review.saved} saved stops including completed visits · {review.export_rows} active stops</p>
    {!review.valid && <p role="alert">Resolve duplicate or conflicting stops before exporting the full team.</p>}
    {!review.saved && <p role="status">There are no saved stops to export.</p>}
    {reconcile && <details className="extra-tools">
      <summary>Reconciliation Schedule Exports<SectionHint title="Reconciliation Schedule Exports"/></summary>
      <Select label="Compare with old snapshot" value={snapshot} disabled={!!busy} onChange={setSnapshot}
        options={[{value:'',label:'No snapshot'},...review.snapshots.map(row=>({value:String(row.id),label:'#'+row.id+' · '+row.run_name}))]}/>
      {!review.snapshots.length ? <p>No older snapshots are available.</p> :
        !review.linked_snapshots && <p>Check the cycle and name. No snapshots link directly to this plan.</p>}
      {comparison.data ? <PackagePreview data={comparison.data}/> : <Pending error={comparison.error}/>}
      {reconcile && <Button icon={FileSpreadsheet} disabled={!!busy || !comparison.data?.new} onClick={()=>build('package')}>Export Reconciliation Schedule Package</Button>}
    </details>}
    <div className="team-exports">
      <Button icon={FileSpreadsheet} variant="primary" disabled={blocked} onClick={()=>{ fail(''); configure(true) }}>Download Full Team Excel</Button>
      <Button icon={FileText} disabled={blocked} onClick={()=>build('pdf')}>{busy==='pdf'?'Building PDF…':'Build Full Team PDF'}</Button>
      <ScheduleEmail service="PMT" workspace={workspace} path={path} run={run} onExpired={onExpired} disabled={!!busy || !review.valid}/>
      {pdf && <Button icon={Download} disabled={blocked} onClick={()=>build('download')}>Download Full Team PDF</Button>}

    </div>
    {busy && <p role="status">Preparing export for run #{run}…</p>}
    {failure && !options && <p role="alert">{failure} <Button onClick={reload}>Reload export center</Button></p>}
    {options && <ExcelOptions columns={review.columns} busy={!!busy} failure={failure} close={()=>{configure(false);fail('')}} download={selection=>build('xlsx',selection)}/>}
  </>
}

export default function PmtExportCenter({workspace, initialRun, onExpired, managing, focus}) {
  const enabled = useEnabled()
  const reconcile = enabled('Schedule reconciliation')
  const [revision, refresh] = useState(0)
  const [selected, choose] = useState(initialRun)
  const base = 'workspaces/'+workspace+'/published-schedules'
  const catalog = useResource(base+'?'+new URLSearchParams({catalog:'exports',selected:initialRun,revision}),onExpired)
  const published = catalog.data?.filter(item=>item.status.trim().toLowerCase()==='published') || []
  const run = selected || String(published[0]?.id || '')
  const path = base+'/'+run
  const available = published.some(item=>String(item.id)===run)
  const review = useResource(available ? path+'?variant=active&snapshots='+Number(reconcile)+'&rev='+revision : null,onExpired)
  const reload = () => refresh(value=>value+1)
  useEffect(()=>{
    if(focus && catalog.data) document.getElementById('pmt-downloads')?.scrollIntoView({block:'start'})
  },[focus,catalog.data])
  return <Panel id="pmt-downloads" title="PMT Export Center" subtitle="Full-team files use the selected published schedule for the whole cycle."
    action={<Button onClick={reload}>Refresh exports</Button>}>
    {!catalog.data ? <Pending error={catalog.error}/> : !published.length ? <p>No published schedules are available in this workspace.</p> : <>
      <Select label="New or updated schedule" value={available ? run : ''} disabled={managing} onChange={choose}
        options={[...(!available ? [{value:'',label:'Choose an available schedule'}] : []),...published.map(item=>({
          value:String(item.id),label:'#'+item.id+' · '+item.run_name+' · '+item.cycle_start+' to '+item.cycle_end
        }))]}/>
      {managing && <p>The published plan selector in the schedule manager controls this export.</p>}
      {!available ? <p role="alert">This selection is no longer available. Choose a published schedule.</p> :
        !review.data ? <Pending error={review.error}/> :
        <Actions key={path+review.data.version} workspace={workspace} path={path} run={run} review={review.data} reconcile={reconcile} onExpired={onExpired} reload={reload}/>}
    </>}
  </Panel>
}
