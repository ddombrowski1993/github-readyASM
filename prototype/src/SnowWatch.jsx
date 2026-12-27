import React, {useEffect, useRef, useState} from 'react'
import {CloudSnow, MapPin} from 'lucide-react'
import {Button, Panel, Select} from './ui'
import GeographicMap, {located} from './GeographicMap'
import './snowWatch.css'

const bands = {
  red: ['4″ or more', '#dc2626'],
  orange: ['3″ to under 4″', '#f97316'],
  yellow: ['2″ to under 3″', '#facc15'],
}
const color = row => bands[row.peak?.level]?.[1] || (row.issue || row.partial ? '#64748b' : '#94a3b8')
const cityOf = row => row.city?.trim() ? [row.city.trim(),row.state?.trim()].filter(Boolean).join(', ')
  : row.near ? 'Near '+[row.near,row.near_state].filter(Boolean).join(', ') : 'City missing'
const count = n => n + (n === 1 ? ' store' : ' stores')
const outlooks = Array.from({length:14},(_,i)=>({value:String(i+1),label:i<2?(i+1)*24+' hours':(i+1)+' days'}))
const amount = row => row.peak ? row.peak.inches+'″ peak'+(row.peak.estimate?' · Model estimate':'') : row.issue ||
  (row.outside?'Outside forecast period':row.partial?'Limited forecast':row.boundary?'Snow near outlook cutoff':
    row.day?'No trigger on this day':'Below 2″ in available forecast')
const describe = row => [row.address, row.place, row.owner, amount(row),
  row.peak && '2″ by '+row.alerts[0].by, row.peak && row.peak.start+' – '+row.peak.end,
  row.nws_through && 'NWS through '+row.nws_through+' · Model estimates after that',
  row.issued && 'Forecast through '+row.through, row.partial && !row.outside && (row.coverage_note || 'Incomplete coverage')]

function summarize(rows, day) {
  const distinct = new Map()
  for (const row of rows) {
    const alerts = day ? row.alerts?.filter(event=>event.day===day) : row.alerts
    const peak = alerts?.reduce((max,a)=>!max || Number(a.inches)>Number(max.inches) ? a : max, null)
    const id = row.store_number.trim().toUpperCase()
    const previous = distinct.get(id)
    const outside = Boolean(day && !peak && row.through_day && day > row.through_day)
    const partial = day && row.covered_days ? !row.covered_days.includes(day) : row.partial
    const score = peak ? Number(peak.inches) : row.issue ? -1 : outside ? -.5 : partial ? 0 : 1
    const boundary = row.boundary && (!day || day===row.through_day)
    if (!previous || previous.score < score) distinct.set(id,{...row,alerts,id,place:cityOf(row),peak,score,day,outside,partial,boundary})
  }
  return [...distinct.values()].sort((a,b)=>b.score-a.score || a.place.localeCompare(b.place) || a.id.localeCompare(b.id))
}

function Coverage({stores, day, days}) {
  const forecasts = stores.filter(row=>row.through)
  if (!forecasts.length) return null
  const complete = forecasts.filter(row=>day ? !row.partial : row.next24).length
  const outside = forecasts.filter(row=>row.outside).length
  const full = forecasts.filter(row=>row.complete).length
  const extended = forecasts.filter(row=>row.model_run).length
  const limited = forecasts.filter(row=>row.extension_missing).length
  const endings = new Map()
  for (const row of forecasts) {
    const group = endings.get(row.through) || {time:row.end_time, through:row.through, stores:0}
    group.stores++
    endings.set(row.through,group)
  }
  const groups = [...endings.values()].sort((a,b)=>a.time-b.time)
  return <div className="snow-coverage">
    <b>{day?'Selected day':'Next 24 hours'} · {complete} of {count(stores.length)} covered</b>
    {!day && days>1 && <span>Full {outlooks[days-1].label} · {full} of {count(stores.length)} covered</span>}
    {groups.length===1 ? <span>Forecast through {groups[0].through}</span> :
      <details>
        <summary>Forecasts end at different times · Earliest end {groups[0].through}</summary>
        {groups.map(group=><p key={group.through}>{count(group.stores)} · Through {group.through}</p>)}
      </details>}
    {outside>0 && <p>{count(outside)} outside the forecast period for this day.</p>}
    {extended>0 && <p>Extended model estimates for {count(extended)} after local forecasts end. Use for planning and recheck closer to the storm.</p>}
    {limited>0 && <p>Extended forecast unavailable for {count(limited)}. Snow risk after the local forecast ends is unknown.</p>}
    {forecasts.some(row=>row.boundary) && <p>Some snow periods end after this outlook. Only totals due within the selected time count.</p>}
  </div>
}

function CoverageWarnings({rows, city}) {
  const reasons = new Map()
  const uncertain = rows.filter(row=>(row.issue || row.partial) && (!city || cityOf(row)===city))
  if (!uncertain.length) return null
  for (const row of uncertain) {
    const reason = row.issue || row.coverage_note || 'Partial forecast through '+row.through
    if (!reasons.has(reason)) reasons.set(reason,[])
    reasons.get(reason).push('#'+row.store_number+' · '+cityOf(row)+' · '+row.owner)
  }
  return <details className="snow-warning">
    <summary>Incomplete coverage · {uncertain.length} {uncertain.length===1?'record':'records'}</summary>
    <p>Missing data can hide a plow trigger. Expand a reason to see the stores.</p>
    <div>{[...reasons].map(([reason,items])=><details key={reason}>
      <summary>{reason} · {items.length}</summary>
      {items.map((text,i)=><p key={i}>{text}</p>)}
    </details>)}</div>
  </details>
}

function SnowResults({data, managed}) {
  const [city,setCity] = useState('')
  const [band,choose] = useState('hit')
  const [focus,locate] = useState(null)
  const [day,selectDay] = useState('')
  const days = new Map(data.rows.flatMap(row=>(row.alerts || []).map(a=>[a.day,a.by.split(' · ')[0]])))
  const all = summarize(data.rows,day)
  const covered = all.some(row=>!row.issue)
  const affected = all.filter(row=>row.peak)
  const cityCount = new Set(affected.map(row=>row.place)).size
  const cities = new Map()
  for (const row of all) {
    const group = cities.get(row.place) || {place:row.place,total:0,hits:0,level:row.peak?.level}
    group.total++
    if (row.peak) group.hits++
    cities.set(row.place,group)
  }
  const groups = [...cities.values()].sort((a,b)=>b.hits-a.hits || a.place.localeCompare(b.place))
  const inCity = all.filter(row=>!city || row.place===city)
  const hits = inCity.filter(row=>row.peak)
  const shown = band==='all' ? inCity : band==='hit' ? hits : hits.filter(row=>row.peak.level===band)
  const first = shown.filter(s=>s.peak).sort((a,b)=>a.alerts[0].order-b.alerts[0].order)[0]
  const mapped = shown.filter(located)
  const cells = new Map()
  for (const row of mapped) {
    if (!row.geometry || !row.peak || row.peak.estimate) continue
    const group = cells.get(row.grid) || []
    group.push(row)
    cells.set(row.grid,group)
  }
  const areas = [...cells.values()].map(group=>{
    const row=group[0]
    const label=amount(row)+' · '+count(group.length)
    return {geometry:row.geometry, color:color(row), fillOpacity:.48, area_name:label,
      popup:label+' · '+[...new Set(group.map(s=>s.place))].join(' / ')+' · '+group.map(s=>'#'+s.store_number).join(', ')+' · 2″ by '+row.alerts[0].by}
  })
  function selectCity(place) {
    setCity(place)
    choose(place && !cities.get(place)?.hits ? 'all' : 'hit')
    locate(null)
  }
  return <div className="snow-results">
    {data.done && days.size>0 && <Select label="Trigger day" value={day} onChange={value=>{
      selectDay(value); selectCity('')
    }} options={[{label:'All forecast days',value:''},...Array.from(days.keys()).sort().map(value=>({label:days.get(value),value}))]}/>}
    <div role="status">
      {covered ? <><b>{count(affected.length)} at 2″ or more</b> across {cityCount} {cityCount===1?'city':'cities'}</> :
        <b>{data.done?'Snowfall coverage unavailable':'Checking forecasts…'}</b>}
      {' · '}{data.rows.length} of {data.total} records checked{!data.done && ' · Results so far'}
      {data.done && data.rows.length>all.length && <p>Duplicate store numbers count once, using the highest forecast.</p>}
    </div>
    {first && <p className="snow-first"><b>First 2″ forecast</b> · {first.place} by {first.alerts[0].by}</p>}
    {!!data.unavailable.length && <p role="alert">Unavailable workspaces · {data.unavailable.join(', ')}</p>}
    {data.done && <Coverage stores={inCity} day={day} days={data.days || 7}/>}
    <CoverageWarnings rows={data.rows} city={city}/>
    {!data.total && data.done && <p>No active stores were available in this scope.</p>}
    {covered && <>
      <div className="snow-bands">
        {[['hit','2″ or more',hits.length], ...Object.entries(bands).map(([key,[label]])=>
          [key,label,hits.filter(row=>row.peak.level===key).length])].map(([key,label,n])=>
          <button key={key} type="button" aria-pressed={key===band} onClick={()=>choose(key)}
            style={{'--band':bands[key]?.[1] || 'var(--primary)'}}><strong>{n}</strong>{label}</button>)}
      </div>
      <div className="snow-cities" aria-label="Stores at the plow threshold by city">
        <button type="button" aria-pressed={!city} onClick={()=>selectCity('')}>All cities</button>
        {groups.filter(g=>g.hits).map(g=><button key={g.place} type="button" aria-pressed={city===g.place}
          onClick={()=>selectCity(g.place)}><span style={{background:bands[g.level][1]}}/>{g.place} · {g.hits} of {g.total}</button>)}
      </div>
      <div className="daily-actions">
        <Select label="Store city" value={city} onChange={selectCity}
          options={[{label:'All cities',value:''},...groups.map(g=>({label:g.place+' · '+g.hits+' of '+g.total,value:g.place}))]}/>
        <label className="checkbox-row"><input type="checkbox" checked={band==='all'}
          onChange={e=>choose(e.target.checked?'all':'hit')}/> Include stores below 2″ or unknown</label>
      </div>
      {data.done && <div className="snow-detail">
        <b>{city || 'All cities'} · {count(shown.length)} shown</b>
        {!shown.length && <p>No matching stores in the available forecast. Select another band or include all stores.</p>}
        {!!mapped.length && <GeographicMap title="Snowfall heat map" stores={mapped} areas={areas}
          areaFitLabel="Fit snow areas" fitKey={day+'|'+city+'|'+band} colorFor={color} haloFor={row=>row.peak && color(row)}
          describe={describe} focusPoint={focus} selected={focus?[focus.id]:[]}/>}
        {!!mapped.length && <p>Tap a pin for store details. Shading shows local forecast cells. Model estimates use pins only. Gray pins have a lower or unknown total.</p>}
        <div className="snow-list">{shown.map(row=><article key={row.id} style={{'--band':color(row)}}>
          <div><b>#{row.store_number} · {row.place}</b><small>{row.address}{managed && ' · '+row.owner}</small></div>
          <div><b>{amount(row)}</b>{row.alerts?.map(event=><small key={event.order}>
            {event.estimate?'Model estimate · ':''}2″ by {event.by} · {event.inches}″ from {event.start} to {event.end}</small>)}
            {row.issued && <small>NWS issued {row.issued} · Through {row.nws_through || row.through}{row.partial && !row.outside?' · Partial forecast':''}</small>}
            {row.model_run && <small>Model run {row.model_run} · Through {row.through}</small>}</div>
          {located(row) && <Button icon={MapPin} aria-label={'Locate store '+row.store_number} onClick={()=>{
            locate({...row})
            document.querySelector('.snow-detail .leaflet-viewport')?.scrollIntoView({block:'center'})
          }}>Locate</Button>}
        </article>)}</div>
      </div>}
    </>}
    <small>National Weather Service · Checked {new Date(data.checked).toLocaleTimeString()} · Local forecasts may be cached for 30 minutes. Times use each store’s time zone. Verify lot conditions before dispatch.
      {data.rows.some(row=>row.model_run) && <> Extended estimates derived from <a href="https://registry.opendata.aws/open-meteo/" target="_blank" rel="noreferrer">ECMWF IFS via Open-Meteo</a> (<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0</a>), using a 7-to-1 snow estimate.</>}</small>
  </div>
}

export default function SnowWatch({path,scope,manager,onExpired}) {
  const [days,setDays] = useState('7')
  const [data,setData] = useState(null)
  const [busy,setBusy] = useState(false)
  const [error,tell] = useState('')
  const [open,show] = useState(true)
  const request = useRef(null)
  useEffect(()=>()=>request.current?.abort(),[])
  async function check(selected) {
    const controller = new AbortController()
    request.current = controller
    setBusy(true); setData(null); show(true); tell('')
    try {
      const params = new URLSearchParams({view:'snow',scope,days:selected,...(manager?{reporting_manager:manager}:{})})
      const response = await fetch('/api/'+path+'?'+params,{signal:controller.signal})
      if (response.status===401) return onExpired()
      if (!response.ok) throw new Error()
      const reader=response.body.getReader(), decoder=new TextDecoder()
      let buffer='', current={rows:[]}
      for (;;) {
        const {value,done}=await reader.read()
        if (done) break
        const lines=(buffer+decoder.decode(value,{stream:true})).split('\n')
        buffer=lines.pop()
        for (const line of lines) {
          const part=JSON.parse(line)
          current={...current,...part,rows:current.rows.concat(part.rows || [])}
        }
        if (current.checked) setData(current)
      }
      if (!current.done || current.total!==current.rows.length) throw new Error()
    } catch {
      if (!controller.signal.aborted) tell('Snow check interrupted. Try again to check all stores.')
      setData(null)
    } finally {setBusy(false)}
  }
  return <Panel className="snow-watch" title="Snow plow watch"
    subtitle="All active stores · 2″ of forecast snow within 24 hours, including overnight"
    action={<div className="daily-actions">
      <Select label="Snow outlook" value={days} options={outlooks} disabled={busy} onChange={value=>{
        setDays(value)
        if (data) check(value)
      }}/>
      {data?.done && <Button aria-expanded={open} onClick={()=>show(!open)}>{open?'Hide results':'Show results'}</Button>}
      <Button variant="primary" icon={CloudSnow} onClick={()=>busy ? request.current.abort() : check(days)}>
        {busy?'Stop check':data?'Refresh snow':'Check snowfall'}</Button>
    </div>}>
    {error && <p role="alert">{error}</p>}
    {busy && !data && <p role="status">Finding active stores…</p>}
    {data && open && <SnowResults data={data} managed={scope==='managed'}/>}
  </Panel>
}
