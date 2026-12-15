import React, {lazy, Suspense, useState} from 'react'
import {useEnabled} from './availability'
import {Button, Select} from './ui'
import {Pending, useResource} from './live'
import {Grid, Pager, EquipmentDownloads} from './workflows'
import SectionActions from './SectionActions'

const Travel = lazy(()=>import('./GpsActivity').then(module=>({default:module.TechnicianTravel})))

function Orders({query,onExpired}) {
  const [page,setPage] = useState(1)
  const {data,error} = useResource(query+'&page='+page,onExpired)
  if(!data) return <Pending error={error}/>
  return <>
    <Grid rows={data.rows} columns={{wo:'Work order',store:'Store',release:'Release',equipment:'Equipment',status:'Status',
      reported_technician:'Reported technician',store_progress:'Whole store'}} />
    <Pager page={page} setPage={setPage} total={data.parts.total} allowJump />
    <EquipmentDownloads query={query} parts={data.parts} label="monthly orders"/>
  </>
}

function StoreTargets({rows,targets,apply}) {
  return <details><summary>Compare completed stores with targets</summary>
    <p>Enter the total you expected to be complete by each month end for this portfolio. These values apply only to this view and its downloads. Blank means unknown. Missing or partial evidence leaves the difference blank.</p>
    <form className="filterbar" onSubmit={event=>{
      event.preventDefault()
      const next={...targets}
      for(const [month,value] of new FormData(event.currentTarget)){
        if(value==='')delete next[month]
        else next[month]=value
      }
      apply(next)
    }}>
      {rows.filter(r=>r.orders).map(r=><label key={r.month} className="select-control">
        Store target · {r.month}<input type="number" min="0" max="999999" step="1" name={'goal_'+r.month}
          defaultValue={targets['goal_'+r.month]??''}/></label>)}
      <Button type="submit">Compare store targets</Button>
      {Object.keys(targets).length>0 && <Button type="button" onClick={()=>apply({})}>Clear store targets</Button>}
    </form>
  </details>
}

export default function EquipmentTrend({workspace,path,filters,name,population,onExpired,cutoff}) {
  const enabled = useEnabled()
  const [travel,showTravel] = useState(false)
  const [targets,applyTargets]=useState({})
  const [months,setMonths] = useState('6')
  const [from,start] = useState(cutoff.slice(0,4)+'-01')
  const [to,end] = useState(cutoff.slice(0,7))
  const [detail,open] = useState(null)
  const params = new URLSearchParams({...filters,population,technician:name})
  params.delete('overview_technician')
  if(!population)params.delete('population')
  const query = path+'/trend?'+params+'&'+new URLSearchParams({months,from,to,...targets})
  const {data,error} = useResource(query,onExpired)
  const selected = data?.rows.find(r=>r.snapshot===detail && r.orders)
  return <SectionActions title="Technician trend" help="Review the latest report in each month through this snapshot. Select a month to inspect the underlying orders. For example, 81% to 87% on identical eligible orders is a gain of 6 percentage points. Workload changes and open counts provide context.">
    <div className="filterbar">
      <Select label="Trend period" value={months} onChange={v=>{setMonths(v);open(null)}} options={[
        ...['3','6','12'].map(value=>({value,label:value+' months'})),{value:'custom',label:'Custom range'}]}/>
      {months==='custom' && <>
        <label>First month <input type="month" value={from} max={to} onChange={e=>start(e.target.value)}/></label>
        <label>Last month <input type="month" value={to} min={from} max={cutoff.slice(0,7)} onChange={e=>end(e.target.value)}/></label>
      </>}
    </div>
    {!data?<Pending error={error}/>:<>
      <p>{data.context}</p>
      <p>Snapshot totals use the selected reporting filters and technician population. Store and status drill-downs stay separate. Higher completion means more eligible work closed. Whole-store completion includes work assigned to others and orders outside the display filters. Changes exclude partial months, gaps and changes in eligible orders, releases or reported assignments. The directory resolves names today. Individual completion credit and historical targets are unavailable.</p>
      <StoreTargets key={query} rows={data.rows} targets={targets} apply={applyTargets}/>
      <Grid rows={data.rows} columns={{month:'Month',coverage:'Coverage',closed:'Done',eligible:'Eligible',open:'Open',unknown:'Unknown',
        completion:'Complete %',change_pp:'Change (pp)',complete_stores:'Stores complete',stores:'Reported stores',check_stores:'Stores to check',
        ...(data.rows.some(r=>r.entered_store_target!=null) && {entered_store_target:'Entered target',stores_vs_target:'Stores vs target'}),
        added:'Added',removed:'Removed',note:'Comparison',file:'File',as_of:'Through'}}
        action={r=>r.orders?<Button onClick={()=>open(detail===r.snapshot?null:r.snapshot)}>{detail===r.snapshot?'Close month':'Orders · '+r.month}</Button>:'—'} />
      <EquipmentDownloads query={query} parts={data.parts} label="technician trend"/>
      {enabled('GPS Activity & Store Visits') && data.travel_employee && <>
        <Button aria-expanded={travel} onClick={()=>showTravel(!travel)}>{travel?'Hide GPS travel':'Show GPS travel'}</Button>
        {travel && <Suspense fallback={<Pending/>}><Travel key={query} workspace={workspace} onExpired={onExpired}
          employee={String(data.travel_employee)} first={data.rows[0].month} last={data.rows.at(-1).month} cutoff={cutoff}/></Suspense>}
      </>}
      {selected && <><h4>{selected.month} · {selected.file}</h4>
        <Orders key={selected.snapshot} query={query+'&detail_month='+selected.month+'&detail_snapshot='+selected.snapshot} onExpired={onExpired}/></>}
    </>}
  </SectionActions>
}
