import React, { useState } from 'react'
import { AlertTriangle, ArrowRight, CheckCircle, Wrench } from 'lucide-react'
import { Button, Panel, Select, Stat } from './ui'
import { Pending, useResource } from './live'
import { Grid } from './workflows'

const action = 'Recommended Action'
const levels = {
  'Territory Reconciliation Required': { label: 'Reconcile territory', color: 'red', rank: 0 },
  'Rebuild / Balance Required': { label: 'Review balance', color: 'yellow', rank: 1 },
  'Protected - No Changes Needed': { label: 'Protected', color: 'mint', rank: 2 },
}
const gapLabels = {
  assigned_not_scheduled: 'Missing from this route',
  scheduled_no_longer_assigned: 'Scheduled here under a different assignment',
  assigned_scheduled_elsewhere: 'Assigned here but scheduled elsewhere',
}
const scheduledColumns = {
  store_number: 'Store', city: 'City', state: 'State', technician: 'Scheduled PMT',
  assigned_technician: 'Current owner', schedule_date: 'Date', sequence_number: 'Stop',
  status: 'Status', schedule_source: 'Source',
}

function ExportCheck({ path, plan, employee, onExpired }) {
  const [month, setMonth] = useState('')
  const { data, error } = useResource(path + '?health=1&employee=' + employee + '&month=' + month, onExpired)
  return <>
    <div className="filterbar">
      <label className="select-control">Export check month
        <input type="month" value={month} min={plan.start.slice(0, 7)} max={plan.end.slice(0, 7)}
          onChange={e => setMonth(e.target.value)} />
      </label>
      <Button disabled={!month} onClick={() => setMonth('')}>All months</Button>
    </div>
    <p>Compares every current assignment with the active route export for {month || 'this cycle'}. Completed work and stores in other months can be absent from this export.</p>
    {!data ? <Pending error={error} /> : <>
      <Grid id="Metric" rows={data.summary} columns={{ Metric: 'Assignment and export comparison', Count: 'Stores' }} />
      {Object.entries({
        assigned_missing_export: 'Assigned stores absent from export',
        stale_scheduled: 'Active stops with changed ownership',
        export_extra: 'Exported stores outside this assignment',
      }).map(([key, label]) => data[key].length > 0 && <details key={key}>
        <summary>{label} · {data[key].length}</summary>
        <Grid rows={data[key]} id="store_number" columns={key === 'assigned_missing_export'
          ? { store_number: 'Store', city: 'City', state: 'State', scheduled_technician: 'Scheduled PMT', scheduled_date: 'Date' }
          : scheduledColumns} />
      </details>)}
    </>}
  </>
}

export default function PmtHealth({ plan, path, onExpired, navigate, onRebuild }) {
  const { data, error } = useResource(path + '?health=1', onExpired)
  const [employee, select] = useState('')
  const [check, setCheck] = useState(false)
  if (!data) return <Pending error={error} />
  if (!data.length) return <p>No active PMTs or scheduled technicians in this cycle.</p>
  const rank = row => levels[row[action]].rank
  const team = [...data].sort((a, b) => rank(a) - rank(b) || b['Missing From Schedule'] - a['Missing From Schedule'])
  const current = team.find(row => String(row.employee_id) === employee) || team[0]
  const id = String(current.employee_id)
  const canRebuild = [...plan.people, ...plan.rows].some(row => String(row.employee_id) === id)
  const count = value => team.filter(row => rank(row) === value).length
  const months = Object.entries(current.months)
  return <Panel title="PMT schedule health" subtitle={plan.name + ' · Counts distinct stores in this cycle. Completed assignments count toward coverage.'}>
    <div className="stats-grid">
      <Stat label="Reconcile territory" value={count(0)} icon={AlertTriangle} tone="red" detail="Technicians with ownership changes" />
      <Stat label="Review balance" value={count(1)} icon={Wrench} tone="yellow" detail="Missing stores or months over target" />
      <Stat label="Protected" value={count(2)} icon={CheckCircle} tone="mint" detail="No repair recommended" />
    </div>
    <Grid id="employee_id" rows={team.map(row => ({ ...row,
      Technician: <Button onClick={() => select(String(row.employee_id))}>{row.Technician}</Button>,
      status: <span className={'health-status ' + levels[row[action]].color}>{levels[row[action]].label}</span>,
    }))} columns={{ Technician: 'Technician', status: 'Next step', 'Current Assigned Stores': 'Assigned',
      'Future Scheduled Stores': 'Active assigned', Completed: 'Completed', 'Accounted For': 'Accounted for',
      'Missing From Schedule': 'Missing', 'Scheduled Not Assigned': 'Wrong owner', 'Assigned Elsewhere': 'Elsewhere',
      'Monthly Target': 'Target', 'Months Over Target': 'Over target' }} />
    <div className="filterbar">
      <Select label="Check technician" value={id} onChange={select}
        options={team.map(row => ({ value: String(row.employee_id), label: row.Technician }))} />
      <strong className={'health-status ' + levels[current[action]].color}>{current[action]}</strong>
    </div>
    <p>{current.Technician} · {current['Accounted For']} of {current['Current Assigned Stores']} assignments covered · Monthly target {current['Monthly Target']}</p>
    {months.length ? <div className="filterbar">{months.map(([name, total]) =>
      <span key={name} className={'health-status ' + (total > current['Monthly Target'] ? 'orange' : 'blue')}>{name} · {total}</span>)}</div>
      : <p>No active stops in this cycle.</p>}
    {Object.entries(gapLabels).map(([key, label]) => current.gaps[key].length > 0 &&
      <p key={key}><strong>{label} · </strong>{current.gaps[key].join(', ')}</p>)}
    {rank(current) === 0 && <p>Reconcile ownership first. For a single duplicate or wrong owner, check schedule conflicts above.</p>}
    {rank(current) === 1 && <p>Check assignments in Areas &amp; Maps before rebuilding the remaining route.</p>}
    <div className="filterbar">
      <Button variant={rank(current) === 0 ? 'primary' : 'secondary'} onClick={() => navigate('Schedule reconciliation', plan.id)}>Review territory changes</Button>
      {canRebuild && <Button variant={rank(current) === 1 ? 'primary' : 'secondary'} onClick={() => onRebuild(id)}>Review this PMT for rebuild</Button>}
      <Button onClick={() => setCheck(!check)}>{check ? 'Close export check' : 'Compare export counts'}</Button>
      <Button icon={ArrowRight} onClick={() => navigate('Published schedules', plan.id)}>Published exports</Button>
    </div>
    {check && <ExportCheck key={id} path={path} plan={plan} employee={id} onExpired={onExpired} />}
  </Panel>
}
