import React, { lazy, Suspense, useState } from 'react'
import { Button, Panel, SearchBox, Select } from './ui'
import { Grid, Pager } from './workflows'
import { Pending, useResource } from './live'

const GeographicMap = lazy(() => import('./GeographicMap'))
const runColumns = {
  id: 'Run', run_name: 'Schedule', 'Schedule Type': 'Type', status: 'Status', cycle_start: 'Start', cycle_end: 'End',
  months: 'Months', technician_count: 'Technicians', store_count: 'Stores', unscheduled_count: 'Unscheduled',
  created_by: 'Created by', created_at: 'Created',
}
const date = value => value?.slice(0, 10)
const format = row => '#' + row.id + ' · ' + row.run_name + ' · ' + date(row.cycle_start) + ' to ' + date(row.cycle_end) + ' · ' + row.status
const routeColumns = { technician: 'Technician', month: 'Month', schedule_date: 'Date', stop_number: 'Stop',
  store_number: 'Store', address: 'Address', city: 'City', state: 'State', status: 'Status' }

function SavedRoute({ path, onExpired }) {
  const [employee, setEmployee] = useState('')
  const [month, setMonth] = useState('')
  const [map, setMap] = useState(false)
  const [page, setPage] = useState(1)
  const { data, error } = useResource(path, onExpired)
  if (!data) return <Pending error={error} />
  if (!data.rows.length) return <p>This run has no saved stops.</p>
  const rows = data.rows.filter(row => !employee || String(row.employee_id) === employee)
  const months = [...new Set(rows.map(row => row.month))]
  const selected = month || months[0]
  const mapped = rows.filter(row => row.month === selected && Number.isFinite(row.latitude) && Number.isFinite(row.longitude))
  return <>
    <div className="filterbar">
      <Select label="History technician" value={employee} onChange={value => {
        setEmployee(value); setPage(1); setMonth(''); setMap(false)
      }} options={[{value: '', label: 'All technicians'}, ...data.technicians.map(person => ({
        value: String(person.employee_id), label: person.technician + ' · #' + person.employee_id,
      }))]} />
      <a className="button secondary" href={'/api/' + path + '?' + new URLSearchParams({employee, format: 'xlsx'})}>Saved route Excel</a>
      {employee && <>
        <Select label="Saved route month" options={months} value={selected} onChange={setMonth} />
        <Button aria-pressed={map} onClick={() => setMap(!map)}>{map ? 'Hide saved route map' : 'Show saved route map'}</Button>
      </>}
    </div>
    {map && employee && <Suspense fallback={<Pending />}>
      <p>Map for {selected} · {mapped.length} of {rows.filter(row => row.month === selected).length} stops located. Dashed lines show saved sequence only. The list and workbook cover all months for this technician.</p>
      {!!mapped.length && <GeographicMap title="Saved PMT route" stores={mapped.map(row => ({ ...row, id: row.schedule_item_id }))}
        numberFor={row => row.stop_number} fitKey={employee + ':' + selected}
        describe={row => [row.technician, row.status, date(row.schedule_date), row.address, row.city]}
        routes={[mapped.map(row => [row.longitude, row.latitude])]} />}
    </Suspense>}
    <Grid columns={routeColumns} id="schedule_item_id" rows={rows.slice((page - 1) * 25, page * 25)
      .map(row => ({ ...row, schedule_date: date(row.schedule_date) }))} />
    <Pager page={page} setPage={setPage} total={rows.length} allowJump />
  </>
}

export default function PmtHistory({ workspace, initialRun, onExpired }) {
  const [query, setQuery] = useState('')
  const [type, setType] = useState('')
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState(String(initialRun || ''))
  const path = 'workspaces/' + workspace + '/pmt-history'
  const { data, error } = useResource(path, onExpired)
  if (!data) return <Pending error={error} />
  const matches = data.filter(row => (!type || type === row['Schedule Type']) &&
    Object.values(row).join(' ').toLowerCase().includes(query.trim().toLowerCase()))
  const run = matches.find(row => String(row.id) === selected) || matches[0]
  return <>
    <Panel title="Schedule history and revisions" subtitle="Read-only records include drafts, snapshots and inactive stops. These counts reflect the saved run.">
      <div className="filterbar">
        <SearchBox placeholder="Search PMT history…" value={query} onChange={value => { setQuery(value); setPage(1) }} />
        <Select label="Schedule type" options={[{value:'', label:'All schedule types'}, ...new Set(data.map(row => row['Schedule Type']))]}
          value={type} onChange={value => { setType(value); setPage(1) }} />
      </div>
      <Grid columns={runColumns} id="id" rows={matches.slice((page - 1) * 25, page * 25).map(row => ({ ...row,
        cycle_start: date(row.cycle_start), cycle_end: date(row.cycle_end), created_at: row.created_at?.replace('T',' ').slice(0,19),
      }))} action={row => <Button aria-pressed={row.id === run?.id} onClick={() => setSelected(String(row.id))}>View #{row.id}</Button>} />
      <Pager page={page} setPage={setPage} total={matches.length} allowJump />
    </Panel>
    {run && <Panel title="Saved route" subtitle={format(run)}>
      <Select label="Saved schedule" options={matches.map(row => ({value: String(row.id), label: format(row)}))}
        value={String(run.id)} onChange={setSelected} />
      <SavedRoute key={run.id} path={path + '/' + run.id} onExpired={onExpired} />
    </Panel>}
  </>
}
