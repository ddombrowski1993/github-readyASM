import React, { useState } from 'react'
import { CalendarDays, ClipboardList, Shield } from 'lucide-react'
import { Panel, Select, Stat } from './ui'
import { Pending, useResource } from './live'
import { Grid } from './workflows'

const conflictColumns = {
  store_number: 'Store', schedule_date: 'Scheduled date', schedule_name: 'Run',
  scheduled_technician: 'Scheduled technician', assigned_technician: 'Assigned technician',
  conflict_type: 'Conflict', recommended_action: 'Recommended action',
}

export default function PmtReconciliation({ workspace, onExpired }) {
  const local = new Date()
  const today = new Date(local.getTime() - local.getTimezoneOffset() * 60_000).toISOString().slice(0, 10)
  const [date, setDate] = useState(today)
  const [run, setRun] = useState('')
  const [allDates, setAllDates] = useState(false)
  const params = new URLSearchParams({ date, run, 'all-dates': allDates })
  const { data, error } = useResource('workspaces/' + workspace + '/pmt-reconciliation?' + params, onExpired, true)
  return <>
    <Panel title="Review schedule discrepancies" subtitle="Compare saved PMT stops with current store assignments and identify work that needs attention.">
      <div className="filterbar">
        <label className="select-control">Effective date <input type="date" value={date}
          onChange={event => event.target.value && setDate(event.target.value)} /></label>
        <Select label="Published schedule" value={run} onChange={setRun}
          options={[{ value: '', label: 'All saved schedules' }, ...(data?.runs ?? []).map(row => ({
            value: String(row.id), label: '#' + row.id + ' · ' + row.run_name,
          }))]} />
        <label className="checkbox-row"><input type="checkbox" checked={allDates}
          onChange={event => setAllDates(event.target.checked)} /> Scan all dates</label>
      </div>
    </Panel>
    {error || !data ? <Pending error={error} /> : <>
      <div className="stats-grid">
        <Stat label="Schedule conflicts" value={data.conflicts.length} icon={ClipboardList} tone="orange" />
        <Stat label="Assigned stores missing a schedule" value={data.assigned_not_scheduled.length} icon={CalendarDays} tone="blue" />
        <Stat label="Protected technicians" value={data.protected.length} icon={Shield} tone="green" />
      </div>
      <Panel title="Schedule conflicts">
        <Grid rows={data.conflicts.map(row => ({ ...row, schedule_date: row.schedule_date?.slice(0, 10) }))}
          id="schedule_item_id" columns={conflictColumns} />
      </Panel>
      <Panel title="Assigned stores missing a schedule">
        <Grid rows={data.assigned_not_scheduled} id="store_id"
          columns={{ store_number: 'Store', assigned_technician: 'Assigned technician', conflict_type: 'Schedule gap', recommended_action: 'Recommended action' }} />
      </Panel>
      <Panel title="Protected technicians">
        <Grid rows={data.protected} id="employee_id" columns={{ technician: 'Technician', assigned_stores: 'Assigned stores',
          future_schedule_items: 'Upcoming stops', reconciliation_status: 'Status' }} />
      </Panel>
    </>}
  </>
}
