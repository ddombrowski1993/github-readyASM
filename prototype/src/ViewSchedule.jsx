import React, { lazy, Suspense, useState } from 'react'
import { Activity, CalendarDays, Download } from 'lucide-react'
import { Button, Panel, Select, Stat } from './ui'
import { Pending, useResource } from './live'
import { Grid } from './workflows'

const GeographicMap = lazy(() => import('./GeographicMap'))
const groups = { all: 'All-in-One', pmt: 'PMT', bet: 'Brand Enhancement', calibration: 'Calibration' }
const agendaColumns = { schedule_date: 'Date', day_of_week: 'Day', sequence_number: 'Stop', store_number: 'Store',
  technician: 'Technician', team_name: 'Team', city: 'City', status: 'Status', problem: 'Issue', completion_notes: 'Notes' }
const combinedColumns = { 'Store Number': 'Store', City: 'City', 'PMT Service Month': 'PMT month', 'PMT Service Date': 'PMT date',
  'PMT Technician': 'PMT technician', 'Brand Enhancement Date': 'BET date', 'Brand Enhancement Team': 'BET team',
  'Calibration Date': 'Calibration date', 'Calibration Technician': 'Calibration technician', 'Same-Day Overlap': 'Same-day overlap' }

function dateText(date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 10)
}

export default function ViewSchedule({ workspace, onExpired }) {
  const today = new Date()
  const monday = new Date(today)
  monday.setDate(today.getDate() - (today.getDay() + 6) % 7)
  const sunday = new Date(monday)
  sunday.setDate(monday.getDate() + 6)
  const weeks = { start: dateText(monday), end: dateText(sunday) }
  const year = { start: today.getFullYear() + '-01-01', end: today.getFullYear() + '-12-31' }
  const [group, setGroup] = useState('all')
  const [range, setRange] = useState(year)
  const [filters, setFilters] = useState({ status: '', employee: '', team: '', problems: false, active: false })
  const [map, setMap] = useState(false)
  const [page, setPage] = useState(1)
  const groupIsAll = group === 'all'
  const base = 'workspaces/' + workspace + '/schedule-view'
  const query = { group, ...range, ...filters }
  const { data, error } = useResource(base + '?' + new URLSearchParams(query), onExpired)
  const rows = (data?.rows ?? []).map((row, index) => groupIsAll ? {
    ...row, id: index + 1, store_number: row['Store Number'], latitude: row.Latitude, longitude: row.Longitude,
  } : { ...row, schedule_date: row.schedule_date?.slice(0, 10) })
  const setFilter = (key, value) => { setFilters(previous => ({ ...previous, [key]: value })); setPage(1) }
  const setDate = (key, value) => {
    if (value) { setRange(previous => ({ ...previous, [key]: value })); setPage(1) }
  }
  const mapStores = rows.filter(row => Number.isFinite(row.latitude) && Number.isFinite(row.longitude))
  return <>
    <Panel title="Schedule view" subtitle="Review store visits by service or compare all three services side by side.">
      <div className="filterbar">
        <Select label="Schedule group" value={group} options={Object.entries(groups).map(([value, label]) => ({ value, label }))}
          onChange={value => {
            setGroup(value); setRange(value === 'all' ? year : weeks); setPage(1)
            setFilters({ status: '', employee: '', team: '', problems: false, active: false })
          }} />
        <label className="select-control">Start date <input type="date" value={range.start} onChange={e => setDate('start', e.target.value)} /></label>
        <label className="select-control">End date <input type="date" value={range.end} onChange={e => setDate('end', e.target.value)} /></label>
        {groupIsAll ? <label className="checkbox-row"><input type="checkbox" checked={filters.active} onChange={e => setFilter('active', e.target.checked)} />
          Include all active stores</label> : <>
          <Select label="Status" value={filters.status} options={[{ value: '', label: 'All statuses' }, ...(data?.filters.status ?? [])]}
            onChange={value => setFilter('status', value)} />
          <Select label="Technician" value={filters.employee} options={[{ value: '', label: 'All technicians' }, ...(data?.filters.employee ?? [])]}
            onChange={value => setFilter('employee', value)} />
          <Select label="Team" value={filters.team} options={[{ value: '', label: 'All teams' }, ...(data?.filters.team ?? [])]}
            onChange={value => setFilter('team', value)} />
          <label className="checkbox-row"><input type="checkbox" checked={filters.problems}
            onChange={e => setFilter('problems', e.target.checked)} /> Schedule problems only</label>
        </>}
        <Button onClick={() => setMap(!map)}>{map ? 'Hide schedule map' : 'Show schedule map'}</Button>
      </div>
    </Panel>
    {!data ? <Pending error={error} /> : <>
      <div className="stats-grid">
        <Stat label={groupIsAll ? 'Stores in view' : 'Stops in view'} value={rows.length} icon={CalendarDays} tone="green" />
        {(groupIsAll ? [['PMT stores', 'pmt'], ['BET stores', 'bet'], ['Calibration stores', 'calibration']] :
          [['Completed stops', 'completed'], ['Schedule issues', 'problems']]).map(([label, key], index) =>
          <Stat key={key} label={label} value={data.totals[key]} icon={Activity} tone={['blue', 'orange', 'teal'][index]} />)}
      </div>
      {map && <Panel title="Store locations"><Suspense fallback={<Pending />}>
        <GeographicMap title="Schedule store locations" stores={mapStores}
          fitKey={group + ':' + range.start + ':' + range.end}
          describe={row => [row.city || row.City, row.schedule_date || row['PMT Service Month'], row.status || row['Same-Day Overlap']].filter(Boolean)} />
      </Suspense></Panel>}
      <Panel title={groups[group] + ' schedule'}>
        <div className="download-row">{(groupIsAll ? ['csv', 'xlsx'] : ['csv', 'xlsx', 'pdf']).map(format =>
          <a key={format} className="button" href={'/api/' + base + '?' + new URLSearchParams({ ...query, format })}>
            <Download size={16} /> {({ csv: 'CSV', xlsx: 'Excel', pdf: 'PDF' })[format]}
          </a>)}</div>
        <Grid columns={groupIsAll ? combinedColumns : agendaColumns} id="id" rows={rows.slice((page - 1) * 25, page * 25)} />
        <div className="pagination"><span>Page {page}</span><div>
          <Button disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
          <Button disabled={page * 25 >= rows.length} onClick={() => setPage(page + 1)}>Next</Button>
        </div></div>
      </Panel>
    </>}
  </>
}
