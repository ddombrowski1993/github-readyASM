import React, {useState} from 'react'
import {RefreshCw, RotateCcw} from 'lucide-react'
import {Button} from './ui'
import {post} from './live'
import {VisitMap, RouteDownloads} from './VisitMap'
import {Location, StopLabel} from './VisitLocation'
import {finished, keyFor, title} from './visitLookup'

export const leg = (miles,minutes) => miles+' mi · ~'+minutes+' min'

// Send only route inputs. Visits, costs and private road tables are owned by the server.
function draftInputs(route) {
  const {name, day, start, end, mode, speed, road, stops} = route
  return {name,day,start,end,mode,speed,road,as_shown:true,stops:stops.map(s=>s.store_id
    ? {store_id:s.store_id,store_number:s.store_number,locked:s.locked,skipped:s.skipped}
    : {label:s.label,address:s.address,latitude:s.latitude,longitude:s.longitude,locked:s.locked,skipped:s.skipped})}
}

function Comparison({proposal, remaining, accept, cancel, proposed, toggle}) {
  const {current,proposed:next,percent,improved,changed_origin,exact} = proposal
  const minutes = current[1]-next[1]
  return <div className="visit-comparison visit-stack" role="status">
    <strong>{improved?(current[0]===next[0]?'Faster route found':'Shorter route found'):'The current order is the best found.'}</strong>
    {improved && <div className="visit-costs">
      <div>Current<strong>{leg(...current)}</strong></div>
      <div>Proposed<strong>{leg(...next)}</strong></div>
      <div>Saved<strong>{(current[0]-next[0]).toFixed(1)} mi · {Math.abs(minutes)} min{minutes<0?' longer':''}</strong>
        <small>{percent}% fewer miles</small></div>
    </div>}
    <small>{exact?'Checked every feasible order.':'Compared both directions, nearby groups and alternate orders.'}
      {' '}Locked positions stay fixed. {remaining?'Comparing only the remaining trip from the same location. ':''}
      {changed_origin?'The new starting point is marked R. ':''}
      {improved || changed_origin ? (proposed?'Previewing the proposal.':'Showing the current route.'):'No changes made.'}</small>
    <div className="visit-actions">
      {(improved || changed_origin) && <>
        <Button variant="primary" onClick={accept}>{improved?'Use Improved Route':'Use New Starting Point'}</Button>
        <Button onClick={toggle}>{proposed?'Show Current Route':'Preview Proposal'}</Button>
      </>}
      <Button onClick={cancel}>Keep Current Route</Button>
    </div>
  </div>
}

function PreviewStops({route,stops,focus}) {
  const end = route.end==='same'?route.start:route.end
  return <div className="visit-preview">
    <div className="visit-row"><strong>Start</strong><StopLabel row={route.start}/></div>
    {stops.map((s,i)=>{
      const resume = route.restarts.find(r=>r.after===i+1)
      return <React.Fragment key={keyFor(s)}>
        <div className={'visit-row'+(focus.active===keyFor(s)?' is-focused':'')} id={'visit-stop-'+keyFor(s)}>
          <strong>{i+1}</strong>
          <button type="button" className="visit-label visit-pin" onClick={()=>focus.locate(s)}>
            <StopLabel row={s}/>
          </button>
          <small>{finished(s)?'Completed · ':s.locked?'Locked · ':''}{leg(s.miles,s.minutes)}</small>
        </div>
        {resume && <div className="visit-row"><strong>Resume</strong><StopLabel row={resume}/><small>{leg(resume.miles,resume.minutes)}</small></div>}
      </React.Fragment>
    })}
    <div className="visit-row"><strong>Finish</strong>
      {end==='last'?'Last stop':<><StopLabel row={end}/><small>{leg(route.return_miles,route.return_minutes)}</small></>}
    </div>
    {route.stops.filter(s=>s.skipped).map(s=><p key={keyFor(s)}>Skipped · {title(s)}</p>)}
  </div>
}

export function RouteReview({route, data, base, save, focus, draft, updateDraft, original, disabled, nextActions, children}) {
  const [proposal, compare] = useState(null)
  const [proposed, toggle] = useState(true)
  const [openMap, show] = useState(true)
  const [origin, from] = useState(null)
  const [alternate, choose] = useState(false)
  const [pending, wait] = useState(false)
  const [error, fail] = useState('')
  const shown = proposed && proposal ? proposal.route : proposal?.baseline || route
  const stops = shown.stops.filter(s=>!s.skipped)
  const done = stops.filter(finished)
  const remaining = stops.length-done.length
  const current = {id:route.id,version:route.version}
  const request = draft?{draft:draftInputs(route)}:{...current,origin:alternate?origin:null}
  async function rethink(){
    fail(''); wait(true)
    try {
      const result = await post(base+'/rethink',request)
      compare(result);toggle(true);show(true)
    } catch(e) { fail(e.message) }
    finally { wait(false) }
  }
  function accept() {
    if (draft) {
      updateDraft({route:proposal.route,signature:proposal.route_signature})
      compare(null)
    } else save('rethink',{...request,action:'accept',signature:proposal.signature},'Updated route saved.',()=>compare(null))
  }
  function saveDraft() {
    const payload = {...draftInputs(route),signature:draft.signature}
    if (original) {
      payload.original_order = original.route.stops.map(s=>route.stops.findIndex(r=>keyFor(s)===keyFor(r)))
      payload.original_mode = original.route.mode
    }
    draft.save(payload)
  }
  function restore() {
    if (draft) updateDraft(original)
    else if (window.confirm('Restore the order and starting point from before Rethink Route?')) {
      save('rethink',{...current,action:'restore'},'Original route restored.')
    }
  }
  return <div className="visit-stack">
    {!proposal && nextActions}
    <div className="visit-row visit-total">
      <div className="visit-label">
        <strong>{proposal && (proposal.improved || proposal.changed_origin) ? proposed?'Proposed · ':'Current · ':''}{stops.length} {stops.length===1?'destination':'destinations'} · {leg(shown.miles,shown.minutes)} total</strong>
        <small>{shown.road?'OSRM road estimates without live traffic.':'Straight-line estimates at '+shown.speed+' mph.'} {draft?'Save for navigation links.':'Use Navigate for driving directions.'}</small>
      </div>
      {remaining>0 && !proposal && <Button variant="primary" icon={RefreshCw}
        disabled={pending || disabled || (alternate && !origin)} onClick={rethink}>
        {pending?'Comparing routes…':'Rethink Route'}</Button>}
      {!proposal && (draft?!!original:route.can_restore) && <Button icon={RotateCcw} disabled={disabled||pending} onClick={restore}>Restore Original Route</Button>}
      <Button aria-expanded={openMap} onClick={()=>show(!openMap)}>{openMap?'Hide map':'Show map'}</Button>
    </div>
    {!proposal && !!done.length && remaining>0 && <div className="visit-stack">
      <label className="visit-option"><input type="checkbox" checked={alternate} disabled={pending||disabled} onChange={e=>{choose(e.target.checked);from(null)}}/>
        Rethink from a different location</label>
      {alternate && <fieldset className="visit-box" disabled={pending||disabled}>
        <Location label="Resume" value={origin} set={from} data={data} base={base}/>
        <small>Choose Current location or confirm an address. Address checks use US Census. The original finish stays in place.</small>
      </fieldset>}
    </div>}
    {error && <p role="alert">{error}</p>}
    {proposal && <Comparison {...{proposal,proposed,accept}} remaining={!!done.length} toggle={()=>toggle(!proposed)} cancel={()=>compare(null)}/>}
    {draft && !proposal && <div className="visit-actions">
      <Button variant="primary" disabled={pending} onClick={saveDraft}>Save Route</Button>
      <Button disabled={pending} onClick={draft.edit}>Edit route</Button>
      <small>Preview only. Save to start visits and download your route.</small>
    </div>}
    {!draft && !proposal && <RouteDownloads {...{route,base,stops}}/>}
    {openMap && <VisitMap start={shown.start} end={shown.end} stops={stops} restarts={shown.restarts} focus={focus}
      fitKey={[route.id,route.version,proposal&&proposed,route.mode].join('-')} asm={data.asm}/>}
    {draft || proposal ? <PreviewStops route={shown} stops={stops} focus={focus}/> : children(()=>show(true))}
  </div>
}
