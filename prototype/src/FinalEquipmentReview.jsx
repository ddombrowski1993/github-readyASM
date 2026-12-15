import React, { useState } from 'react'
import { useEnabled } from './availability'
import { Button, Select } from './ui'
import { Pending, post, useResource } from './live'
import { EquipmentDownloads, Grid, Pager } from './workflows'
import SectionActions from './SectionActions'

const help = <>At month end, choose the original release month and the published schedule. Check the report cutoff and scope before confirming the final source. For example, defer a repair until parts arrive and assign a review date. Decisions hold orders for review. They never add a stop or change the published schedule.</>

export default function FinalEquipmentReview({ navigate, workspace, snapshot, onExpired }) {
  const [open,setOpen] = useState(false)
  return <>
    <Button onClick={() => setOpen(!open)}>{open ? 'Close unfinished stores' : snapshot ? 'Review unfinished stores' : 'Use final equipment report'}</Button>
    {open && <SectionActions title="Unfinished stores" help={help}>
      <Choose navigate={navigate} base={'workspaces/' + workspace} snapshot={snapshot} onExpired={onExpired} />
    </SectionActions>}
  </>
}

function Choose({ navigate, base, snapshot, onExpired }) {
  const reports = useResource(base + '/equipment', onExpired)
  const schedules = useResource(base + '/published-schedules', onExpired)
  const [id,setId] = useState(String(snapshot?.id || ''))
  const [run,setRun] = useState('')
  const [period,setPeriod] = useState('')
  if (!reports.data || !schedules.data) return <Pending error={reports.error || schedules.error} />
  const source = reports.data.find(s => String(s.id) === id) || reports.data[0]
  if (!source) return <p>Import a validated equipment report first.</p>
  const year = source.cycle.slice(0,4)
  const months = Array.from({length:6},(_,i) => year + '-' + String(i + (source.cycle.endsWith('1') ? 1 : 7)).padStart(2,'0'))
  const month = period || months.filter(m => m <= source.date.slice(0,7)).at(-1) || months[0]
  const runs = schedules.data.filter(r => r.status.trim().toLowerCase() === 'published' &&
    r.cycle_start.slice(0,7) <= months[5] && r.cycle_end.slice(0,7) >= months[0])
  const selected = run || String(runs[0]?.id || '')
  const path = base + '/pmt-carryover/' + selected + '/equipment/' + source.id + '?month=' + month
  return <>
    <div className="filterbar">
      <Select label="Evidence snapshot" value={String(source.id)} options={reports.data.map(s => ({
        value:String(s.id),label:s.cycle + ' · ' + s.label + ' · ' + s.date + ' #' + s.id
      }))} onChange={value => { setId(value); setPeriod(''); setRun('') }} />
      <Select label="Original release month" options={months} value={month} onChange={setPeriod} />
      {!!runs.length && <Select label="Published PMT schedule" options={runs.map(r => ({
        value:String(r.id),label:'#' + r.id + ' · ' + r.run_name
      }))} value={selected} onChange={setRun} />}
    </div>
    {selected ? <Review navigate={navigate} key={path} path={path} onExpired={onExpired} /> : <p>No published schedule for this cycle.</p>}
  </>
}

function ReviewTable({ rows, columns }) {
  const [page,setPage] = useState(1)
  return <>
    <Pager page={page} setPage={setPage} total={rows.length} />
    <Grid rows={rows.slice((page-1)*25,page*25)} columns={columns} />
  </>
}

function Review({ navigate, path, onExpired }) {
  const enabled = useEnabled()
  const [rev,refresh] = useState(0)
  const {data,error} = useResource(path + '&rev=' + rev,onExpired)
  const [busy,setBusy] = useState(false)
  const [message,setMessage] = useState('')
  const [page,setPage] = useState(1)
  const [search,setSearch] = useState('')
  if (!data) return <Pending error={error} />
  const {source,rows,warnings} = data
  const filtered = rows.filter(r => String(r.store).includes(search.trim()))
  async function save(values) {
    setBusy(true)
    try {
      await post(path,{...values,revision:data.revision,confirm:true})
      setMessage('Saved. Published schedule unchanged.')
      refresh(n => n+1)
    } catch (e) { setMessage(e.message) }
    finally { setBusy(false) }
  }
  return <>
    <h4>{data.final ? 'Final' : 'Provisional'} · {source.scope} · {source.label}</h4>
    <p>{source.file} through {source.date} · Uploaded {source.uploaded}. Coverage start unavailable.</p>
    <p>Release totals · {data.totals.closed} of {data.totals.eligible} eligible orders complete · {data.totals.open} open · {data.totals.unknown} unknown · {data.totals.cancelled} canceled · {data.totals.completion==null ? 'Percentage unavailable' : (100*data.totals.completion).toFixed(1)+'%'}</p>
    <p>Counts include all distinct orders in the selected release, including stores outside this run. Unknown release dates are separate.</p>
    <p>{rows.length} visits · {data.missing} without reporting · {data.unknown_release} unknown releases · {data.duplicates} duplicate rows · {data.backlog} in schedule backlog</p>
    {warnings.map(w => <p key={w} role="alert">{w}</p>)}
    {!data.final && !warnings.length && <Button disabled={busy} onClick={() => {
      if (window.confirm('Use report #' + source.id + ' as final for ' + source.label + ' · ' + data.period + '? Prior decisions may need review. No visit will be scheduled.')) save({action:'Final'})
    }}>Confirm final source</Button>}
    <p role="status">{message}</p>
    <EquipmentDownloads query={path} parts={data.parts} label="unfinished stores" />
    {!!data.history.length && <details><summary>Decision history · {data.history.length}</summary><ReviewTable rows={data.history} columns={{
      recorded:'Recorded',actor:'Reviewer',action:'Decision',snapshot:'Snapshot',run:'Run',store:'Store',orders:'Orders',
      reason:'Reason',responsible:'Responsible',review_date:'Review date',target:'Target visit',destination:'Receiving run'
    }} /></details>}
    {!!data.unmatched.length && <details><summary>{data.unmatched.length} orders unmatched to schedule</summary>
      <p>Never scheduled means no PMT visit appears in the available cycle history. Review these orders separately from scheduled returns.</p>
      <ReviewTable rows={data.unmatched} columns={{
      store:'Store',wo:'Work order',equipment:'Equipment',status:'Outcome',category:'Schedule coverage',run:'Other run',date:'Visit date'
    }} /></details>}
    <label>Find store <input value={search} onChange={e => { setSearch(e.target.value); setPage(1) }} /></label>
    <Pager page={page} setPage={setPage} total={filtered.length} />
    {filtered.slice((page-1)*25,page*25).map(r => <details className="panel" key={data.revision + r.visit}>
      <summary>Store {r.store} · {r.decision}{r.due && ' · Review due'} · {r.closed} of {r.eligible} eligible complete · {r.completion == null ? 'Percentage unavailable' : (100*r.completion).toFixed(1)+'%'} · {r.open} open · {r.unknown} unknown</summary>
      <p>{r.technician} · Original {r.monthly ? r.original.slice(0,7) : r.original} · Scheduled {r.monthly ? r.scheduled.slice(0,7) : r.scheduled} · Owner {r.owner || 'unassigned'}</p>
      <p>{r.released} released · {r.cancelled} canceled · {r.reopened} reopened · {r.reason || r.category}</p>
      {r.visits.map(v => <p key={v.id}>Run #{v.run} · Visit #{v.id} · {v.date} · {v.technician} · {v.status}</p>)}
      {!!r.next_cycle_visits.length && <>
        <p>Next release cycle · These visits do not confirm coverage of {data.period} orders. Drafts are for review only.</p>
        {r.next_cycle_visits.map(v => <p key={v.id}>{v.state} run #{v.run} · Visit #{v.id} · {v.date} · {v.technician || 'Unassigned'} · {v.status}</p>)}
      </>}
      <p>{!r.visits.length && !r.next_cycle_visits.length && 'No later PMT visit found through the next release cycle. '}Extra travel estimate unavailable.</p>
      {r.outstanding.map(o => <p key={o.wo}>{o.wo} · {o.equipment} · {o.status} · Report #{o.source} as of {source.date}</p>)}
      {!!r.unknown_orders.length && <p>Check evidence for {r.unknown_orders.join(', ')}</p>}
      {r.previous && <p>Last review by {r.actor} · {r.previous.reason} {r.previous.responsible} {r.previous.review_date}</p>}
      {r.original_run && <p>Review the decision in original run #{r.original_run}. This stop cannot replace its history.</p>}
      {!r.original_run && r.stale && r.previous?.applied && !r.correction && <p role="alert">
        Check the linked visit before dispatch. {data.final ? 'Verify the outstanding orders, visit status, dates and protections.' : 'Confirm the corrected final source to review next steps.'}
      </p>}
      {r.previous?.applied && <p>Run #{r.previous.applied.run} · Linked visit #{r.previous.target} · {r.previous.applied.technician} · {r.previous.applied.date} · {r.previous.applied.orders.join(', ')}</p>}
      {r.decision==='Scheduled orders' && navigate && enabled('Published schedules') &&
        <Button onClick={()=>navigate('Published schedules',String(r.previous.applied.run),{route:{
          progress:true,employee:String(r.previous.applied.employee),snapshot:String(r.receiving_snapshot || r.previous.applied.receiving_snapshot || source.id),
          start:r.previous.applied.monthly ? r.previous.applied.date.slice(0,7)+'-01' : r.previous.applied.date,
          end:r.previous.applied.monthly ? new Date(Date.UTC(Number(r.previous.applied.date.slice(0,4)),Number(r.previous.applied.date.slice(5,7)),0)).toISOString().slice(0,10) : r.previous.applied.date
        }})}>Review receiving route</Button>}
      {data.final && !warnings.length && enabled('Schedule reconciliation') && enabled('PMT Monthly Scheduler') &&
        (r.correction || ['Approved carryover','Add to existing visit'].includes(r.decision)) &&
        <Revision row={r} path={path} data={data} busy={busy} setBusy={setBusy} onSaved={id => {
          setMessage('Published schedule revised · Visit #' + id)
          refresh(n => n+1)
        }} />}
      {data.final && !r.original_run && !warnings.length && r.category !== 'Complete' && !(r.previous?.applied && r.visits.length) && <Decision row={r} busy={busy} save={save} />}
    </details>)}
  </>
}

function Decision({ row, busy, save }) {
  const [action,setAction] = useState('Investigate')
  const choices = [{value:'Investigate',label:'Check reporting evidence'}]
  if (row.category === 'Scheduled but unfinished') {
    choices.push({value:'Deferred',label:'Defer and review later'})
    if (!row.visits.length) choices.push({value:'Return',label:'Schedule separate return'})
    if (row.next_match) choices.push({value:'Combine',label:'Add to existing visit · '+row.next_match.date})
    if (row.visits.length === 1 && row.visits[0].available) choices.push({value:'Combine',label:'Add to existing visit'})
  }
  return <form onSubmit={e => {
    e.preventDefault()
    save({...Object.fromEntries(new FormData(e.currentTarget)),action,store:row.store_id,
      ...(action==='Combine' && row.next_match && {target:row.next_match.id})})
  }}>
    <div className="filterbar">
      <Select label="Review decision" options={choices} value={action} onChange={setAction} />
      <label>Reason <input required name="reason" maxLength={1000} /></label>
      {action === 'Deferred' && <>
        <label>Responsible person <input required name="responsible" maxLength={160} /></label>
        <label>Review date <input required name="review_date" type="date" /></label>
      </>}
    </div>
    {action==='Combine' && row.next_match && <p>Keep visit #{row.next_match.id} and its existing orders · {row.next_match.retained.join(', ')} · Report #{row.next_match.snapshot} as of {row.next_match.as_of}</p>}
    <p>Saving records the decision only. Changes to visits require a separate schedule revision.</p>
    <Button type="submit" disabled={busy}>Save review decision</Button>
  </form>
}

function Revision({ row, path, data, busy, setBusy, onSaved }) {
  const [month,setMonth] = useState('')
  const [destination,choose] = useState(String(data.destinations.find(d=>d.id===data.run)?.id || ''))
  const route=data.destinations.find(d=>String(d.id)===destination)
  const monthly=route?.monthly
  const carryForward = !!month && month.slice(0,7)>data.release_end.slice(0,7)
  const blocked = carryForward && row.next_cycle_visits.length > 0
  const [preview,setPreview] = useState(null)
  const [confirmed,setConfirmed] = useState(false)
  const [error,setError] = useState('')
  const [reason,setReason] = useState('')
  const correction = row.correction
  const combine = correction || row.decision === 'Add to existing visit'
  async function revise(confirm) {
    setBusy(true)
    setError('')
    try {
      const result = await post(path.replace('?', '/revision?'), {
        store:row.store_id, ...(combine && row.previous?.next_match && {carry_forward:true}), ...(correction && {correction,reason}), ...(!combine && {destination:Number(destination),carry_forward:carryForward,...(monthly ? {month} : {date:month})}), revision:data.revision, confirm, signature:preview?.signature,
      })
      if (result.saved) onSaved(result.target)
      else setPreview(result)
    } catch (problem) {
      setError(problem.message)
      setPreview(null)
    } finally { setBusy(false); setConfirmed(false) }
  }
  const plan = preview?.proposal
  return <SectionActions title={correction || (combine?'Review existing visit':!route?'Choose a return schedule':monthly?'Revise monthly schedule':'Revise dated schedule')}
    help="Preview the approved orders against current ownership, capacity and other visits. One open order can join a verified stop in this or the following cycle. Keep each release and its report separate when reviewing the orders. Check the receiving run before applying. Only that run gets a recovery snapshot and route update. Earlier visits and territory assignments stay unchanged.">
    {correction && <>
      <p>{correction==='Withdraw return' ? 'All linked orders are closed or excluded. Withdraw only the dedicated return. Its original visit and history stay intact.' :
        correction==='Remove order link' ? 'Remove only the completed or excluded orders from this visit. The existing stop keeps its original purpose.' :
        'Recheck these orders on the linked visit. This keeps the existing date and technician without adding another stop.'}</p>
      <label>Correction reason <input value={reason} onChange={e=>setReason(e.target.value)} disabled={busy || !!plan} maxLength={1000}/></label>
    </>}
    {!combine && <Select label="Return schedule" disabled={busy || !!plan} value={destination}
      options={[{value:'',label:'Choose published schedule'},...data.destinations.map(d=>({
        value:String(d.id),label:'#'+d.id+' · '+d.name+' · '+d.start+' to '+d.end
      }))]} onChange={id=>{choose(id);setMonth('');setError('')}}/>}
    {!combine && !data.destinations.length && <p>No published schedule covers a later date in this or the next release cycle.</p>}
    {!combine && route && <label>{monthly?'Return month':'Return date'} <input type={monthly?'month':'date'} max={monthly?route.end.slice(0,7):route.end}
      value={month} disabled={busy || !!plan} onChange={e => setMonth(e.target.value)} /></label>}
    {blocked && <p role="alert">Another visit or draft blocks a separate return next cycle. Review the visits above or choose an eligible date in this cycle.</p>}
    {carryForward && !blocked && <p role="alert">Next cycle · Only the approved {data.period} orders will carry forward. Check the original report separately for this return. Any competing visit blocks the revision.</p>}
    {error && <p role="alert">{error}</p>}
    {!plan ? <Button disabled={busy || blocked || (!combine && !month) || (correction && !reason.trim())} onClick={() => revise(false)}>Preview schedule revision</Button> : <>
      <p>Source run #{plan.source_run} · Revises published run #{plan.run}</p>
      <p>{correction ? correction+' · Visit #'+row.previous.target : plan.existing ? 'Add to visit #' + plan.existing : 'Add one return'} · {plan.technician} · {plan.monthly?plan.date.slice(0,7):plan.date} · Stop {plan.stop}</p>
      <p>{plan.correction ? 'Resolved orders' : 'Outstanding orders only'} · {plan.orders.join(', ')}</p>
      {plan.receiving_snapshot && <p>One visit for both releases · {plan.prior_release} from report #{data.source.id} and {plan.date.slice(0,7)} from report #{plan.receiving_snapshot}</p>}
      {!!plan.retained?.length && <p>Existing release at this stop · {plan.retained.join(', ')}. Holds still apply.</p>}
      {correction && <p>Report #{data.source.id} · {plan.reason}</p>}
      {plan.correction ? <p>{plan.correction==='Withdraw return' ? 'One fewer scheduled visit.' : 'Visit count unchanged.'} A recovery snapshot will be saved.</p> :
        <p>Monthly stops {plan.before} → {plan.after} · Target {plan.limit} · Travel estimate unavailable</p>}
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />Confirm this published schedule revision</label>
      <div className="filterbar">
        <Button disabled={busy} onClick={() => {setPreview(null);setConfirmed(false)}}>Cancel revision</Button>
        <Button variant="primary" disabled={!confirmed || busy} onClick={() => revise(true)}>Apply schedule revision</Button>
      </div>
    </>}
  </SectionActions>
}
