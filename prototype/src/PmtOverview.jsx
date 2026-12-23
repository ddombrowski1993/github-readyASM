import { scheduleReports } from './ScheduleExports'
import React, { lazy, Suspense, useState } from 'react'
import { CalendarDays, CheckCircle, Store, Users } from 'lucide-react'
import { Button, Panel, SearchBox, Select, Stat } from './ui'
import { Pending, useResource } from './live'
import { Grid, Pager } from './RecordTable'

const GeographicMap = lazy(() => import('./GeographicMap'))
const choices = {
  visible: 'Visible schedule rows', assigned_not_scheduled: 'Assigned without a schedule',
  scheduled_no_longer_assigned: 'Scheduled but no longer assigned', assigned_scheduled_elsewhere: 'Assigned here, scheduled under another PMT',
  tech_completed: 'Completed rows', tech_canceled: 'Canceled or skipped rows', assigned_missing_export: 'Assigned stores missing from export',
  stale_scheduled: 'Stale active rows excluded from export', export_extra: 'Export stores outside assignment',
}
const fields = { store_number: 'Store', schedule_date: 'Date', sequence_number: 'Stop', technician: 'Scheduled PMT',
  assigned_technician: 'Current owner', assigned_pmt: 'Assigned PMT', address: 'Address', city: 'City', state: 'State',
  status: 'Status', schedule_source: 'Source', scheduled_technician: 'Scheduled technician', scheduled_date: 'Scheduled date',
  distance_from_home: 'Miles from home', notes: 'Notes' }
const colors = ['#2563eb','#00a86b','#ff7a00','#8b5cf6','#0891b2','#e11d48','#4f46e5','#059669','#d97706','#c026d3','#0369a1','#be123c']

function ScheduleMap({ rows, monthly, future, scope }) {
  const stores = rows.filter(row => Number.isFinite(row.latitude) && Number.isFinite(row.longitude))
    .map(row => ({ ...row, id: row.schedule_item_id }))
  if (!stores.length) return <p>No mapped stops for this selection.</p>
  const label = row => monthly ? row.schedule_date.slice(0, 7) : row.status
  const legend = new Map([...new Set(stores.map(label))].map((key, i) => [key, colors[i % colors.length]]))
  const route = !future && rows.length <= 200 && stores.length === rows.length
  return <Suspense fallback={<Pending />}>
    <div className="map-selection">{Array.from(legend, ([key, color]) => <span key={key}>
      <i style={{ display: "inline-block", width: 10, height: 10, borderRadius: "50%", background: color }} /> {key}</span>)}</div>
    {stores.length !== rows.length && <p>{rows.length - stores.length} stops have no coordinates.</p>}
    {route && <p>Lines indicate scheduled stop order. They do not show driving directions.</p>}
    <GeographicMap title="Technician schedule overview map" fitKey={scope} stores={stores} colorFor={row => legend.get(label(row))}
      routes={route ? [stores.map(row => [row.longitude, row.latitude])] : []}
      describe={row => [row.technician, row.schedule_date.slice(0, 10), 'Stop ' + row.sequence_number, row.status, row.address]} />
  </Suspense>
}

export default function PmtOverview({ workspace, run, path, initial, initialMonth, onExpired, rebuild }) {
  const [employee, setEmployee] = useState(initial)
  const [month, setMonth] = useState(initialMonth)
  const [status, setStatus] = useState('Active')
  const [future, setFuture] = useState(false)
  const [map, setMap] = useState(true)
  const [detail, setDetail] = useState('visible')
  const [term, setTerm] = useState('')
  const [page, setPage] = useState(1)
  const params = new URLSearchParams({ overview: 1, employee, month, status, future: month && future && map ? 1 : 0 })
  const { data, error } = useResource(path + '?' + params, onExpired)
  if (!data) return <Pending error={error} />
  if (!data.people.length) return <p>No PMT records available for this plan.</p>
  const counts = data.counts
  const completed = data.details.tech_completed
  const sources = new Map()
  completed.forEach(row => sources.set(row.schedule_source || 'Unspecified', (sources.get(row.schedule_source || 'Unspecified') || 0) + 1))
  const dates = completed.map(row => row.schedule_date.slice(0, 10)).sort()
  const sourceSummary = [...sources].sort((a,b) => b[1] - a[1]).slice(0,3).map(([source, n]) => source + ' · ' + n).join(', ')
  const list = data.details[detail]
  const rows = list.filter(row => !term || Object.keys(fields).some(key =>
    String(row[key] ?? '').toLowerCase().includes(term.trim().toLowerCase())))
  const current = Math.min(page, Math.max(1, Math.ceil(rows.length / 25)))
  function change(set, value) { set(value); setPage(1); setTerm('') }
  const reports = scheduleReports(workspace, 'pmtoverview', { run, employee:data.employee, month, status, detail, search:term })
  return <Panel title="Technician schedule overview" action={reports.action('counts')} subtitle="Counts distinct stores in the selected schedule. Current ownership comes from Areas & Maps.">
    <div className="filterbar">
      <Select label="Overview PMT" value={String(data.employee)} onChange={v => change(setEmployee,v)}
        options={data.people.map(row => ({ value: String(row.employee_id), label: row.technician }))} />
      <Select label="Overview month" value={month} options={[{ value: '', label: 'All months' }, ...data.months]} onChange={v => change(setMonth,v)} />
      <Select label="Overview status" value={status} options={['Active','All','Completed','Canceled / Skipped']}
        onChange={v => { change(setStatus,v); setDetail('visible') }} />
      <Button onClick={() => rebuild(String(data.employee))}>Review balance for this technician</Button>
    </div>
    <div className="stats-grid">
      <Stat icon={Users} tone="blue" label="Current assignments" value={counts.assigned_count} />
      <Stat icon={CalendarDays} tone="teal" label="Actively scheduled" value={counts.active_count} onClick={() => { change(setStatus,'Active'); setDetail('visible') }} />
      <Stat icon={CheckCircle} tone="green" label="Completed" value={counts.completed_count} onClick={() => change(setDetail,'tech_completed')} />
      <Stat icon={Store} tone="orange" label="Canceled or skipped" value={counts.canceled_count} onClick={() => change(setDetail,'tech_canceled')} />
      <Stat icon={Store} tone="orange" label="Assigned without a schedule" value={counts.assigned_not_scheduled_count} onClick={() => change(setDetail,'assigned_not_scheduled')} />
      <Stat icon={Store} tone="red" label="No longer assigned" value={counts.scheduled_no_longer_assigned_count} onClick={() => change(setDetail,'scheduled_no_longer_assigned')} />
    </div>
    {!!counts.assigned_scheduled_elsewhere_count && <Button onClick={() => change(setDetail,'assigned_scheduled_elsewhere')}>
      Review {counts.assigned_scheduled_elsewhere_count} stores scheduled under another PMT</Button>}
    {!!dates.length && <p>Completion history · {dates[0]} through {dates.at(-1)} · {sourceSummary}. These rows are excluded from active work.</p>}
    <details><summary>Check export alignment</summary>
      {reports.action('alignment')}
      <Grid rows={data.alignment} columns={{ Metric: 'Scope', Count: 'Stores' }} />
    </details>
    <div className="filterbar">
      <Select label="Overview store details" value={detail} onChange={v => change(setDetail,v)}
        options={Object.entries(choices).map(([value,label]) => ({ value, label: label + ' · ' + data.details[value].length }))} />
      {reports.action(detail)}
      <SearchBox placeholder="Find an overview stop…" value={term} onChange={v => { setTerm(v); setPage(1) }} />
    </div>
    {rows.length ? <Grid columns={Object.fromEntries(Object.entries(fields).filter(([key]) => key in rows[0]))}
      rows={rows.slice((current-1)*25,current*25).map(row => ({ ...row, schedule_date: row.schedule_date?.slice(0,10),
        scheduled_date: row.scheduled_date?.slice(0,10) }))} /> : <p>No matching store details.</p>}
    {rows.length > 25 && <Pager page={current} total={rows.length} setPage={setPage} allowJump />}
    <div className="filterbar">
      <label className="checkbox-row"><input type="checkbox" checked={map} onChange={e => setMap(e.target.checked)} />Show schedule map</label>
      {map && month && <label className="checkbox-row"><input type="checkbox" checked={future} onChange={e => setFuture(e.target.checked)} />
        Map active stops from this month forward</label>}
    </div>
    {map && <><p>Map scope · {data.future ? 'Active stops from ' + month + ' onward' : status + ' · ' + (month || 'All months')}</p>
      <ScheduleMap rows={data.future || data.details.visible} future={!!data.future} monthly={!!data.future || !month} scope={String(params)} /></>}
    {reports.center}
  </Panel>
}
