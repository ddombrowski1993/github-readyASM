import React, { lazy, Suspense, useEffect, useState } from 'react'
import { Button, SearchBox, Select } from './ui'
import { Pending, useResource } from './live'
import { EquipmentDownloads, Grid, Pager } from './workflows'
import SectionActions from './SectionActions'

const SavedMap = lazy(()=>import('./PmtSavedMap'))

const fraction = (done, total) => total ? done + '/' + total + ' · ' + (100*done/total).toFixed(1) + '%' : 'Unavailable'
const rate = (done,total) => total ? done/total : null
const points = value => (value>0?'+':'')+value.toFixed(1)+' pp'
const dates = source => source.file + ' #' + source.id + ' · As of ' + source.date + ' · Uploaded ' + new Date(source.imported_at).toLocaleString()

function Detail({ path, onExpired, map, initialPage }) {
  const [showMap, setShowMap] = useState(false)
  const [page, setPage] = useState(initialPage || 1)
  const {data,error} = useResource(path + '&page=' + page, onExpired)
  return !data ? <Pending error={error}/> : <>
    <p>{data.label} · {data.total} order{data.total===1?'':'s'} across {data.stores} identified store{data.stores===1?'':'s'}. Absent means the report did not contain the order.</p>
    {data.stores>0 && map && map(page)}
    {data.saved_visits && <details onToggle={event=>setShowMap(event.currentTarget.open)}>
      <summary>Map matching historical visits · {data.saved_visits.length}</summary>
      <p>Read-only schedule history across all matching orders. Technician names and locations use current directory records.</p>
      {showMap && <Suspense fallback={<Pending/>}>
        <SavedMap title="Historical visits at matching stores" rows={data.saved_visits} fitKey={path}/>
      </Suspense>}
    </details>}
    <Grid rows={data.rows.map(row=>({...row, earlier_portfolio:row.earlier_portfolio?'Yes':'No',
      later_portfolio:row.later_portfolio?'Yes':'No'}))} id="wo" columns={{store:'Store',wo:'Order',
      ...(data.rows[0]?.exclusion_reason && {exclusion_reason:'Why excluded'}),equipment:'Equipment',release:'Release',
      ...(data.label==='Portfolio' && {earlier_portfolio:'In earlier portfolio',later_portfolio:'In later portfolio'}),
      prior:'Earlier status',current:'Later status',prior_assignment:'Earlier assignment',current_assignment:'Later assignment',
      prior_store:'Earlier store',current_store:'Later store',prior_release:'Earlier release',current_release:'Later release',completed_by:'Completed by'}}/>
    <Pager page={page} total={data.total} setPage={setPage} allowJump />
    {data.total>0 && <EquipmentDownloads parts={data.parts} query={path} label="reported orders"/>}
  </>
}

export default function EquipmentChanges({ initial, data, path, previous, current, onExpired, mapLink }) {
  const [measure,setMeasure] = useState(initial?.measure || 'Work orders')
  const [more,setMore] = useState(initial?.more || false)
  const [perspective,setPerspective] = useState('Assigned workload')
  const [order,setOrder] = useState(initial?.order || '')
  const [detail,setDetail] = useState(initial?.detail || '')
  const [name,setName] = useState(initial?.name || '')
  const results = {measure, more, order, name}
  const stores = measure === 'Stores'
  const counts = {added:'Added',missing:'Missing',incoming:'Transferred in',outgoing:'Transferred out',
    reopened:'Reopened',cancelled:'Cancelled',unknown:'Unknown',uncertain:'Check identity',unlocated:'Missing store number'}
  const detailHeading = React.useRef(null)
  useEffect(()=>{if(detail)detailHeading.current?.focus()},[detail])
  const days = (Date.parse(current.date)-Date.parse(previous.date))/86400000
  const [search,setSearch] = useState(initial?.name?.trim() || '')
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
    change:stores ? row.stores_gain : row.gain,
    raw:stores ? row.stores_portfolio_change : row.portfolio_change,
    finished:(stores ? row.comparable_stores : row.matched) ? (stores ? row.new_stores : row.newly) : null,
    excluded0:(stores ? row.stores0-row.comparable_stores : row.eligible0-row.matched),
    excluded1:(stores ? row.stores1-row.comparable_stores : row.eligible1-row.matched),
  }))
  const sortKey = order.replace(/^-/,'')
  const ties = new Map()
  if (order) {
    for(const row of rows)if(typeof row[sortKey]==='number')ties.set(row[sortKey],(ties.get(row[sortKey])||0)+1)
    const key = sortKey
    rows.sort((a,b) => {
      if (a[key] == null || b[key] == null) return Number(a[key] == null) - Number(b[key] == null)
      return (order.startsWith('-') ? -1 : 1) * (typeof a[key] === 'string' ? a[key].localeCompare(b[key]) : a[key]-b[key])
    })
  }
  function drill(row,change,label,title,unit='orders') {
    const selection={assignment:row.key,measure:unit,change}
    return <Button title={title+' · '+row.technician} onClick={() => setDetail({
      selection,technician:row.technician,title
    })}>{label}</Button>
  }
  function count(row,field,title) {
    return row[field] ? drill(row,field,row[field],title,field.startsWith('done')?'stores':'orders') : 0
  }
  const unit = stores?'stores':'orders'
  const help = <>Compare the same eligible orders at both cutoffs. A transfer can raise the raw completion percentage without any new closures.
    Select a gain or count to inspect matching orders. A store comparison requires unchanged order membership. Viewing results leaves both reports unchanged.</>
  return <SectionActions title="Since last report" status={days ? days + ' calendar days' : 'Same-date restatement'} help={help}>
    <p>{current.label} · PMT · {current.cycle} · Upload times in {Intl.DateTimeFormat().resolvedOptions().timeZone}</p>
    <p>{dates(previous)}<br/>{dates(current)}</p>
    <p>{Object.entries(data.scope||{}).map(([key,value])=>key+' · '+value).join(' / ')||'All report records'}</p>
    <div className="filterbar">
      <Select label="Credit perspective" options={['Assigned workload','Completed by']} value={perspective} onChange={setPerspective}/>
      <Select label="Compare by" options={['Work orders','Stores']} value={measure} onChange={value => {setMeasure(value);setDetail('');setOrder('')}}/>
    </div>
    {perspective === 'Completed by' ? <p>Completed by unknown. These reports record assignments without verified completion credit.</p> : <>
      {data.visit_plan && <p>{data.visit_plan} · Scheduled visits count all technicians at the later report’s eligible stores. Shared stores may appear on several rows. {data.visit_history?'This saved schedule is read-only. Store numbers use the current directory.':'This schedule reflects its current revision.'}</p>}
      <p>Reported assignments include help from others. Matched change compares the same eligible work. pp means percentage points.
        Newly complete means newly shown complete between reports. Daily rates and peaks require verified timestamps and workdays, which these reports lack.</p>
      <div className="filterbar">
        <SearchBox placeholder="Find reported assignment…" value={name} onChange={value => {setName(value);setDetail('')}}/>
        <Button aria-pressed={more} onClick={() => {setMore(!more);setOrder('')}}>{more ? 'Fewer columns' : 'More columns'}</Button>
      </div>
      <p>{rows.length} reported assignment{rows.length===1?'':'s'} · {rows.filter(row=>row.sample).length} with comparable {unit}.
        {more && ' Raw portfolio change compares each report’s own percentage. Transfers can raise it without new completions. Select an excluded count to see why eligible work fell outside the matched group at that cutoff. Other change counts refer to orders and can overlap.'}</p>
      <Grid id="key" order={order} onOrder={setOrder} columns={{technician:'Reported assignment',previous:'Previous portfolio',current:'Current portfolio',
        open:'Open orders',sample:'Matched',change:'Matched change',finished:'Newly complete',...(more && {
          raw:'Raw portfolio change',stores1:'Assigned stores',done0:'Earlier completed stores',done1:'Completed stores',
          eligible1:'Eligible orders',closed0:'Earlier completed orders',closed1:'Completed orders',
          excluded0:'Excluded earlier '+unit,excluded1:'Excluded later '+unit,
          ...(data.visit_plan && {scheduled_visits:'Scheduled visits'}), orders_per_store:'Orders per store',...counts,
        })}} rows={rows.map(row => ({...row,
          technician:<>{row.technician}{ties.get(row[sortKey])>1 && <small> · Tied ({ties.get(row[sortKey])})</small>}</>,
          open:count(row,'open','Open orders'),
          ...(more && {
            excluded0:row.excluded0 ? drill(row,'excluded0',row.excluded0,'Excluded earlier '+unit,unit) : 0,
            excluded1:row.excluded1 ? drill(row,'excluded1',row.excluded1,'Excluded later '+unit,unit) : 0,
            raw:row.raw==null?'Unavailable':drill(row,'portfolio',points(row.raw),'Raw portfolio change',unit),
            done0:count(row,'done0','Earlier completed stores'),done1:count(row,'done1','Completed stores'),
            closed0:count(row,'closed0','Earlier completed orders'),closed1:count(row,'closed1','Completed orders'),
            ...Object.fromEntries(Object.entries(counts).map(([field,title])=>[field,count(row,field,title)]))
          }),
          previous:stores ? fraction(row.done0,row.stores0) : fraction(row.closed0,row.eligible0),
          current:stores ? fraction(row.done1,row.stores1) : fraction(row.closed1,row.eligible1),
          orders_per_store:row.orders_per_store?.toFixed(1),
          change:row.sample ? drill(row,'all',points(row.change),'Matched '+unit,unit) : 'Unavailable',
          finished:row.sample ? drill(row,'new',row.finished,'Newly complete '+unit,unit) : 'Unavailable',
          sample:<>
            {row.sample ? <>{fraction(stores ? row.stores_before : row.before,row.sample)} → {fraction(stores ? row.stores_after : row.after,row.sample)}</> : 'No comparable work'}
            {(row.excluded0 > 0 || row.excluded1 > 0) && <small> · Excluded {row.excluded0} earlier, {row.excluded1} later{!more && ' · See More columns'}</small>}
          </>,
        }))} />
      {parts && rows.length > 0 && <EquipmentDownloads parts={parts} query={query} label="assignment changes"/>}
      {detail && <>
        <h4 ref={detailHeading} tabIndex={-1}>{detail.technician} · {detail.title}</h4>
        <p>As of {previous.date} → {current.date}. {data.visit_history?'The historical map shows saved visits at matching stores.':'The map shows all orders at matching stores in the selected schedule.'}</p>
        {detail.selection.change==='portfolio' && <p>Membership shows which orders counted at each cutoff.
          {stores && ' Store results include other technicians’ orders at the selected stores.'}</p>}
        <Button onClick={()=>setDetail('')}>Close order details</Button>
        <Detail key={JSON.stringify(detail)} path={path+'&'+new URLSearchParams(detail.selection)} onExpired={onExpired}
          initialPage={detail.page}
          map={detail.selection.assignment && mapLink && (page => mapLink({...detail.selection,previous:String(previous.id)},
            {...results, detail:{...detail, page}}))}/>
      </>}
      {!detail && !name.trim() && mapLink && mapLink({}, results)}
    </>}
  </SectionActions>
}
