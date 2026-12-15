import React, { useEffect, useState } from 'react'
import { Button, SearchBox, Select } from './ui'
import { Pending, useResource } from './live'
import { EquipmentDownloads, Grid, Pager } from './workflows'
import SectionActions from './SectionActions'

const fraction = (done, total) => total ? done + '/' + total + ' · ' + (100*done/total).toFixed(1) + '%' : 'Unavailable'
const rate = (done,total) => total ? done/total : null
const dates = source => source.file + ' #' + source.id + ' · As of ' + source.date + ' · Uploaded ' + new Date(source.imported_at).toLocaleString()

function Detail({ path, onExpired }) {
  const [page, setPage] = useState(1)
  const {data,error} = useResource(path + '&page=' + page, onExpired)
  return !data ? <Pending error={error}/> : <>
    <Grid rows={data.rows} id="wo" columns={{store:'Store',wo:'Order',equipment:'Equipment',release:'Release',
      prior:'Earlier status',current:'Later status',assignment:'Assignment at both dates',completed_by:'Completed by'}}/>
    <Pager page={page} total={data.total} setPage={setPage} allowJump />
    <EquipmentDownloads parts={data.parts} query={path} label="comparable orders"/>
  </>
}

export default function EquipmentChanges({ data, path, previous, current, onExpired, mapLink }) {
  const [measure,setMeasure] = useState('Work orders')
  const [more,setMore] = useState(false)
  const [perspective,setPerspective] = useState('Assigned workload')
  const [order,setOrder] = useState('')
  const [detail,setDetail] = useState('')
  const [name,setName] = useState('')
  const stores = measure === 'Stores'
  const days = (Date.parse(current.date)-Date.parse(previous.date))/86400000
  const [search,setSearch] = useState('')
  useEffect(() => {
    const timer = setTimeout(() => setSearch(name.trim()),300)
    return () => clearTimeout(timer)
  },[name])
  const query = path + '&name=' + encodeURIComponent(search)
  const filtered = data.changes.filter(row => row.technician.toLowerCase().includes(name.trim().toLowerCase()))
  const downloads = useResource(search ? query : null,onExpired)
  const parts = name.trim() !== search ? null : search ? downloads.data?.parts : data.parts
  const rows = filtered.map(row => ({
    ...row, previous:stores ? rate(row.done0,row.stores0) : rate(row.closed0,row.eligible0),
    current:stores ? rate(row.done1,row.stores1) : rate(row.closed1,row.eligible1),
    sample:stores ? row.comparable_stores : row.matched,
    change:stores ? row.stores_gain : row.gain, finished:stores ? row.new_stores : row.newly,
  }))
  if (order) {
    const key = order.replace(/^-/,'')
    rows.sort((a,b) => {
      if (a[key] == null || b[key] == null) return Number(a[key] == null) - Number(b[key] == null)
      return (order.startsWith('-') ? -1 : 1) * (typeof a[key] === 'string' ? a[key].localeCompare(b[key]) : a[key]-b[key])
    })
  }
  function drill(row,newly,label) {
    if (!row.sample) return 'Unavailable'
    return <Button onClick={() => setDetail({
      assignment:row.key,measure:stores?'stores':'orders',change:newly?'new':'all',
    })}>{label}</Button>
  }
  const help = <>Compare the same eligible orders at both cutoffs. A transfer can raise the raw completion percentage without any new closures.
    Select a gain or count to inspect matching orders. A store comparison requires unchanged order membership. Viewing results leaves both reports unchanged.</>
  return <SectionActions title="Since last report" status={days ? days + ' calendar days' : 'Same-date restatement'} help={help}>
    <p>{current.label} · PMT · {current.cycle} · Upload times in {Intl.DateTimeFormat().resolvedOptions().timeZone}</p>
    <p>{dates(previous)}<br/>{dates(current)}</p>
    <div className="filterbar">
      <Select label="Credit perspective" options={['Assigned workload','Completed by']} value={perspective} onChange={setPerspective}/>
      <Select label="Compare by" options={['Work orders','Stores']} value={measure} onChange={value => {setMeasure(value);setDetail('')}}/>
    </div>
    {perspective === 'Completed by' ? <p>Completed by unknown. These reports record assignments without verified completion credit.</p> : <>
      {data.visit_plan && <p>{data.visit_plan} · Scheduled visits count all technicians at the later report’s eligible stores. Shared stores may appear on several rows. This schedule reflects its current revision.</p>}
      <p>Reported assignments include help from others. Change uses matched work only. pp means percentage points.
        Newly complete means newly shown complete between reports. Daily rates and peaks require verified timestamps and workdays, which these reports lack.</p>
      <div className="filterbar">
        <SearchBox placeholder="Find reported assignment…" value={name} onChange={value => {setName(value);setDetail('')}}/>
        <Button aria-pressed={more} onClick={() => setMore(!more)}>{more ? 'Fewer columns' : 'More columns'}</Button>
      </div>
      <Grid id="key" order={order} onOrder={setOrder} columns={{technician:'Reported assignment',previous:'Previous portfolio',current:'Current portfolio',
        open:'Open orders',sample:'Matched',change:'Change',finished:'Newly complete',...(more && {
          ...(data.visit_plan && {scheduled_visits:'Scheduled visits'}), orders_per_store:'Orders per store',added:'Added',missing:'Missing',incoming:'Transferred in',outgoing:'Transferred out',
          reopened:'Reopened',cancelled:'Cancelled',unknown:'Unknown',uncertain:'Check identity',
        })}} rows={rows.map(row => ({...row,
          previous:stores ? fraction(row.done0,row.stores0) : fraction(row.closed0,row.eligible0),
          current:stores ? fraction(row.done1,row.stores1) : fraction(row.closed1,row.eligible1),
          orders_per_store:row.orders_per_store?.toFixed(1),
          change:row.sample ? drill(row,false,(row.change > 0 ? '+' : '') + row.change.toFixed(1) + ' pp') : 'Unavailable',
          finished:drill(row,true,row.finished), sample:row.sample ? <>
            {fraction(stores ? row.stores_before : row.before,row.sample)} → {fraction(stores ? row.stores_after : row.after,row.sample)}
          </> : 'No comparable work',
        }))} />
      {parts && rows.length > 0 && <EquipmentDownloads parts={parts} query={query} label="assignment changes"/>}
      {detail && <>
        <h4>{detail.assignment} · {detail.change==='new'?'Newly complete':'Matched'} {detail.measure}</h4>
        <p>As of {previous.date} → {current.date}. The map shows all orders at matching stores in the selected schedule.</p>
        {mapLink && mapLink({...detail,previous:String(previous.id)})}
        <Detail key={JSON.stringify(detail)} path={path+'&'+new URLSearchParams(detail)} onExpired={onExpired}/>
      </>}
      {!detail && !name.trim() && mapLink && mapLink({})}
    </>}
  </SectionActions>
}
