import {periodRange,periods} from './Analytics'
import {api} from './live'
import React, {useEffect, useMemo, useState} from 'react'
import {CalendarDays, ChevronLeft, ChevronRight} from 'lucide-react'
import {Button, Select} from './ui'

const modes=[...periods.slice(0,-1),'Single Day','Week','Month','Multiple Months','Quarter','Year to Date','Custom Date Range','All Available Data']
const date=day=>new Date(day+'T00:00:00Z')
const iso=d=>d.toISOString().slice(0,10)
const shift=(day,offset)=>iso(new Date(date(day).getTime()+86400000*offset))
const month=(day,n)=>iso(new Date(Date.UTC(+day.slice(0,4),+day.slice(5,7)-1+n,1)))
const pretty=day=>date(day).toLocaleDateString(undefined,{month:'short',day:'numeric',year:'numeric',timeZone:'UTC'})
const today=zone=>new Intl.DateTimeFormat('sv-SE',{timeZone:zone}).format(new Date())

export function available(profile,vehicle) {
  const dates=vehicle ? profile.vehicle_dates[vehicle]||[] : profile.dates
  const windows=profile.windows.filter(w=>!vehicle||!w.vehicles||w.vehicles.split(',').some(v=>v.trim().toLowerCase()===vehicle.trim().toLowerCase()))
  const boundaries=[...dates,...windows.flatMap(w=>[w.from,w.to])].sort()
  const intersects=(start,end)=>dates.some(d=>d>=start&&d<=end)||windows.some(w=>w.from<=end&&w.to>=start)
  return {start:boundaries[0],end:boundaries.at(-1),intersects}
}

function range(mode,anchor,finish,bounds,zone) {
  if (periods.includes(mode)) {
    const [start,end]=periodRange(mode,today(zone))
    return {start,end}
  }
  let start=anchor, end=anchor
  if(mode==='Week') {
    start=shift(anchor,-((date(anchor).getUTCDay()+6)%7))
    end=shift(start,6)
  }
  if(mode==='Month'||mode==='Multiple Months') {
    start=month(anchor,0)
    end=shift(month(mode==='Month'?anchor:finish,1),-1)
  }
  if(mode==='Quarter') {
    start=month(anchor,-(date(anchor).getUTCMonth()%3))
    end=shift(month(start,3),-1)
  }
  if(mode==='Year to Date') {
    const current=today(zone)
    start=current.slice(0,4)+'-01-01'
    end=current
  }
  if(mode==='Custom Date Range') end=finish
  if(mode==='All Available Data') return {start:bounds.start,end:bounds.end}
  return {start,end}
}

export default function GpsPeriod({profile,filters,apply,base,onExpired,revision}) {
  const bounds=useMemo(()=>available(profile,filters.vehicle),[profile,filters.vehicle])
  const [open,setOpen]=useState(false)
  const [mode,setMode]=useState('Custom Date Range')
  const [anchor,setAnchor]=useState(filters.start)
  const [finish,setFinish]=useState(filters.end)
  const [cursor,setCursor]=useState(filters.end<bounds.start?bounds.start:filters.end>bounds.end?bounds.end:filters.end)
  const [second,setSecond]=useState(false)
  const pair=mode==='Multiple Months'||mode==='Custom Date Range'
  const selected=anchor && finish ? range(mode,anchor,finish,bounds,profile.timezone) : {}
  const valid=selected.start && selected.start<=selected.end && bounds.intersects(selected.start,selected.end) &&
    (!['Single Day','Custom Date Range'].includes(mode)||[selected.start,selected.end].every(d=>bounds.intersects(d,d)))
  const first=month(cursor,0)
  const [calendar,setCalendar]=useState({})
  const [attempt,retry]=useState(0)
  const {employee_id,team_id,vehicle}=filters
  const request=JSON.stringify({filters:{profile:filters.profile,employee_id,team_id,vehicle,
    store:filters.store,location_type:filters.location_type,match_quality:filters.match_quality,duration_band:filters.duration_band,timeline_kind:filters.timeline_kind,
    start:first,end:shift(month(first,1),-1)}})
  const version=[base,request,revision,attempt].join('|')
  useEffect(()=>{
    if(!open)return
    const controller=new AbortController()
    api(base+'calendar',{method:'POST',headers:{'Content-Type':'application/json'},body:request,signal:controller.signal})
      .then(rows=>{
        if(!controller.signal.aborted)setCalendar({version,dates:Object.fromEntries(rows.map(r=>[r.date,r]))})
      }).catch(e=>{
        if(controller.signal.aborted)return
        if(e.status===401)onExpired()
        else setCalendar({version,error:e.message})
      })
    return ()=>controller.abort()
  },[open,base,request,version,onExpired])
  const ready=calendar.version===version && calendar.dates
  function pick(day) {
    if(pair && second) {
      setAnchor(day<anchor?day:anchor)
      setFinish(day<anchor?anchor:day)
      setSecond(false)
    } else {
      setAnchor(day)
      setFinish(day)
      setSecond(pair)
    }
  }
  function update(value, end) {
    if(value && value>=bounds.start && value<=bounds.end) setCursor(value)
    if(end) setFinish(value)
    else setAnchor(value)
  }
  const months=[]
  if(!bounds.start)return <p role="status">No dates for this vehicle. Choose another vehicle to change periods.</p>
  for(let m=month(bounds.start,0);m<=bounds.end;m=month(m,1)) months.push(m)
  return <div className="gps-period">
    <Button icon={CalendarDays} aria-expanded={open} onClick={()=>{setCalendar({});setOpen(!open)}}>
      {pretty(filters.start)}{filters.start!==filters.end?' – '+pretty(filters.end):''}</Button>
    <small> {profile.timezone} · Change reporting period</small>
    {open && <div className="gps-calendar">
      <div>
        <Select label="Reporting period" options={modes} value={mode} onChange={m=>{setMode(m);setSecond(false)}}/>
        {mode!=='All Available Data' && mode!=='Year to Date' && !periods.includes(mode) && <>
          <label>{pair?'Start date':'Date within period'}<input type="date" value={anchor} onChange={e=>update(e.target.value,false)}/></label>
          {pair && <label>End date<input type="date" value={finish} onChange={e=>update(e.target.value,true)}/></label>}
        </>}
        <p>{valid?selected.start+' – '+selected.end:'Select a period with available evidence or declared coverage.'}</p>
        <Button variant="primary" disabled={!valid||!ready} onClick={()=>{apply(selected);setOpen(false)}}>Apply period</Button>
      </div>
      <div>
        <div className="gps-flex">
          <Button aria-label="Previous month" disabled={first<=month(bounds.start,0)} onClick={()=>setCursor(month(first,-1))}><ChevronLeft size={16}/></Button>
          <Select label="Calendar month" options={months.map(m=>({value:m,label:date(m).toLocaleDateString(undefined,{timeZone:'UTC',month:'long',year:'numeric'})}))}
            value={first} onChange={setCursor}/>
          <Button aria-label="Next month" disabled={month(first,1)>bounds.end} onClick={()=>setCursor(month(first,1))}><ChevronRight size={16}/></Button>
        </div>
        {calendar.version!==version?<p role="status">Checking coverage…</p>:
          calendar.error?<div role="alert">{calendar.error} <Button onClick={()=>retry(n=>n+1)}>Retry calendar</Button></div>:
          <div className="gps-days">
          {['Mo','Tu','We','Th','Fr','Sa','Su'].map(d=><b key={d}>{d}</b>)}
          {Array.from({length:date(shift(month(first,1),-1)).getUTCDate()},(_,i)=>{
            const d=shift(first,i), row=ready[d]
            const coverage=row.coverage==='Outside coverage'?row.coverage:
              (row.activity?'Activity':'No recorded activity')+(row.coverage==='Declared coverage'?'':' · uncertain coverage')
            const state=row.matching_intervals==null || coverage==='Outside coverage'?coverage:coverage+' · '+row.matching_intervals+' matching intervals'
            return <button key={d} title={state} aria-label={d+' · '+state}
              disabled={state==='Outside coverage'} className={state.includes('uncertain')?'partial':''}
              style={i?undefined:{gridColumnStart:(date(first).getUTCDay()+6)%7+1}}
              aria-pressed={state!=='Outside coverage' && !!(d>=selected.start && d<=selected.end)} onClick={()=>pick(d)}>
              {i+1}{state.startsWith('No')?'○':''}
              {row.matching_intervals>0 && <b aria-hidden="true">•</b>}</button>
          })}
        </div>}
        {ready[first]?.matching_intervals!=null && <small>• Matching timeline activity. Daily coverage includes all activity.</small>}
        <small>Gray dates are outside coverage. ○ No recorded activity. Amber underline means partial or uncertain coverage for this selection. Check vehicle assignments before reviewing missing activity.</small>
        {pair && <p role="status">{second?'Select the end date.':'Select the start date.'}</p>}
      </div>
    </div>}
  </div>
}
