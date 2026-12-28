import React, {useContext} from 'react'
import {useResource} from './live'
import {useEnabled} from './availability'
import {Daily} from './everyday'
import {Button} from './ui'
import {address} from './visitLookup'

export function DirectorySummary({path,identifier,row,store=false,onExpired}) {
  const {navigate}=useContext(Daily)
  const enabled=useEnabled()
  const {data,error}=useResource(path+'?summary=1',onExpired)
  const day=data?.schedule?.upcoming
  const focus=store?{store_id:identifier}:{assigned_employee_id:identifier}
  const visits=view=>navigate('Site Visits','',{view,storeId:identifier,storeNumber:row.store_number})
  const directions=store && Number.isFinite(row.latitude) && Number.isFinite(row.longitude)
  const team=({'PMT':'pmt','Brand Enhancement':'bet','Calibration':'calibration'})[row.role]
  const facts=store?[
    ...['pmt','brand','calibration'].map((id,i)=>[['PMT','BET','Calibration'][i],
      [row.assignments?.['assigned_'+id],row.assignments?.[id+'_team']].filter(Boolean).join(' · ') || 'Unassigned']),
    ['My last check-in',data?.mine],['Last workspace visit',data?.last_visit],['Vendor',data?.vendor],
    ['Files',data?.files],['Open equipment orders',data?.equipment && data.equipment.orders+' on '+data.equipment.day]
  ]:[['Role',row.role],['Assigned stores incl. team',data?.assignments],
    ['Attendance',data?.off==null?null:data.off?'Off today':'No absence today']]
  facts.push(['Open follow-ups',data?.followups],['Today’s stops',data?.schedule?.today],
    ['Next scheduled',day],['Last scheduled completion',data?.schedule?.completed])
  return <section className="directory-summary">
    <h3>{store?'Store overview':'Employee overview'}</h3>
    <p>{store?'Store '+row.store_number+' · '+address(row):row.full_name} {!row.active && ' · Inactive'}</p>
    <dl>{facts.filter(([,value])=>value!=null).map(([name,value])=>
      <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
    {error && <p role="alert">Couldn’t refresh the overview. {error}</p>}
    <div className="daily-actions">
      {directions && <a className="button secondary" href={'https://www.google.com/maps/dir/?api=1&destination='+
        encodeURIComponent(row.latitude+','+row.longitude)} target="_blank" rel="noreferrer">Navigate</a>}
      {store && enabled('Site Visits') && data && 'mine' in data && <>
        {row.active && <Button variant="primary" onClick={()=>visits('quick')}>Record this visit</Button>}
        {row.active && directions && <Button onClick={()=>visits('planner')}>Add to route</Button>}
        <Button onClick={()=>visits('history')}>Visit history for this store</Button>
      </>}
      {store && enabled('New Site Turnover Survey') &&
        <Button onClick={()=>navigate('New Site Turnover Survey','',{storeNumber:row.store_number})}>Turnover surveys</Button>}
      {!store && row.active && enabled('Call-Off & PTO') && <Button onClick={()=>navigate('Call-Off & PTO','',{view:'add',employee:identifier})}>Record absence</Button>}
      {row.active && enabled('Follow-Ups') && <Button onClick={()=>navigate('Follow-Ups','',{view:'add',focus})}>Create follow-up</Button>}
      {enabled('GPS Activity & Store Visits') && <Button onClick={()=>navigate('GPS Activity & Store Visits','',
        store?{store:row.store_number}:{employee:String(identifier)})}>Review GPS visits</Button>}
      {day && enabled('View Schedule') && <Button onClick={()=>navigate('View Schedule','',{range:{start:day,end:day},
        ...(!store && team ? {group:team,employee:String(identifier)}:{})})}>Review {day}</Button>}
    </div>
  </section>
}

export function Impact({range,employee,base,navigate,onExpired}) {
  const {data,error}=useResource(base+'/impact?'+new URLSearchParams({...range,employee}),onExpired)
  if(error)return <p role="alert">Coverage review unavailable. {error}</p>
  if(!data)return <p>Checking assignments…</p>
  const count=data.rows.reduce((n,row)=>n+row.stops,0)
  if(!count)return <p>No open stops assigned to this employee or their team for these dates.</p>
  return <details open className="impact">
    <summary>Check coverage · {count} open {count===1?'stop':'stops'}</summary>
    {data.rows.map(r=>{
      const group=({'PMT':'pmt','Brand Enhancement':'bet','Calibration':'calibration'})[r.work_type]
      return <div className="daily-actions" key={[r.schedule_date,r.work_type,r.shared].join('-')}>
        <span>{r.schedule_date} · {r.work_type} · {r.stops} {r.shared?'team':'individual'}</span>
        <Button onClick={()=>navigate('View Schedule','',{range:{start:r.schedule_date,end:r.schedule_date},group,
          employee:group&&!r.shared?String(employee):''})}>Review day</Button>
      </div>
    })}
  </details>
}
