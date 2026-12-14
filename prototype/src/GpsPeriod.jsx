import React, {useMemo, useState} from 'react'
import {CalendarDays, ChevronLeft, ChevronRight} from 'lucide-react'
import {Button, Select} from './ui'

const modes=['Single Day','Week','Month','Multiple Months','Quarter','Year to Date','Custom Date Range','All Available Data']
const date=day=>new Date(day+'T00:00:00Z')
const iso=d=>d.toISOString().slice(0,10)
const shift=(day,offset)=>iso(new Date(date(day).getTime()+86400000*offset))
const month=(day,n)=>iso(new Date(Date.UTC(+day.slice(0,4),+day.slice(5,7)-1+n,1)))
const pretty=day=>date(day).toLocaleDateString(undefined,{month:'short',day:'numeric',year:'numeric',timeZone:'UTC'})
const today=zone=>new Intl.DateTimeFormat('sv-SE',{timeZone:zone}).format(new Date())

export function available(profile,vehicle) {
  const dates=vehicle ? profile.vehicle_dates[vehicle]||[] : profile.dates
  const windows=profile.windows.filter(w=>!vehicle||!w.vehicles||w.vehicles.split(',').map(v=>v.trim()).includes(vehicle))
  const boundaries=[...dates,...windows.flatMap(w=>[w.from,w.to])].sort()
  const observed=new Set(dates)
  function state(key) {
    const window=windows.filter(w=>w.from<=key && w.to>=key)
    if (!window.length && !observed.has(key)) return 'Outside coverage'
    const weekday=date(key).toLocaleDateString('en-US',{weekday:'long',timeZone:'UTC'})
    const complete=window.some(w=>w.coverage==='complete' && (!w.weekdays||w.weekdays.includes(weekday)) && (!w.hours||w.hours==='00:00-24:00'))
    return (observed.has(key)?'Activity':'No recorded activity')+(complete?'':' · uncertain coverage')
  }
  const intersects=(start,end)=>dates.some(d=>d>=start&&d<=end)||windows.some(w=>w.from<=end&&w.to>=start)
  return {start:boundaries[0],end:boundaries.at(-1),state,intersects}
}

function range(mode,anchor,finish,bounds,zone) {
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

export default function GpsPeriod({profile,filters,apply}) {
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
    (!['Single Day','Custom Date Range'].includes(mode)||[selected.start,selected.end].every(d=>bounds.state(d)!=='Outside coverage'))
  const first=month(cursor,0)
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
  for(let m=month(bounds.start,0);m<=bounds.end;m=month(m,1)) months.push(m)
  return <div className="gps-period">
    <Button icon={CalendarDays} aria-expanded={open} onClick={()=>setOpen(!open)}>
      {pretty(filters.start)}{filters.start!==filters.end?' – '+pretty(filters.end):''}</Button>
    <small> {profile.timezone} · Change reporting period</small>
    {open && <div className="gps-calendar">
      <div>
        <Select label="Reporting period" options={modes} value={mode} onChange={m=>{setMode(m);setSecond(false)}}/>
        {mode!=='All Available Data' && mode!=='Year to Date' && <>
          <label>{pair?'Start date':'Date within period'}<input type="date" value={anchor} onChange={e=>update(e.target.value,false)}/></label>
          {pair && <label>End date<input type="date" value={finish} onChange={e=>update(e.target.value,true)}/></label>}
        </>}
        <p>{valid?selected.start+' – '+selected.end:'Select a period with available evidence or declared coverage.'}</p>
        <Button variant="primary" disabled={!valid} onClick={()=>{apply(selected);setOpen(false)}}>Apply period</Button>
      </div>
      <div>
        <div className="gps-flex">
          <Button aria-label="Previous month" disabled={first<=month(bounds.start,0)} onClick={()=>setCursor(month(first,-1))}><ChevronLeft size={16}/></Button>
          <Select label="Calendar month" options={months.map(m=>({value:m,label:date(m).toLocaleDateString(undefined,{timeZone:'UTC',month:'long',year:'numeric'})}))}
            value={first} onChange={setCursor}/>
          <Button aria-label="Next month" disabled={month(first,1)>bounds.end} onClick={()=>setCursor(month(first,1))}><ChevronRight size={16}/></Button>
        </div>
        <div className="gps-days">
          {['Mo','Tu','We','Th','Fr','Sa','Su'].map(d=><b key={d}>{d}</b>)}
          {Array.from({length:date(shift(month(first,1),-1)).getUTCDate()},(_,i)=>{
            const d=shift(first,i), state=bounds.state(d)
            return <button key={d} title={state} aria-label={d+' · '+state}
              disabled={state==='Outside coverage'} className={state.includes('uncertain')?'partial':''}
              style={i?undefined:{gridColumnStart:(date(first).getUTCDay()+6)%7+1}}
              aria-pressed={state!=='Outside coverage' && !!(d>=selected.start && d<=selected.end)} onClick={()=>pick(d)}>
              {i+1}{state.startsWith('No')?'○':''}</button>
          })}
        </div>
        <small>Gray dates are outside coverage. ○ No recorded activity. Amber underline means partial or uncertain coverage.</small>
        {pair && <p role="status">{second?'Select the end date.':'Select the start date.'}</p>}
      </div>
    </div>}
  </div>
}
