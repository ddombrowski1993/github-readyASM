import React, { useEffect, useRef, useState } from 'react'
import { Button, Select } from './ui'
import { api, Pending, useResource } from './live'
import { EquipmentDownloads, Grid, Pager } from './workflows'
import PmtSavedMap from './PmtSavedMap'
import SectionActions from './SectionActions'

const badges = { Complete:'✓', 'Partly complete':'◐', 'No completions':'○', 'Check evidence':'?', 'No applicable work':'–' }
const help = <>Use this view before a field visit. Choose a report and select a stop to inspect its orders.
  For example, a store with 11 of 12 orders complete stays visible with the open order.
  Filters leave the published schedule, credit and original downloads unchanged. Check uncertain evidence before dispatch.</>

function ReassignmentHistory({ visit }) {
  const moves = visit.reassignments
  if (!moves?.length) return null
  const person = (name, id) => (name || 'Unknown') + (id ? ' · PMT #' + id : '')
  return <details>
    <summary>Reassignment history · {moves.length}</summary>
    <p>Visit #{visit.schedule_item_id} in approval order. Moving a visit does not transfer completion credit.</p>
    <ol>{moves.map((move, index) => <li key={index}>
      <strong>Effective {move.effective || 'date unavailable'}</strong>
      <p>{person(move.technician, move.departing)} → {person(move.replacement, move.owner)}</p>
      <p>Stop {move.stop ?? 'unknown'} → {move.proposed_stop ?? 'unknown'}</p>
      <p>{move.source ? 'Equipment report #' + move.source + (move.source_date ? ' · As of ' + move.source_date : '')
        : 'No equipment report recorded'}</p>
      <p>{move.snapshot_run && move.snapshot_visit
        ? 'Schedule snapshot #' + move.snapshot_run + ' · Archived visit #' + move.snapshot_visit
        : 'Archived visit reference unavailable'}</p>
    </li>)}</ol>
  </details>
}

function Visits({ rows, scope, fitKey, mode, source, viewRef }) {
  const prior = viewRef.current.source===source.id ? viewRef.current : null
  const [page, setPage] = useState(prior?.page || 1)
  const [id, setId] = useState(prior?.id ?? null)
  useEffect(()=>{
    Object.assign(viewRef.current,{source:source.id,page,id})
  },[source.id,page,id,viewRef])
  const orderKey = (row, order) => row.store_id + '/' + order.wo
  const represented = new Set(rows.flatMap(row => row.outstanding.map(o => orderKey(row, o))))
  const visible = rows.filter(row => mode === 'Full schedule' || (mode === 'Completed') === (row.progress === 'Complete')
    || (mode==='Remaining work' && row.other_work?.some(o=>!represented.has(orderKey(row, o)))))
    .map(row => mode === 'Remaining work' && row.progress === 'Complete' ? {...row, contextOnly:true} : row)
  const outside = new Set(visible.flatMap(row=>(row.other_work||[]).filter(o=>!represented.has(orderKey(row, o))).map(o=>orderKey(row, o))))
  const selected = visible.find(row => row.schedule_item_id === id)
  function select(value) {
    setId(value)
    setPage(1 + Math.floor(visible.findIndex(row => row.schedule_item_id === value) / 25))
  }
  const current = Math.min(page, Math.ceil(visible.length / 25) || 1)
  const open = new Set(visible.flatMap(row => row.outstanding.filter(order => ['Accepted','Work In Progress'].includes(order.status)).map(order => order.wo)))
  const storeCount = new Set(visible.map(row=>row.store_id)).size
  const count = visible.filter(row => row.progress === 'Check evidence').length
  if (!rows.length) return <p>No visits match these dates and technician.</p>
  if (!visible.length) return <p>{mode === 'Completed' ? 'No confirmed complete visits.' : 'All selected visits are confirmed complete.'}</p>
  return <>
    <p role="status">{storeCount} store{storeCount===1?'':'s'} · {visible.length} visit{visible.length===1?'':'s'} · {count} to check</p>
    <p>{open.size} distinct open work order{open.size===1?'':'s'}</p>
    {outside.size>0 && <p role="status">↗ {outside.size} other {outside.size===1?'order':'orders'} at these stores outside the selected visits. Review separately. These orders are excluded from this route.</p>}
    <p>{Object.entries(badges).map(([key, badge]) => badge + ' ' + key).join('   ·   ')}</p>
    <PmtSavedMap viewRef={viewRef} title="PMT equipment progress" rows={visible} scope={scope} fitKey={fitKey}
      badges={badges} selected={selected ? [id] : []} onStore={select} />
    {selected && <div className="task-help" aria-live="polite">
      <strong>Store {selected.store_number} · {selected.store_progress || selected.progress}</strong>
      {selected.other_work && <>
        <p>This visit · {selected.progress} · Other work at store</p>
        {selected.other_work.map(o=><p key={o.wo}>{o.release || 'Unknown release'} · {o.wo} · {o.equipment} · {o.status} · Reported for {o.technician}</p>)}
        {selected.receiving_visit && <p>Receiving visit · Run #{selected.receiving_visit.run} · {selected.receiving_visit.date.slice(0,7)} · {selected.receiving_visit.technician}</p>}
      </>}
      <p>{[selected.address, selected.city, selected.state].filter(Boolean).join(', ')} · Scheduled for {selected.technician} · Current owner {selected.assigned_technician || 'unknown'}</p>
      {selected.prior_technician && <p>Before reassignment · {selected.prior_technician}</p>}
      <ReassignmentHistory key={selected.schedule_item_id} visit={selected}/>
      <p>Original month {(selected.original_schedule_date || selected.schedule_date).slice(0,7)} · Released {selected.releases.join(', ') || 'unknown'} · {source.file} · As of {source.date}</p>
      <p>{selected.closed} confirmed complete · {selected.open} open · {selected.unknown} unknown · {selected.cancelled} cancelled</p>
      {selected.reason && <p>{selected.reason}</p>}
      {selected.periods.map(p=><p key={p.month}>{p.month} · {p.progress} · {p.closed} confirmed complete · {p.open} open · {p.unknown} unknown</p>)}
      {selected.next_visit && <p>Next scheduled visit · {selected.next_visit.date} · {selected.next_visit.technician || 'Unassigned'} · Run #{selected.next_visit.run} · Verify which orders it covers.</p>}
      {selected.outstanding.map(order => <p key={order.wo}>{order.wo} · {order.equipment} · {order.status} · {order.technician} · {order.release || 'Unknown release'} · {selected.final_periods.includes(order.release) ? 'Final' : 'Provisional'} {order.action}
        {order.expected_release && <> · Approved release {order.expected_release} differs from this report</>}
        {order.source !== source.id && <> · Last seen {order.last_seen} in report #{order.source}</>}</p>)}
    </div>}
    {visible.slice(25*(current-1),25*current).map(row =>
      <div className={'progress-visit' + (selected === row ? ' chosen' : '')} key={row.schedule_item_id}>
        <Button aria-pressed={selected === row} onClick={() => select(row.schedule_item_id)}>Store {row.store_number} · Stop {row.sequence_number}</Button>
        <strong>{badges[row.progress]} {row.other_work?'Visit · ':''}{row.progress}</strong>
        {row.other_work && <span>↗ Other work at store · {row.other_work.length} · Store {row.store_progress}</span>}
        {row.actions.length>0 && <span>{row.actions.join(' · ')}</span>}
        <span>{row.technician} · {row.schedule_date.slice(0,10)}</span>
        <span>{row.completion == null ? row.reason || 'No eligible orders' : row.closed + '/' + row.eligible + ' orders complete'}</span>
      </div>)}
    {visible.length > 25 && <Pager page={current} setPage={setPage} total={visible.length} allowJump />}
  </>
}

function RouteOrders({ orders }) {
  const [page,setPage] = useState(1)
  const label = order => [order.wo,order.equipment].filter(Boolean).join(' · ')
  if (orders.length===1) return label(orders[0])
  return <details>
    <summary>{orders.length} orders</summary>
    {orders.slice((page-1)*25,page*25).map(order=><div key={order.wo}>{label(order)}</div>)}
    {orders.length>25 && <Pager page={page} setPage={setPage} total={orders.length} allowJump/>}
  </details>
}

function Dispatch({ query, onExpired, stale }) {
  const [preview,setPreview] = useState(0)
  const {data,error} = useResource(preview ? query + '&preview=' + preview : null,onExpired)
  const columns = {store:'Store',technician:'Technician',scheduled:'Scheduled',original_stop:'Original stop'}
  const held = data?.visits.flatMap(visit=>visit.held.map(order=>({
    id:JSON.stringify([visit.visit,order.wo]),store:visit.store,scheduled:visit.scheduled,...order
  }))) || []
  return <>
    <Button variant="primary" disabled={stale} onClick={() => setPreview(preview+1)}>{preview ? 'Refresh route preview' : 'Download updated route'}</Button>
    {preview > 0 && (data ? <SectionActions title="Updated route preview"
      help="Check included visits and exclusions before downloading. This filtered copy retains planned dates and order. It never publishes a change or sends a message. A past visit with one open order needs a return decision.">
      <p>{data.context}</p>
      <h4>{data.excluded.length} excluded {data.excluded.length===1?'visit':'visits'}</h4>
      {!!data.excluded.length && <Grid id="visit" rows={data.excluded} columns={{...columns,reason:'Reason'}}/>}
      {data.visits.length ? <>
        {!!held.length && <section aria-label="Orders held at included visits">
          <h4>{held.length} {held.length===1?'order':'orders'} held at included visits</h4>
          <p>These orders need review and stay out of the downloaded route.</p>
          <Grid id="id" rows={held} columns={{store:'Store',scheduled:'Scheduled',wo:'Order',equipment:'Equipment',reason:'Reason'}}/>
        </section>}
        <h4>{data.visits.length} included {data.visits.length===1?'visit':'visits'}</h4>
        <Grid id="visit" rows={data.visits.map(visit=>({...visit,work:<RouteOrders orders={visit.included}/>}))}
          columns={{...columns,remaining_stop:'Remaining stop',work:'Orders on route'}}/>
        {!stale && <><EquipmentDownloads parts={data.parts} query={query} label="updated route" />
        <a className="button secondary" href={'/api/' + query + '&format=html&review=' + data.parts.review}>Download updated route HTML</a></>}
      </> : <p>No confirmed actionable visits. Check exclusions and the original schedule before dispatch.</p>}
      <Button onClick={() => setPreview(0)}>Close route preview</Button>
    </SectionActions> : <Pending error={error}/>)}
  </>
}

function Checklist({ query, onExpired, stale }) {
  const [review, setReview] = useState(0)
  const {data,error} = useResource(review ? query + '&reviewNumber=' + review : null, onExpired)
  return <>
    <Button disabled={stale} onClick={() => setReview(review+1)}>{review ? 'Refresh remaining work report' : 'Remaining work report'}</Button>
    {review > 0 && (data ? <>
      <p>{data.context}</p>
      <p>Manager checklist · {Object.entries(data.groups).map(([name,n]) => name + ' (' + n + ')').join(' · ') || 'No unresolved rows'}</p>
      {!stale && <EquipmentDownloads query={query} parts={data.parts} label="remaining work" />}
    </> : <Pending error={error} />)}
  </>
}

export default function RemainingWork({ viewRef, run, path, range, employee, onExpired, navigate, snapshot, setSnapshot, report, clearReport }) {
  const [mode, setMode] = useState(viewRef.current.mode || (report.previous?'Full schedule':'Remaining work'))
  const [timing,setTiming]=useState(viewRef.current.timing || '')
  useEffect(()=>{
    Object.assign(viewRef.current,{mode,timing})
  },[viewRef,mode,timing])
  const [refresh, setRefresh] = useState(0)
  const filters = Object.fromEntries(Object.entries(report).map(([key,value])=>['report_'+key,value]))
  const { data, error } = useResource(path + '/progress?' + new URLSearchParams({snapshot,refresh,...filters}), onExpired)
  const reviewing = useRef(false)
  const [outdated,setOutdated] = useState(null)
  const stale = !!data && outdated === data
  useEffect(() => {
    reviewing.current = false
    if (!data || stale) return
    const controller = new AbortController()
    const {signal} = controller
    const versions = data.sources.map(s=>s.id).join(',')
    const linked = [...new Set(data.sources.map(s=>s.linked_snapshot).filter(Boolean))].sort((a,b)=>a-b).join(',')
    let checking = false
    async function check() {
      if (document.hidden || checking) return
      checking = true
      try {
        const result = await api(path+'/progress?versions=1',{signal,cache:'no-store'})
        if (signal.aborted || (result.schedule_version === data.schedule_version &&
          result.ids.join(',') === versions && (result.linked || []).join(',') === linked)) return
        if (snapshot || reviewing.current) setOutdated(data)
        else setRefresh(n=>n+1)
      } catch (error) {
        if (signal.aborted) return
        if (error.status===401) onExpired()
        else setOutdated(data)
      } finally {
        checking = false
      }
    }
    window.addEventListener('focus',check)
    const timer = setInterval(check,60000)
    return () => {
      controller.abort()
      clearInterval(timer)
      window.removeEventListener('focus',check)
    }
  },[data,stale,path,snapshot,onExpired])
  const source = data?.source
  const finalPeriods=[...new Set(data?.rows.flatMap(r=>r.final_periods)||[])].sort()
  const rows = data?.rows.filter(row => (!timing || row[timing]) && (!employee || String(row.employee_id) === employee))
    .map(row => ({ ...row, schedule_date:row.schedule_date.slice(0,row.month_only ? 7 : 10) }))
    .filter(({schedule_date:day}) => (!range.start || day >= range.start.slice(0,day.length)) &&
      (!range.end || day <= range.end.slice(0,day.length)))
  return <SectionActions title="Equipment progress" status={'PMT · Run #' + run.id} help={help}>
    {Object.keys(report).length>0 && <p>Report scope{data?.scope} <Button onClick={clearReport}>Show all stores</Button></p>}
    {stale && <div role="alert">
      Schedule or evidence changed or could not be verified. Downloads are paused. Refresh to replace this review.
      {snapshot && ' Refresh keeps your pinned report.'}
      <Button onClick={()=>setRefresh(n=>n+1)}>Refresh this review</Button>
    </div>}
    {!data ? <><Pending error={error} />{error && <Button onClick={() => {clearReport();setSnapshot('');setRefresh(refresh+1)}}>Reload current evidence</Button>}</> :
      !data.sources.length ? <><p>No compatible equipment report. Use the original schedule or import a report to check progress.</p>
        <Button onClick={() => navigate('equipment')}>Open Equipment Reporting</Button></> : <>
        <div className="filterbar">
          <Select label="Equipment evidence" value={snapshot} onChange={value=>{if(report.previous) clearReport(); setSnapshot(value)}} options={[
            {value:'',label:'Current evidence'},...data.sources.map(s => ({value:String(s.id),label:(s.prior_returns?'Prior returns · ':'')+s.label+' · '+s.cycle+' · '+s.date+' · '+s.file+' #'+s.id}))]} />
          <Select label="Visits to show" value={mode} onChange={setMode} options={['Remaining work','Full schedule','Completed']} />
          <Select label="Visit timing" value={timing} onChange={setTiming} options={[
            {value:'',label:'All selected dates'},{value:'due',label:'Due or overdue'},{value:'earlier',label:'Earlier months'}]}/>
          <Button onClick={() => setRefresh(refresh+1)}>Refresh evidence</Button>
        </div>
        <div onClickCapture={()=>{reviewing.current=true}} onKeyDownCapture={()=>{reviewing.current=true}}>
        {!source ? <p>Choose a report to keep separate cycles and reporting areas distinct.</p> : <>
          {source.prior_returns && <p role="status">Prior-cycle returns only · This report covers linked orders from {source.cycle}. Select the receiving cycle’s report separately for its regular visits.</p>}
          <p>{source.label} · {source.cycle} · As of {source.date} · Uploaded {new Date(source.uploaded).toLocaleString()} · {snapshot ? 'Pinned' : 'Current'} · {source.file} #{source.id}</p>
          <p>Review {data.revision} · {finalPeriods.length?'Final release months · '+finalPeriods.join(', ')+' · Other months provisional':'No final release confirmed in this view'}</p>
          {mode === 'Remaining work' && rows.length > 0 && rows.every(row => row.progress === 'Complete') &&
            <Button onClick={() => setMode('Completed')}>View completed</Button>}
          <div className="remaining-actions">
          {data.current ? <Dispatch stale={stale} key={source.id + ':' + refresh} onExpired={onExpired}
            query={path + '/progress?' + new URLSearchParams({snapshot, ...filters, ...range, employee, timing, revision:data.revision, dispatch:1})} />
            : <p>Historical evidence is for review only. Choose current evidence to download a route.</p>}
          <Checklist stale={stale} key={source.id + ':' + refresh} onExpired={onExpired}
            query={path + '/progress?' + new URLSearchParams({snapshot, ...filters, ...range, employee, timing, revision:data.revision, checklist:1})} />
          </div>
          <Visits viewRef={viewRef} key={source.id} rows={rows} source={source} scope={data.rows} mode={mode} fitKey={run.id} />
        </>}
        </div>
      </>}
  </SectionActions>
}
