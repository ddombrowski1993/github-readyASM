import {useDraftGuard} from './draftGuard'
import React, {lazy, Suspense, useEffect, useState} from 'react'
import {ArrowDown, ArrowUp, GripVertical} from 'lucide-react'
import {Button,TaskHeading} from './ui'
import {Pending} from './live'
import {shade} from './assignmentLayer'

const GeographicMap = lazy(()=>import('./GeographicMap'))
const miles = n => n == null ? 'Unavailable' : n.toFixed(1)+' mi'
const names = {recommended:'Recommended Route',reverse:'Reverse Route',custom:'Custom Route'}

function Comparison({result}) {
  return <>
    <div className="table-wrap"><table><thead><tr>
      <th>Route</th><th>Stops</th><th>From home</th><th>Between stores</th><th>Return home</th><th>Total</th>
    </tr></thead><tbody>{[['Original',result.before],['Preview',result.after]].map(([title,row])=>
      <tr key={title}><th scope="row">{title}</th><td>{row.stores}</td><td>{miles(row.outbound)}</td>
        <td>{miles(row.between)}</td><td>{miles(row.returning)}</td><td>{miles(row.total)}</td></tr>)}</tbody></table></div>
    <p className="thresholds">Straight-line estimates for a single cycle with one departure and return. Road mileage and travel time are unavailable.
      {result.difference != null && <> Change in {result.compared==='total'?'total':'store-to-store'} distance · {miles(result.difference)}
        {result.percent == null ? ' · percentage unavailable' : ' · '+result.percent+'%'}</>}</p>
    {result.conflicts.map((issue,index)=><p role="alert" key={index}>{issue}</p>)}
  </>
}

export function TeamRouteReview({monthly, preview, busy, problem, save, close}) {
  const dialog = React.useRef(null)
  const [confirmed, confirm] = useState(false)
  useEffect(()=>{
    const element=dialog.current
    element.showModal()
    return ()=>element.close()
  },[])
  const rows=new Map(preview.draft.map(row=>[row.store_id,row]))
  return <dialog className="excel-options" aria-labelledby="team-order-title" ref={dialog}
    onCancel={event=>{event.preventDefault();if(!busy) close()}}>
    <h2 id="team-order-title">Review all routes</h2>
    <p>{preview.restore?'Restore the original recommendations':'Reverse each original recommendation'} for {preview.route_comparisons.length} technicians.
      This replaces saved custom orders in the draft. Published schedules and live assignments stay unchanged.</p>
    {preview.route_comparisons.map(result=><section key={result.employee_id}>
      <h3>{rows.get(result.stores[0]).technician}</h3>
      <Comparison result={result}/>
      <details><summary>Proposed monthly order · {result.stores.length} stores</summary>
        <ol>{result.stores.map(id=>{
          const row=rows.get(id)
          return <li key={id}>{row.schedule_date.slice(0,monthly ? 7 : 10)} · Store {row.store_number}</li>
        })}</ol>
      </details>
    </section>)}
    <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={event=>confirm(event.target.checked)}/>
      Replace all route choices in this draft</label>
    {problem && <p role="alert">{problem}</p>}
    <div className="filterbar">
      <Button disabled={busy || !confirmed} variant="primary" onClick={save}>Confirm and save all routes</Button>
      <Button disabled={busy} onClick={close}>Cancel team preview</Button>
    </div>
  </dialog>
}

export default function PmtSequence({monthly, rows, owner, choice, target, pending, persisted, begin, preview, save, cancel, busy}) {
  const id = Number(owner)
  const [previous, undo] = useState([])
  const [future, redo] = useState([])
  const [highlight, select] = useState(null)
  const [result, setResult] = useState(null)
  const [failure, fail] = useState('')
  const [completing, setCompleting] = useState(false)
  const [showBase, setShowBase] = useState(false)
  const frozen = busy || completing
  const custom = pending?.mode === 'custom'
  const active = choice?.mode || 'recommended'
  const current = rows.map(row=>row.store_id)
  const original = choice?.recommended || current
  const byId = new Map(rows.map(row=>[row.store_id,row]))
  const ids = custom ? pending.stores : pending?.mode==='reverse' ? [...original].reverse() : original
  const order = new Map(ids.map((key,i)=>[key,i]))
  const remaining = rows.filter(row=>!order.has(row.store_id))
  const locks = pending?.locked || choice?.locked || []
  const months = [...new Set(rows.map(row=>row.month))]
  const color = row => order.has(row.id) ? shade(months.indexOf(rows[order.get(row.id)].month)) : '#475569'
  const points = rows.map(row=>({...row,id:row.store_id}))
  const lines = ids.slice(1).map((key,i)=>[byId.get(ids[i]),byId.get(key)].map(row=>[row.longitude,row.latitude]))
  const hasHome = Number.isFinite(rows[0]?.home_latitude) && Number.isFinite(rows[0]?.home_longitude)
  const base = {name:rows[0].technician,latitude:rows[0].home_latitude,longitude:rows[0].home_longitude}
  function update(next, record=true) {
    if (record) { undo(history=>[...history.slice(-49),pending]); redo([]) }
    setResult(null)
    fail('')
    begin(next)
  }
  function open(mode) {
    undo([]); redo([]); select(null)
    update({employee_id:id,mode,locked:locks,...(mode==='custom' ? {stores:current} : {})},false)
  }
  function edit(stores) { update({...pending,stores}) }
  function move(from,to) {
    if (frozen || !Number.isInteger(from) || from<0 || from>=ids.length || to<0 || to>=ids.length || from===to) return
    const copy=[...ids]
    copy.splice(to,0,...copy.splice(from,1))
    edit(copy)
  }
  function pick(key) {
    if (frozen) return
    select(key)
    if (custom && !order.has(key)) edit([...ids,key])
    else document.getElementById('draft-stop-'+key)?.scrollIntoView({block:'nearest'})
  }
  useEffect(()=>{
    if (!pending) return
    const controller = new AbortController()
    const timer = setTimeout(()=>{
      preview(pending,controller.signal).then(data=>{if (!controller.signal.aborted) setResult(data)})
        .catch(error=>{if (!controller.signal.aborted) fail(error.message)})
    },180)
    return ()=>{clearTimeout(timer);controller.abort()}
  },[pending])
  useDraftGuard(()=>!!pending && !persisted)
  async function finish() {
    setCompleting(true)
    try { const data=await preview({...pending,complete:true}); edit(data.stores) }
    catch(error) { fail(error.message) }
    finally { setCompleting(false) }
  }
  return <section className="technician-route" aria-label="Technician route">
    <TaskHeading title={base.name+' · '+names[active]} help="Compare Recommended Route with Reverse Route or set the order yourself using Custom Route. For example, start at the far end of a territory. Check locked stops before applying the sequence. Distances are straight-line estimates. Publication is separate."/>
    <p>{rows.length} scheduled stops · {target} per month · {months.length} scheduled months ·
      {' '}{rows[0].store_number} → {rows.at(-1).store_number}</p>
    {!pending ? <div className="filterbar">
      <Button disabled={busy} aria-pressed={active==='recommended'} onClick={()=>open('recommended')}>Recommended Route</Button>
      <Button disabled={busy} aria-pressed={active==='reverse'} onClick={()=>open(active==='reverse'?'recommended':'reverse')}>Reverse Route</Button>
      <Button disabled={busy} aria-pressed={active==='custom'} onClick={()=>open('custom')}>Custom Route</Button>
      <Button disabled={busy || active==='recommended'} onClick={()=>open('recommended')}>Restore Original Route</Button>
    </div> : <>
      <h4>{names[pending.mode]} preview · {ids.length} sequenced · {remaining.length} remaining</h4>
      {!!ids.length && <p>Preview starts at store {byId.get(ids[0]).store_number} · {remaining.length ? 'Last chosen' : 'Final stop'} at store {byId.get(ids.at(-1)).store_number}</p>}
      {completing && <p role="status">Completing the route from your chosen stops…</p>}
      <fieldset disabled={frozen} inert={frozen ? '' : undefined} className="route-tools">
        {custom && <div className="filterbar">
          <Button onClick={()=>{if (!ids.length || window.confirm('Clear the proposed sequence and return all stops to remaining work?')) edit([])}}>
            {previous.length ? 'Clear sequence' : 'Start From Scratch'}</Button>
          <Button onClick={()=>edit(original)}>Modify Recommended Route</Button>
          <Button disabled={!previous.length} onClick={()=>{redo([...future,pending]);update(previous.at(-1),false);undo(previous.slice(0,-1))}}>Undo</Button>
          <Button disabled={!future.length} onClick={()=>{undo([...previous,pending]);update(future.at(-1),false);redo(future.slice(0,-1))}}>Redo</Button>
          <Button disabled={ids.length<2} onClick={()=>edit([...ids].reverse())}>Reverse custom route</Button>
          <Button disabled={!remaining.length} onClick={finish}>{completing?'Completing…':'Automatically Complete Remaining Route'}</Button>
        </div>}
        <p>Dashed lines show proposed stop order. {custom && 'Pick unnumbered stores on the map or use the list to add them.'}</p>
        {hasHome && <label className="checkbox-row"><input type="checkbox" checked={showBase} onChange={e=>setShowBase(e.target.checked)}/>Show technician base</label>}
        <div className="map-legend">{months.map((month,i)=><span key={month}><i style={{background:shade(i)}}/>{month}</span>)}</div>
        <Suspense fallback={<Pending/>}><GeographicMap title="Proposed PMT route" stores={points} fitKey={'route-'+id}
          routes={lines} routeColors={lines.map((_,i)=>color({id:ids[i+1]}))}
          bases={showBase && hasHome ? [base] : []} colorFor={color} selected={highlight==null?[]:[highlight]}
          numberFor={row=>order.has(row.id)?order.get(row.id)+1:null} selectOnMarker stopPopup onStore={pick}
          describe={row=>{
            const i=order.get(row.id), slot=rows[i]
            return [base.name,slot ? 'Stop '+(i+1)+' · '+slot.month+(monthly ? '' : ' · '+slot.schedule_date.slice(0,10)) : 'Remaining',
              i===0 && 'First stop', i===ids.length-1 && !remaining.length && 'Final stop',
              row.address || row.store_address,row.city || row.store_city,row.state || row.store_state,row.status,(row.imported_carryover || row.front_of_line_carryover) && 'Carryover'].filter(Boolean)
          }}/>
        </Suspense>
        {failure ? <p role="alert">{failure}</p> : result ? <Comparison result={result}/> : <p role="status">Checking the sequence and travel…</p>}
        {custom && !!remaining.length && <div className="planning-store-list">
          {remaining.map(row=><Button key={row.store_id} onClick={()=>pick(row.store_id)}>Add store {row.store_number} · {row.city} {row.state}</Button>)}
        </div>}
        <ol className="priority-stops route-order">{ids.map((key,i)=>{
          const row=byId.get(key), slot=rows[i]
          return <li key={key} id={'draft-stop-'+key} draggable={custom && !frozen}
            onDragStart={e=>e.dataTransfer.setData('application/x-pmt-sequence',String(i))}
            onDragOver={e=>{if(custom && !frozen)e.preventDefault()}} onDrop={e=>{
              e.preventDefault()
              const from=e.dataTransfer.getData('application/x-pmt-sequence')
              if(custom && from!=='')move(Number(from),i)
            }}>
            {custom && <GripVertical size={16}/>}
            <Button aria-pressed={highlight===key} onClick={()=>pick(key)}>{i+1}. Store {row.store_number} · {row.city} {row.state}</Button>
            <span>{slot.month}{!monthly && ' · '+slot.schedule_date.slice(0,10)} · {i===0?'Start':miles(result?.rows[i]?.cycle_leg)}</span>
            {custom && <>
              <Button aria-label={'Move '+row.store_number+' up'} icon={ArrowUp} disabled={!i} onClick={()=>move(i,i-1)}/>
              <Button aria-label={'Move '+row.store_number+' down'} icon={ArrowDown} disabled={i===ids.length-1} onClick={()=>move(i,i+1)}/>
              <Button aria-label={'Remove '+row.store_number+' from sequence'} onClick={()=>edit(ids.filter(value=>value!==key))}>Remove</Button>
              <label className="checkbox-row"><input type="checkbox" checked={locks.includes(key)} onChange={e=>update({...pending,locked:e.target.checked?[...locks,key]:locks.filter(v=>v!==key)})}/>Lock original position</label>
            </>}
          </li>
        })}</ol>
        <div className="filterbar">
          {custom && <Button disabled={!result || !!failure} onClick={()=>save(pending,true)}>Save work in progress</Button>}
          <Button variant="primary" disabled={!result || !!failure || !!remaining.length || !!result?.conflicts.length}
            onClick={()=>save({...pending,stores:ids})}>Apply and save route</Button>
          <Button onClick={()=>{if(!custom || window.confirm('Close this preview? Unsaved route changes will be discarded. Previously saved work stays available on reload.')) cancel()}}>Cancel preview</Button>
        </div>
      </fieldset>
    </>}
  </section>
}
