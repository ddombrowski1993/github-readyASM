import React, {useEffect, useState} from 'react'
import {usePageState} from './everyday'
import {CalendarCheck, Check, CirclePlus, History, Navigation, Route, BookMarked} from 'lucide-react'
import {useVisitFocus} from './VisitMap'
import {Button, Panel, Progress, SavedNotice} from './ui'
import {Pending, post, useResource} from './live'
import {Pager} from './workflows'
import {RouteReview, leg} from './RouteReview'
import {StopLabel} from './VisitLocation'
import {VisitPlanner, StoreSearch} from './VisitPlanner'
import {address, finished, title, localNow, keyFor} from './visitLookup'
import './personalVisits.css'

export const personalTabs = {
  planner:['Plan My Route', Route], today:["Today's Visits", CalendarCheck], quick:['Quick Record Visit', CirclePlus],
  saved:['Saved Routes', BookMarked], history:['Visit History', History],
}

const countLabel = (value, label) => value+' '+label+(value===1?'':'s')

function checkin(row, route, index) {
  return {store_id:row.store_id, store_number:row.store_number, route_id:route?.id, version:route?.version,
    index, request_id:crypto.randomUUID(), ...localNow()}
}

function VisitEntry({row, route, index, edit, data, save, dirty, close}) {
  const [fields, update] = useState(()=>edit ? {visit_id:row.id,visit_version:row.updated_at,version:row.version,
    day:row.visit_date,time:row.local_time.slice(0,5),notes:row.comments||''} : checkin(row,route,index))
  const appointments = data.appointments.filter(item=>item.store_id===row.store_id)
  const change = patch => {dirty(true);update({...fields,...patch})}
  const submit = undo => {
    if (undo && !window.confirm('Undo this completion? An existing appointment will reopen. A new visit will be marked Cancelled.')) return
    save(edit?'correct':'record',{...fields,undo},undo?'Completion undone.':edit?'Visit corrected.':'Visit recorded for '+title(row)+'.',
      ()=>{dirty(false);close()})
  }
  return <div className="visit-box visit-stack">
    <StopLabel row={edit?{...row,store_id:row.id}:row} asm={data.asm} detail={!edit}/>
    {!edit && appointments.length>0 && <label>Link an existing appointment
      <select value={fields.visit_id || ''} onChange={e=>{
        const match=appointments.find(p=>p.id===+e.target.value)
        change({visit_id:match?.id,visit_version:match?.updated_at})
      }}>
        <option value="">Separate visit</option>
        {appointments.map(p=><option key={p.id} value={p.id}>{p.scheduled_date} · {p.visit_type} · {p.status}</option>)}
      </select>
    </label>}
    <div className="visit-fields">
      <label>Visit date<input type="date" value={fields.day} onChange={e=>change({day:e.target.value})}/></label>
      <label>Visit time<input type="time" value={fields.time} onChange={e=>change({time:e.target.value})}/></label>
    </div>
    <label>{!edit && fields.visit_id?'Additional notes':'Visit notes'} (optional)
      <textarea value={fields.notes || ''} maxLength={8000} onChange={e=>change({notes:e.target.value})}/></label>
    <small>Store visits and notes appear in workspace reports. Keep personal details private.</small>
    <div className="visit-actions">
      <Button icon={Check} variant="primary" disabled={!fields.day || !fields.time} onClick={()=>submit(false)}>
        {edit?'Save correction':'Mark visited'}</Button>
      {edit && <Button onClick={()=>submit(true)}>Undo completion</Button>}
      <Button onClick={()=>{dirty(false);close()}}>Cancel</Button>
    </div>
  </div>
}

function Navigate({row}) {
  return <a className="button secondary" href={'https://www.google.com/maps/dir/?api=1&destination='+
    encodeURIComponent(row.latitude+','+row.longitude)} target="_blank" rel="noreferrer">
    <Navigation size={16}/>Navigate</a>
}

function progress(route) {
  const remaining = route.planned-route.visited-route.skipped
  return [route.planned+' planned',route.visited+' visited',remaining+' remaining',route.skipped?route.skipped+' skipped':''].filter(Boolean).join(' · ')
}

function RouteDay({route, data, save, dirty, change, base, initialDetail}) {
  const focus = useVisitFocus()
  const [details, select] = useState(()=>route.stops.some(s=>s.store_id===initialDetail && !finished(s) && !s.skipped)?initialDetail:null)
  useEffect(()=>{
    if(details)document.getElementById('visit-stop-'+details)?.scrollIntoView({block:'center'})
  },[details])
  const summary = data.routes.find(r=>r.id===route.id)
  const stops = route.stops.filter(s=>!s.skipped)
  const end = route.end==='last'?null:route.end==='same'?route.start:route.end
  const next = stops.find(s=>!finished(s))
  const close = ()=>select(null)
  function toggle(row) {
    if (row.visit_id) {
      if (window.confirm('Undo the visit for '+title(row)+'? An existing appointment will reopen. A new visit will be marked Cancelled.')) {
        save('correct',{visit_id:row.visit_id,visit_version:row.visit_version,version:route.version,undo:true},'Completion undone.')
      }
    } else save('record',checkin(row,route,route.stops.indexOf(row)),row.store_id?'Visit recorded for '+title(row)+'.':'Destination reached.')
  }
  function skip(row) {
    save('route',{...route,as_shown:true,stops:route.stops.filter(s=>!finished(s)).map(s=>s===row?{...s,skipped:true}:s)},title(row)+' skipped.')
  }
  function stopCard(s, show) {
    const number = stops.indexOf(s)+1
    const active = next===s
    const done = finished(s)
    const action = done?'Undo '+title(s):s.store_id?'Visit '+title(s):'Reach '+title(s)
    return <div id={'visit-stop-'+keyFor(s)} key={keyFor(s)} className={'visit-stop'+(focus.active===keyFor(s)?' is-focused':'')+(active?' is-next':'')+(done?' is-done':'')}>
      <div className="visit-row">
        <label className="visit-check">
          <input type="checkbox" checked={done} aria-label={action} disabled={!!s.arrived || details!=null}
            onChange={()=>toggle(s)}/>
          <span>{number}</span>
        </label>
        <button type="button" className="visit-label visit-pin" aria-label={'Locate '+title(s)+' on map'}
          onClick={()=>{show(true);focus.locate(s)}}>
          <strong>{active?'Next · ':''}{title(s)}{s.locked&&!done?' · Locked':''}{!s.store_id?' · Destination':''}</strong>
          <span>{address(s)}</span>
          <small>{leg(s.miles,s.minutes)}{done?' · '+(s.arrived?'Reached':'Visited '+s.day+' '+s.time.slice(0,5)):''}</small>
        </button>
        {!done && <div className="visit-actions">
          <Navigate row={s}/>
          {s.store_id && <Button disabled={details!=null} onClick={()=>select(keyFor(s))}>Notes &amp; time</Button>}
          <Button disabled={details!=null || s.locked} aria-label={'Skip '+title(s)} onClick={()=>skip(s)}>Skip</Button>
        </div>}
      </div>
      {details===keyFor(s) && <VisitEntry row={s} {...{route,index:route.stops.indexOf(s),data,save,dirty,close}}/>}
    </div>
  }
  return <Panel title={route.name} subtitle={route.day+' · '+progress(summary)} className="visit-itinerary"
    action={<Button onClick={()=>change('planner',{seed:route})}>Edit route</Button>}>
    <div className="visit-stack">
      <Progress value={summary.planned?Math.round(summary.visited/summary.planned*100):0}/>
      <RouteReview key={route.version} {...{route,data,base,save,focus}} disabled={details!=null}
        nextActions={next?<div className="visit-actions"><strong>Next · {title(next)}</strong>
        <Button onClick={()=>document.getElementById('visit-stop-'+keyFor(next))?.scrollIntoView({block:'center'})}>Go to stop</Button>
        <Button icon={Check} disabled={!!details} onClick={()=>toggle(next)}>{next.store_id?'Mark visited':'Reached'}</Button>
        <Navigate row={next}/></div>:<strong>Route finished · No stops remaining</strong>}>
        {show=><>
          <div className="visit-row"><strong>Start</strong><StopLabel row={route.start}/></div>
          {stops.map((s,i)=>{
            const resume = route.restarts?.find(r=>r.after===i+1)
            return <React.Fragment key={keyFor(s)}>{stopCard(s, show)}
              {resume && <div className="visit-row"><strong>Resume</strong><StopLabel row={resume}/><small>{leg(resume.miles,resume.minutes)}</small></div>}
            </React.Fragment>
          })}
          <div className="visit-row"><strong>Finish</strong>
            {end?<><StopLabel row={end}/><span>{leg(route.return_miles,route.return_minutes)}</span><Navigate row={end}/></>:'Last stop'}
          </div>
          {route.stops.filter(s=>s.skipped).map(s=><p key={keyFor(s)}>Skipped · {title(s)}</p>)}
          <div className="visit-actions">
            <Button onClick={()=>change('planner',{seed:route,duplicate:true})}>Duplicate route</Button>
            <Button onClick={()=>change('saved')}>All saved routes</Button>
          </div>
        </>}
      </RouteReview>
    </div>
  </Panel>
}

function HistoryView({context,base, revision, onExpired, data, save, dirty}) {
  const [filters, filter] = usePageState('history',{scope:'mine',view:context.missing?'missing':'visits',store:context.storeNumber || '',page:1})
  const [edit, select] = useState(null)
  const url = base+'/history?'+new URLSearchParams({...filters,revision})
  const {data:report,error} = useResource(url,onExpired)
  const counts = report?.metrics
  const update = patch=>filter({...filters,page:1,...patch})
  const visits = filters.view==='visits'
  const total = counts?.[visits?'total':filters.view==='stores'?'unique':'missing']
  return <Panel title="Visit History" subtitle="Most recent first. Last visit dates include activity outside your selected period.">
    <div className="visit-stack">
      {edit ? <VisitEntry row={edit} edit {...{data,save,dirty}} close={()=>select(null)}/> : <>
        <div className="visit-fields">
          <label>Activity<select aria-label="Activity" value={filters.scope} onChange={e=>update({scope:e.target.value})}>
            <option value="mine">My check-ins</option><option value="workspace">Workspace including earlier records</option>
          </select></label>
          <label>Show<select aria-label="Show" value={filters.view} onChange={e=>update({view:e.target.value})}>
            <option value="visits">Recent visits</option><option value="stores">Visited stores</option>
            <option value="missing">Not visited in period</option>
          </select></label>
        </div>
        <details className="visit-filters"><summary>Date and store filters{[filters.from,filters.to,filters.store,filters.city,filters.state].filter(Boolean).length?' · Applied':''}</summary>
          <div className="visit-fields">{Object.entries({from:'From',to:'Through',store:'Store number',city:'City',state:'State'}).map(([key,label])=>
            <label key={key}>{label}<input type={['from','to'].includes(key)?'date':'search'} value={filters[key]||''}
              onChange={e=>update({[key]:e.target.value})}/></label>)}</div>
          <Button onClick={()=>filter({view:filters.view,scope:filters.scope,page:1})}>Clear filters</Button>
        </details>
        {counts?<><div className="visit-row">
          <strong>{countLabel(counts.total,'visit')} · {countLabel(counts.unique,'unique store')} · {countLabel(counts.total-counts.unique,'repeat visit')} · {counts.missing} unvisited</strong>
          <div className="visit-actions"><a className="button" href={'/api/'+url+'&format=xlsx'}>Excel</a>
            <a className="button" href={'/api/'+url+'&format=pdf'}>PDF</a></div>
        </div>
        {!total && <p>No matching stores or visits.</p>}
        {report.rows.map(row=><div className="visit-row" key={row.id}>
          <StopLabel row={{...row,store_id:row.id}}/>
          <div className="visit-label">{visits?<><strong>{row.visit_date} {row.local_time?.slice(0,5)} · {row.source}</strong>
            <span>{[row.route,row.recorded_by,row.visit_type].filter(Boolean).join(' · ')}</span>
            {row.comments && <span>{row.comments}</span>}</>:<span>{countLabel(row.visits,'visit')} · Last visit {row.last_visit || 'never'}</span>}</div>
          {row.editable && <Button onClick={()=>select(row)}>Correct visit</Button>}
        </div>)}
        {total>25 && <Pager page={filters.page} total={total} setPage={page=>update({page})} allowJump/>}
        </>:<Pending error={error}/>}
      </>}
    </div>
  </Panel>
}

export default function PersonalVisits({tab,base,onExpired,revision,refresh,context,busy,lock,dirty,go,change}) {
  const [notice, inform] = useState(null)
  useEffect(()=>{inform(current=>current?.tab && current.tab!==tab ? null : current)},[tab])
  const [quick, choose] = useState(null)
  const [today, setDay] = useState(()=>localNow().day)
  const day = context.day || today
  useEffect(()=>{
    const timer=setInterval(()=>setDay(localNow().day),30000)
    return ()=>clearInterval(timer)
  },[])
  const {data,error,pending} = useResource(base+'/personal?day='+day+'&revision='+revision,onExpired,tab!=='today')
  const routes = data?.routes.filter(r=>r.day===day) || []
  const selected = tab==='today' ? context.id || routes.find(r=>r.outstanding)?.id || routes[0]?.id : tab==='saved'?context.id:null
  const detail = useResource(selected?base+'/route?id='+selected+'&revision='+revision:null,onExpired)
  const route = detail.data?.id===selected ? detail.data : null
  useEffect(()=>{
    choose(tab==='quick' && context.storeId ? data?.stores.find(s=>s.store_id===context.storeId) || null : null)
  },[tab,context.storeId,!!data])
  async function save(action, payload, message, after) {
    if (busy) return
    lock(true);inform(null)
    try {
      const result = await post(base+'/'+action,payload)
      refresh()
      after?.(result)
      inform({message,tab:action==='route' && after ? (payload.day===day?'today':'saved') : tab})
    } catch(e) {
      if (e.status===401) onExpired()
      else inform({error:e.message,tab})
    } finally {lock(false)}
  }
  const open = (id,date)=>go(date===day?'today':'saved',{id,day:date})
  const datePicker = tab==='today' && <div className="visit-actions">
    <label>Activity date<input type="date" value={day} onChange={e=>{if(e.target.value) change('today',{day:e.target.value})}}/></label>
    {day!==today && <Button onClick={()=>change('today')}>Back to today</Button>}
  </div>
  if (!data) return <>{datePicker}<Pending error={error}/></>
  const props = {data,save,dirty,base,change}
  const feedback = (!notice?.tab || notice.tab===tab) && notice
  const appointments = data.appointments.filter(a=>a.scheduled_date===day)
  return <fieldset disabled={busy || pending || detail.pending} className="personal-visits">
    {(feedback?.error || error || detail.error) && <SavedNotice attention>{feedback?.error || error || detail.error}</SavedNotice>}
    {feedback?.message && <SavedNotice>{feedback.message}</SavedNotice>}
    {tab==='planner' && <VisitPlanner onExpired={onExpired} key={context.seed?.id || 0} {...props} initialStore={context.storeId} initialDay={day} seed={context.seed} duplicate={context.duplicate} open={open}
      cancel={()=>change(context.seed?'saved':'today',context.seed?{id:context.seed.id}:{})}/>}
    {tab==='quick' && <Panel title="Quick Record Visit" subtitle="Choose a store and confirm the visit. No route required.">
      {quick?<VisitEntry {...props} row={quick} close={()=>choose(null)}/>:<StoreSearch data={data} quick select={choose}/>}
    </Panel>}
    {tab==='history' && <HistoryView context={context} {...props} {...{revision,onExpired}}/>}
    {datePicker}
    {tab==='today' && routes.length>1 && <label>Today's route<select value={selected}
      onChange={e=>change('today',{day,id:+e.target.value})}>
      {routes.map(r=><option key={r.id} value={r.id}>{r.name} · {progress(r)}</option>)}</select></label>}
    {selected && (route && data.routes.some(r=>r.id===selected) ? <RouteDay initialDetail={context.details} key={route.id} route={route} {...props}/> : <Pending error={detail.error}/>)}
    {tab==='today' && <>
      {!selected && <Panel title="Today's Visits" subtitle={day}>
        <div className="visit-stack">
          <p>No personal route yet. Plan a route or record a single visit.</p>
          <div className="visit-actions"><Button variant="primary" onClick={()=>change('planner',{day})}>Plan a route</Button>
            <Button onClick={()=>change('quick')}>Record a visit</Button></div>
        </div>
      </Panel>}
      {(data.today.length>0 || appointments.length>0) && <Panel title={day===today?"Today's activity":'Activity · '+day}
        action={<Button onClick={()=>change('history')}>Review visits</Button>}>
        <p>{countLabel(data.today.length,'check-in')} · {countLabel(appointments.length,'open workspace appointment')}</p>
        {data.today.map(row=><p key={row.id}>{row.local_time.slice(0,5)} · Store {row.store_number} · {row.route_id?'On route':'Off route'}</p>)}
        {appointments.map(p=><p key={p.id}>Store {data.stores.find(s=>s.store_id===p.store_id)?.store_number || 'inactive'} · {p.visit_type} · {p.status}</p>)}
      </Panel>}
    </>}
    {tab==='saved' && !selected && <Panel title="Saved Routes" subtitle="Your routes and locations in this workspace.">
      {!data.routes.length && <p>No saved routes yet.</p>}
      {data.routes.map(r=><div className="visit-row" key={r.id}>
        <div className="visit-label"><strong>{r.name}</strong><span>{r.day} · {r.outstanding?'Open':'Finished'}</span>
          <small>{progress(r)}</small></div>
        <Button onClick={()=>open(r.id,r.day)}>{r.outstanding?'Resume route':'Review route'}</Button>
      </div>)}
      {data.places.length>0 && <details><summary>Saved locations</summary>
        {data.places.map(p=><div key={p.id} className="visit-row">
          <StopLabel row={p.place}/><Button onClick={()=>save('place',{remove:p.id},'Removed from saved locations.')}>Forget location</Button>
        </div>)}
      </details>}
    </Panel>}
  </fieldset>
}
