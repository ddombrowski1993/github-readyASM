import React, { useEffect, useMemo, useState } from 'react'
import { ChevronLeft, ChevronRight, ClipboardList, Download, MapPin, Minus, Plus } from 'lucide-react'
import { useResource, Pending } from './live'
import { Button, Panel, Progress, SearchBox, Select, Stat } from './ui'

function Grid({ columns, rows, id }) {
  return <div className="table-wrap"><table><thead><tr>{Object.values(columns).map(name => <th scope="col" key={name}>{name}</th>)}</tr></thead>
    <tbody>{rows.map((row, index) => <tr key={row[id] ?? index}>{Object.keys(columns).map(key => <td key={key}>{row[key] ?? '—'}</td>)}</tr>)}</tbody></table>
    {!rows.length && <p className="empty">No records match this view.</p>}</div>
}

function Pager({ page, total, setPage }) {
  return <div className="pagination"><span>{total.toLocaleString()} results</span><div>
    <Button icon={ChevronLeft} disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
    <span>Page {page}</span>
    <Button icon={ChevronRight} disabled={page * 25 >= total} onClick={() => setPage(page + 1)}>Next</Button>
  </div></div>
}

function useSearch() {
  const [text, setText] = useState('')
  const [search, setSearch] = useState('')
  useEffect(() => {
    const timer = setTimeout(() => setSearch(text), 250)
    return () => clearTimeout(timer)
  }, [text])
  return [text, setText, search]
}

const validPoint = point => Array.isArray(point) && Number.isFinite(point[0]) && Number.isFinite(point[1])
function territoryRings(geometry) {
  if (geometry?.type === 'Polygon' && Array.isArray(geometry.coordinates)) return [geometry.coordinates]
  if (geometry?.type === 'MultiPolygon' && Array.isArray(geometry.coordinates)) return geometry.coordinates
  return []
}

function RegionMap({ stores, areas = [], routes = [], describe, title }) {
  const [active, setActive] = useState(null)
  const [zoom, setZoom] = useState(1)
  const points = stores.filter(row => Number.isFinite(row.latitude) && Number.isFinite(row.longitude))
  const shapes = areas.map(area => ({ ...area, polygons: territoryRings(area.geometry) }))
  const coordinates = [...points.map(row => [row.longitude, row.latitude]),
    ...shapes.flatMap(area => area.polygons.flat(2)).filter(validPoint)]
  if (!coordinates.length) return <p className="empty">No coordinates were recorded for this view.</p>
  const bounds = coordinates.reduce(([minX, minY, maxX, maxY], [x, y]) =>
    [Math.min(minX, x), Math.min(minY, y), Math.max(maxX, x), Math.max(maxY, y)],
    [Infinity, Infinity, -Infinity, -Infinity])
  const [west, south, east, north] = bounds
  const width = 960
  const height = 430
  const ratio = Math.max(.2, Math.cos((north + south) * Math.PI / 360))
  const scale = Math.min((width - 70) / Math.max(.012, (east - west) * ratio), (height - 70) / Math.max(.012, north - south))
  const project = ([x, y]) => [width / 2 + (x - (east + west) / 2) * ratio * scale, height / 2 - (y - (north + south) / 2) * scale]
  const color = value => /^#[0-9a-f]{6}$/i.test(value || '') ? value : '#0aa977'
  const viewport = [(width - width / zoom) / 2, (height - height / zoom) / 2, width / zoom, height / zoom].join(' ')
  return <>
    <div className="map-controls"><Button icon={Minus} aria-label="Zoom out" disabled={zoom === 1} onClick={() => setZoom(value => Math.max(1, value / 1.4))} /><Button icon={Plus} aria-label="Zoom in" disabled={zoom >= 3.8} onClick={() => setZoom(value => value * 1.4)} /><Button onClick={() => setZoom(1)}>Fit map</Button></div>
    <svg viewBox={viewport} className="workspace-map" role="group" aria-label={title}>
      {shapes.flatMap(area => area.polygons.map((polygon, index) => <path key={area.id + '-' + index}
        d={polygon.filter(Array.isArray).map(ring => ring.filter(validPoint)).filter(ring => ring.length >= 3).map(ring => ring.map((point, i) => (i ? 'L' : 'M') + project(point).join(',')).join(' ') + ' Z').join(' ')}
        style={{ fill: color(area.color), stroke: color(area.color) }} fillRule="evenodd" fillOpacity=".16" strokeWidth="2" vectorEffect="non-scaling-stroke"><title>{area.area_name}</title></path>))}
      {routes.map((route, index) => <polyline key={index} points={route.map(project).map(point => point.join(',')).join(' ')} fill="none" stroke={['#058260','#2563eb','#b54d14','#8b5cf6'][index % 4]} strokeWidth="2.4" vectorEffect="non-scaling-stroke" />)}
      {points.map(row => {
        const [x, y] = project([row.longitude, row.latitude])
        const key = row.schedule_item_id ?? row.id
        return <circle key={key} role="button" tabIndex="0" aria-label={'Store ' + row.store_number} cx={x} cy={y}
          r={(active === key ? 7 : 4.5) / zoom} fill={active === key ? '#ff7a00' : '#2563eb'} stroke="white" strokeWidth={1.2 / zoom}
          onClick={() => setActive(key)} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setActive(key) } }}>
          <title>{'Store ' + row.store_number}</title>
        </circle>
      })}
    </svg>
    {active !== null && (() => {
      const store = points.find(row => (row.schedule_item_id ?? row.id) === active)
      return store && <p className="map-store"><MapPin size={17} /> {describe(store)}</p>
    })()}
  </>
}

export function WorkspaceMap({ workspace, onExpired }) {
  const { data, error } = useResource('workspaces/' + workspace + '/map', onExpired)
  const [layer, setLayer] = useState('All areas')
  const [query, setQuery] = useState('')
  return <><h1>Areas & Maps</h1><Panel title="Workspace territory map" subtitle="Saved boundaries and store coordinates" action={<SearchBox value={query} onChange={setQuery} placeholder="Search store, name, or city…" />}>
    {data ? <>
      <div className="filterbar"><Select label="Territory type" value={layer} onChange={setLayer} options={['All areas', ...new Set(data.areas.map(area => area.area_type))]} /></div>
      <RegionMap title="Workspace store and territory map" areas={data.areas.filter(area => layer === 'All areas' || area.area_type === layer)}
        stores={data.stores.filter(row => [row.store_number, row.store_name, row.city].some(value => value?.toLowerCase().includes(query.toLowerCase())))}
        describe={row => ['Store ' + row.store_number, row.store_name, row.pmt && 'PMT: ' + row.pmt, row.bet && 'BET: ' + row.bet, row.calibration && 'Calibration: ' + row.calibration].filter(Boolean).join(' · ')} />
    </> : <Pending error={error} />}
  </Panel></>
}

export function PublishedSchedules({ workspace, onExpired }) {
  const base = 'workspaces/' + workspace + '/published-schedules'
  const { data, error } = useResource(base, onExpired)
  const [selected, setSelected] = useState('')
  const run = data?.find(row => String(row.id) === selected) ?? data?.[0]
  return <><h1>Published schedules</h1>
    {!data ? <Pending error={error} /> : run ? <>
      <Panel title="PMT schedule runs"><Select label="Schedule run" value={String(run.id)} options={data.map(row => ({ value: String(row.id), label: row.run_name + ' · ' + row.status }))}
        onChange={setSelected} /></Panel><ScheduleRun key={run.id} run={run} base={base} onExpired={onExpired} />
    </> : <Panel title="PMT schedule runs"><p className="empty">No published or historical PMT schedules are available.</p></Panel>}
  </>
}

function ScheduleRun({ run, base, onExpired }) {
  const [range, setRange] = useState({ start: run.cycle_start, end: run.cycle_end })
  const [technician, setTechnician] = useState('')
  const [showMap, setShowMap] = useState(false)
  const valid = !range.start || !range.end || range.start <= range.end
  const params = new URLSearchParams(valid ? range : {})
  const path = base + '/' + run.id
  const { data, error } = useResource(path + '?' + params, onExpired)
  const visible = valid && data ? data.filter(row => !technician || row.technician === technician) : []
  const routes = useMemo(() => {
    const groups = new Map()
    for (const row of visible) {
      if (!Number.isFinite(row.latitude) || !Number.isFinite(row.longitude)) continue
      const key = row.employee_id + ':' + row.schedule_date.slice(0, 7)
      if (!groups.has(key)) groups.set(key, [])
      groups.get(key).push(row)
    }
    return [...groups.values()].map(rows => rows.sort((a,b) => a.sequence_number - b.sequence_number)
      .map(row => [row.longitude, row.latitude]))
  }, [visible])
  return <Panel title={run.run_name} subtitle={run.status + ' · ' + run.cycle_start + ' to ' + run.cycle_end}>
    <div className="filterbar"><label className="select-control">Start date <input type="date" value={range.start} onChange={event => setRange({ ...range, start: event.target.value })} /></label>
      <label className="select-control">End date <input type="date" value={range.end} onChange={event => setRange({ ...range, end: event.target.value })} /></label>
      <Select label="Technician" value={technician} onChange={setTechnician} options={[{ value: '', label: 'All' }, ...new Set((data ?? []).map(row => row.technician).filter(Boolean))]} />
      <Button onClick={() => setShowMap(!showMap)}>{showMap ? 'Hide route map' : 'Show route map'}</Button>
    </div>
    {!valid ? <p role="alert">Choose an end date on or after the start date.</p> : !data ? <Pending error={error} /> : <>
      <div className="download-row">{['xlsx', 'pdf'].map(format => <a className="button" key={format} href={'/api/' + path + '?' + new URLSearchParams({ ...range, format })}><Download size={16} />{format === 'xlsx' ? 'Team table Excel' : 'Team table PDF'}</a>)}</div>
      {showMap && <RegionMap title="PMT schedule route map" stores={visible} routes={routes} describe={row => `Stop ${row.sequence_number} · Store ${row.store_number} · ${row.technician}`} />}
      <Grid rows={visible} id="schedule_item_id" columns={{ schedule_date: 'Date', sequence_number: 'Stop', technician: 'Technician', store_number: 'Store', city: 'City', status: 'Status' }} />
    </>}
  </Panel>
}

export function WorkOrderRegister({ workspace, onExpired }) {
  const [text, setText, query] = useSearch()
  const [page, setPage] = useState(1)
  const { data, error } = useResource('workspaces/' + workspace + '/work-orders?' + new URLSearchParams({ q: query, page }), onExpired, true)
  return <><h1>Work Order Analytics</h1>
    {data ? <><div className="stats">{data.statuses.map(row => <Stat key={row.status} icon={ClipboardList} tone="blue" label={row.status} value={row.total} />)}</div>
      <Panel title="Current work order snapshot" action={<SearchBox value={text} onChange={value => { setText(value); setPage(1) }} placeholder="Find work orders…" />}>
        <Grid rows={data.rows} id="work_order_id" columns={{ work_order_id: 'Work order', store_number: 'Store', work_type: 'Work type', normalized_status: 'Status', assigned_to: 'Assigned to', category: 'Category' }} />
        <Pager page={page} total={data.total} setPage={setPage} />
      </Panel></> : <Pending error={error} />}
  </>
}

export function EquipmentReporting({ workspace, onExpired }) {
  const base = 'workspaces/' + workspace + '/equipment'
  const { data, error } = useResource(base, onExpired)
  const [selected, setSelected] = useState('')
  const snapshot = data?.find(row => String(row.id) === selected) ?? data?.[0]
  return <><div className="page-title"><div><p className="eyebrow">REPORTING & ANALYTICS</p><h1>Equipment Reporting</h1></div></div>
    {!data ? <Pending error={error} /> : snapshot ? <>
      <Panel title="Reporting snapshot"><Select label="Snapshot" value={String(snapshot.id)} onChange={setSelected} options={data.map(row => ({ value: String(row.id), label: `${row.cycle} · ${row.date} · ${row.label}` }))} /></Panel>
      <EquipmentSnapshot key={snapshot.id} base={base} snapshot={snapshot} onExpired={onExpired} />
    </> : <Panel title="Reporting snapshots"><p className="empty">No equipment reporting snapshots are available in this workspace.</p></Panel>}
  </>
}

function completionTone(value, [green, yellow, orange]) {
  if (value == null) return 'gray'
  if (value >= green) return 'mint'
  if (value >= yellow) return 'yellow'
  return value >= orange ? 'orange' : 'red'
}
const ranks = { 'Highest completion': 'completion', 'Largest workload': 'eligible', 'Most outstanding': 'open' }
function EquipmentSnapshot({ base, snapshot, onExpired }) {
  const [filters, setFilters] = useState({})
  const [text, setText, query] = useSearch()
  const [page, setPage] = useState(1)
  const [rank, setRank] = useState('Highest completion')
  const { data, error } = useResource(base + '/' + snapshot.id + '?' + new URLSearchParams({ ...filters, q: query, page }), onExpired, true)
  const fields = { director: 'Director', rsm: 'RSM', asm: 'ASM', equipment: 'Equipment' }
  return <><Panel title="Reporting scope">{data ? <div className="filterbar">
    {Object.entries(fields).map(([key, label], index) => <Select key={key} label={label} value={filters[key] ?? ''} options={[{ value: '', label: 'All' }, ...data.filters[key].filter(Boolean)]} onChange={value => {
      setPage(1)
      setFilters(Object.fromEntries([...Object.entries(filters).filter(([name]) => Object.keys(fields).indexOf(name) < index), ...(value ? [[key, value]] : [])]))
    }} />)}
    <Button onClick={() => { setFilters({}); setPage(1); setText('') }}>Clear filters</Button>
  </div> : <Pending error={error} />}</Panel>
    {data && <><div className="stats">
      <Stat icon={ClipboardList} tone="mint" label="Completion" value={data.totals.completion == null ? '—' : Math.round(data.totals.completion * 100) + '%'} />
      <Stat icon={ClipboardList} tone="blue" label="Closed complete" value={data.totals.closed} />
      <Stat icon={ClipboardList} tone="orange" label="Outstanding" value={data.totals.open} detail="Accepted and work in progress" />
    </div>
    <p className="thresholds">Configured completion bands · Green ≥ {Math.round(data.thresholds[0] * 100)}% · Yellow ≥ {Math.round(data.thresholds[1] * 100)}% · Orange ≥ {Math.round(data.thresholds[2] * 100)}%</p>
    <div className="dashboard-grid">{Object.entries({ ...fields, technician: 'Technician' }).map(([key, label]) => <Panel key={key} title={label + ' performance'}
      action={key === 'technician' && <Select label="Rank by" value={rank} options={Object.keys(ranks)} onChange={setRank} />}>
      <div className="rankings">{[...data.summary[key]].sort((a,b) => (b[ranks[rank]] ?? -1) - (a[ranks[rank]] ?? -1)).map(row => <div key={row[key]} className="rank-row">
        <b>{row[key] || 'Unspecified'}</b><Progress value={row.completion == null ? null : Math.round(row.completion * 100)} tone={completionTone(row.completion, data.thresholds)} /><span>{row.completion == null ? '—' : Math.round(row.completion * 100) + '%'}</span><small>{row.open} open</small>
      </div>)}</div>
    </Panel>)}</div>
    <Panel title="Equipment work orders" action={<SearchBox value={text} onChange={value => { setText(value); setPage(1) }} placeholder="Find work orders or stores…" />}>
      <Grid rows={data.orders} id="wo" columns={{ wo: 'Work order', store: 'Store', technician: 'Technician', asm: 'ASM', equipment: 'Equipment', status: 'Status' }} /><Pager page={page} total={data.orders_total} setPage={setPage} />
    </Panel></>}
  </>
}
