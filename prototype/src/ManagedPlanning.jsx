import { scheduleReports } from './ScheduleExports'
import { useEnabled } from './availability'
import React, { useState } from 'react'
import { Activity, CalendarDays } from 'lucide-react'
import { Button, Panel, SearchBox, Select, Stat } from './ui'
import { Pending, useResource } from './live'
import { Grid, Pager } from './RecordTable'
import { ManagedSchedule } from './ViewSchedule'

const progressColumns = {
  'Managed Area': 'Managed area', 'PMT Scheduled This Month': 'Scheduled', 'PMT Completed This Month': 'Completed',
  'PMT Month Progress': 'Month progress', 'PMT Remaining This Month': 'Remaining', 'PMT Carryover Stores': 'Carryover',
  'PMT Stores Not Scheduled': 'Unscheduled', 'PMT Technicians Behind Pace': 'Behind pace',
}
const runColumns = {
  'Managed Area': 'Managed area', run_name: 'Schedule', status: 'Status', cycle_start: 'Start', cycle_end: 'End',
  months: 'Months', technician_count: 'Technicians', store_count: 'Stores', unscheduled_count: 'Unscheduled',
  created_at: 'Created', 'Roll-Up Manager': 'Manager', 'Managed City': 'City', 'Managed State': 'State',
  'Managed Position': 'Position', 'Managed Email': 'Email', 'Managed S Number': 'S number',
}
const percentage = row => row['PMT Scheduled This Month'] ? row['PMT Month Progress'] + '%' : '—'

function MonthlyProgress({ onExpired }) {
  const enabled = useEnabled()
  const columns = { ...progressColumns }
  if (!enabled('Carryover & Backlog')) {
    delete columns['PMT Carryover Stores']
    delete columns['PMT Stores Not Scheduled']
  }
  const { data, error } = useResource('managed-dashboard', onExpired)
  if (!data) return <Pending error={error} />
  const t = data.totals
  const reports = scheduleReports(undefined,'managedpmt',{})
  return <Panel action={reports.action('progress')} title="PMT progress by managed area" subtitle="Current month across authorized areas. Remaining work excludes recorded exceptions.">
    {!!data.unavailable.length && <p role="status">Progress unavailable for {data.unavailable.join(', ')}</p>}
    {!t ? <p>No area totals available.</p> : <>
      <div className="stats-grid">
        <Stat label="Scheduled this month" value={t['PMT Scheduled This Month']} icon={CalendarDays} tone="blue" />
        <Stat label="Completed" value={t['PMT Completed This Month']} icon={Activity} tone="mint" />
        <Stat label="Month progress" value={percentage(t)} icon={Activity} tone="mint" />
        <Stat label="Remaining" value={t['PMT Remaining This Month']} icon={Activity} tone="blue" />
        <Stat label="Technicians behind pace" value={t['PMT Technicians Behind Pace']} icon={Activity} tone="orange" />
      </div>
      <Grid columns={columns} id="id" rows={data.rows.map(row => ({ ...row, 'PMT Month Progress': percentage(row) }))} />
    </>}
  </Panel>
}

function RunHistory({ onExpired }) {
  const [filters, setFilters] = useState({ area: '', status: '', q: '', sort: 'created', page: 1 })
  const [input, setInput] = useState('')
  const change = updates => setFilters(current => ({ ...current, page: 1, ...updates }))
  const params = new URLSearchParams(filters)
  const { data, error, pending } = useResource('managed-pmt-runs?' + params, onExpired, true)
  const reports = scheduleReports(undefined,'managedruns',{...filters,page:undefined},null,!!data && !pending && !error)
  return <Panel action={reports.action('history','pdf')} title="PMT schedule history" subtitle="All saved runs, including drafts and previous cycles. Filters apply to the list and exports.">
    <form className="filterbar" onSubmit={event => { event.preventDefault(); change({ q: input }) }}>
      <SearchBox placeholder="Find a run or area…" value={input} onChange={value => { setInput(value); if (!value) change({q: ''}) }} />
      <Button type="submit">Find schedules</Button>
      <Select label="Managed area" options={[{ value: '', label: 'All managed areas' }, ...(data?.choices.areas || [])]}
        value={filters.area} onChange={area => change({area})} />
      <Select label="Run status" options={[{ value: '', label: 'All run statuses' }, ...(data?.choices.statuses || [])]}
        value={filters.status} onChange={status => change({status})} />
      <Select label="Run order" value={filters.sort} onChange={sort => change({sort})}
        options={[{value: 'created', label: 'Newest first'}, {value: 'cycle', label: 'Latest cycle'},
          {value: 'area', label: 'Area name'}, {value: 'stores', label: 'Most stores'}]} />
    </form>
    {error || pending || !data ? <Pending error={error} /> : <>
      {!!data.totals.unavailable.length && <p role="status">History unavailable for {data.totals.unavailable.join(', ')}</p>}
      <Grid rows={data.rows.map(row => ({ ...row, cycle_start: row.cycle_start?.slice(0, 10),
        cycle_end: row.cycle_end?.slice(0, 10), created_at: row.created_at?.replace('T', ' ').slice(0, 19) }))} columns={runColumns} />
      <Pager page={filters.page} total={data.total} setPage={page => change({page})} allowJump />
      {!!data.total && <div className="download-row">{['xlsx', 'csv'].map(format =>
        <a className="button secondary" key={format} href={'/api/managed-pmt-runs?' + params + '&format=' + format}>
          Run history {format === 'xlsx' ? 'Excel' : 'CSV'}</a>)}</div>}
    </>}
  </Panel>
}

export default function ManagedPlanning({ service, onExpired }) {
  const enabled = useEnabled()
  return service === 'PMT' ? <>
    {enabled('Manager tools') && <MonthlyProgress onExpired={onExpired} />}
    {enabled('Published schedules') && <RunHistory onExpired={onExpired} />}
  </> :
    <ManagedSchedule fixedGroup="Brand Enhancement" onExpired={onExpired} />
}
