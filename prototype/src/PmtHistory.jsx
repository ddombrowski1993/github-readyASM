import { scheduleReports } from './ScheduleExports'
import React, { lazy, Suspense, useState } from 'react'
import { Button, Panel, SearchBox, Select } from './ui'
import { Grid, Pager } from './workflows'
import { Pending, useResource } from './live'

const PmtSavedMap = lazy(() => import('./PmtSavedMap'))
const runColumns = {
  id: 'Run', run_name: 'Schedule', 'Schedule Type': 'Type', status: 'Status', cycle_start: 'Start', cycle_end: 'End',
  months: 'Months', technician_count: 'Technicians', store_count: 'Stores', unscheduled_count: 'Unscheduled',
  created_by: 'Created by', created_at: 'Created',
}
const date = value => value?.slice(0, 10)
const format = row => '#' + row.id + ' · ' + row.run_name + ' · ' + date(row.cycle_start) + ' to ' + date(row.cycle_end) + ' · ' + row.status
const routeColumns = { technician: 'Technician', month: 'Month', schedule_date: 'Date', stop_number: 'Stop',
  store_number: 'Store', address: 'Address', city: 'City', state: 'State', status: 'Status' }

function SavedRoute({ path, onExpired, route, change, openExports }) {
  const employee = route?.employee || ''
  const [map, setMap] = useState(false)
  const [page, setPage] = useState(1)
  const { data, error } = useResource(path, onExpired)
  if (!data) return <Pending error={error} />
  if (!data.rows.length) return <p>This run has no saved stops.</p>
  const rows = data.rows.filter(row => !employee || String(row.employee_id) === employee)
  const months = new Map(rows.map(row => [date(row.schedule_date).slice(0,7), row.month]).sort())
  const selected = months.get(route?.month) || 'All months'
  const month = months.has(route?.month) ? route.month : ''
  const range = month ? { start: month + '-01',
    end: new Date(Date.UTC(Number(month.slice(0, 4)), Number(month.slice(5)), 0)).toISOString().slice(0,10) } : {}
  if (employee && !rows.length) return <p role="alert">This technician has no saved stops in this plan.
    <Button onClick={() => change({})}>Show all technicians</Button></p>
  return <>
    <div className="filterbar">
      <Select label="History technician" value={employee} onChange={value => {
        change({employee: value}); setPage(1); setMap(false)
      }} options={[{value: '', label: 'All technicians'}, ...data.technicians.map(person => ({
        value: String(person.employee_id), label: person.technician,
      }))]} />
      {Object.entries({ xlsx: 'Excel', pdf: 'PDF', csv: 'CSV' }).map(([format, label]) =>
        <a key={format} className="button secondary" href={'/api/' + path + '?' + new URLSearchParams({employee, format})}>Saved route {label}</a>)}
      <Select label="Saved route month" options={['All months', ...months.values()]} value={selected}
        onChange={value => change({ employee, month: [...months].find(([,label]) => label === value)?.[0] })} />
      <Button aria-pressed={map} onClick={() => setMap(!map)}>{map ? 'Hide saved route map' : 'Show saved route map'}</Button>
    </div>
    {openExports && <p><Button onClick={() => openExports({ employee, ...range })}>Open run exports</Button>
      {' '}Use the selected technician and {month ? selected : 'full cycle'} in Published routes. Inactive stops may be excluded there.</p>}
    {map && <Suspense fallback={<Pending />}>
      <p>Map · {selected} · The list and downloads cover all months and include inactive stops.</p>
      <PmtSavedMap title="Saved PMT route" scope={data.rows} rows={selected === 'All months' ? rows : rows.filter(row => row.month === selected)} fitKey={employee + ':' + selected} />
    </Suspense>}
    <Grid columns={routeColumns} id="schedule_item_id" rows={rows.slice((page - 1) * 25, page * 25)
      .map(row => ({ ...row, schedule_date: date(row.schedule_date) }))} />
    <Pager page={page} setPage={setPage} total={rows.length} allowJump />
  </>
}

export default function PmtHistory({ workspace, initialRun, onExpired, rememberRun, route, openSavedRun }) {
  const [query, setQuery] = useState('')
  const [type, setType] = useState('')
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState(String(initialRun || ''))
  const path = 'workspaces/' + workspace + '/pmt-history'
  const { data, error } = useResource(path, onExpired)
  const matches = (data || []).filter(row => (!type || type === row['Schedule Type']) &&
    Object.values(row).join(' ').toLowerCase().includes(query.trim().toLowerCase()))
  const run = selected ? matches.find(row => String(row.id) === selected) : matches[0]
  React.useEffect(() => {
    if (run && (String(run.id) !== initialRun || !route)) rememberRun?.(String(run.id), true, {})
  }, [run, initialRun, rememberRun, route])
  if (!data) return <Pending error={error} />
  const reports = scheduleReports(workspace, 'pmthistory', {
    run:run?.id, search:query, type, employee:String(run?.id) === initialRun ? route?.employee : ''
  }, ['runs', run && 'route'])
  return <>
    <Panel title="Schedule history and revisions" action={reports.action('runs')} subtitle="Read-only records include drafts, snapshots and inactive stops. These counts reflect the saved run.">
      <div className="filterbar">
        <SearchBox placeholder="Search PMT history…" value={query} onChange={value => { setQuery(value); setPage(1) }} />
        <Select label="Schedule type" options={[{value:'', label:'All schedule types'}, ...new Set(data.map(row => row['Schedule Type']))]}
          value={type} onChange={value => { setType(value); setPage(1) }} />
      </div>
      <Grid columns={runColumns} id="id" rows={matches.slice((page - 1) * 25, page * 25).map(row => ({ ...row,
        cycle_start: date(row.cycle_start), cycle_end: date(row.cycle_end), created_at: row.created_at?.replace('T',' ').slice(0,19),
      }))} action={row => <Button aria-pressed={row.id === run?.id} onClick={() => setSelected(String(row.id))}>View #{row.id}</Button>} />
      <Pager page={page} setPage={setPage} total={matches.length} allowJump />
      {selected && !run && <p role="status">{data.some(row => String(row.id) === selected)
        ? 'Filters hide the selected schedule. Clear them or choose a matching run above.'
        : 'This schedule is unavailable in this workspace. Choose a saved run above.'}</p>}
    </Panel>
    {run && <Panel title="Saved route" subtitle={format(run)}>
      <Select label="Saved schedule" options={matches.map(row => ({value: String(row.id), label: format(row)}))}
        value={String(run.id)} onChange={setSelected} />
      <SavedRoute key={run.id} path={path + '/' + run.id} onExpired={onExpired}
        openExports={['published','snapshot','archived','historical'].includes(run.status?.trim().toLowerCase())
          ? selection => openSavedRun(run.id, selection) : null}
        route={String(run.id) === initialRun ? route : null} change={value => rememberRun(String(run.id), true, value)} />
    </Panel>}
    {reports.center}
  </>
}
