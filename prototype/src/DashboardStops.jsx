import {ToolAction} from './ToolExports'
import React, { useEffect, useState } from 'react'
import { Button, SearchBox } from './ui'
import { Grid, Pager } from './RecordTable'
import { Pending, useResource } from './live'

export default function DashboardStops({ workspace, month, scope, employee, people, stops, onExpired, close, navigate }) {
  const [page, setPage] = useState(1)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('')
  useEffect(() => {
    const timer = setTimeout(() => { setPage(1); setFilter(query.trim()) }, 250)
    return () => clearTimeout(timer)
  }, [query])
  const params = new URLSearchParams({ month, scope, employee, stops, q: filter, page })
  const { data, error } = useResource('workspaces/' + workspace + '/dashboard/pmt?' + params, onExpired)
  return <section aria-label="PMT stop detail">
    <div className="filterbar">
      <SearchBox value={query} onChange={setQuery} placeholder="Search PMT stops…" />
      <ToolAction name="stop_detail" params={{month,scope,employee,stops,q:filter}} disabled={query.trim()!==filter}/>
      <Button onClick={close}>Close stop detail</Button>
    </div>
    {!data ? <Pending error={error} /> : <>
      <h3>{month} · {data.total} stops · {data.stores} distinct linked stores</h3>
      <p className="thresholds">Month-only visits become past due after the month ends. Run default is the plan target before overrides. Published target includes the technician’s override when recorded.</p>
      <Grid id="id" rows={data.rows.map(row => ({
        ...row, technician: people.get(String(row.employee_id)) ?? row.technician,
      }))} columns={{
        schedule_date: 'Date or month', sequence_number: 'Order', technician: 'Technician', store_number: 'Store',
        store_name: 'Location', city: 'City', state: 'State', status: 'Stop status', completion_notes: 'Notes',
        run_name: 'Plan', run_status: 'Plan status', default_monthly_target: 'Run default',
        published_target: 'Published target',
      }} action={row => row.run_status?.trim().toLowerCase() === 'published' &&
        <Button destination="PMT Monthly Scheduler" onClick={() => navigate('PMT Monthly Scheduler', row.run_id)}>Manage plan</Button>} />
      {data.total > 25 && <Pager page={page} total={data.total} setPage={setPage} allowJump />}
    </>}
  </section>
}
