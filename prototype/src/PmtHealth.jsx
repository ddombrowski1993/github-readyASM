import { scheduleReports } from './ScheduleExports'
import React, { useState } from 'react'
import { AlertTriangle, ArrowRight, CheckCircle, Wrench } from 'lucide-react'
import { Button, Panel, Select, Stat } from './ui'
import { Pending, useResource } from './live'
import { Grid, Pager } from './workflows'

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

function TraceTable({ rows }) {
  const [page, setPage] = useState(1)
  if (!rows.length) return <p>No rows at this stage.</p>
  const columns = Object.fromEntries(Object.keys(rows[0]).map(key => [key,
    key.replaceAll('_', ' ').replace(/^./, letter => letter.toUpperCase())]))
  return <>
    <Grid columns={columns} rows={rows.slice((page - 1) * 25, page * 25).map(row =>
      Object.fromEntries(Object.entries(row).map(([key, value]) =>
        [key, typeof value === 'boolean' ? value ? 'Yes' : 'No' : value])))} />
    {rows.length > 25 && <Pager page={page} setPage={setPage} total={rows.length} allowJump />}
  </>
}

function ExportTrace({ path, employee, onExpired }) {
  const [revision, setRevision] = useState(0)
  const { data, error, pending } = useResource(revision
    ? path + '?health=1&trace=1&employee=' + employee + '&rev=' + revision : null, onExpired)
  if (!data) return <>
    <p>Compare the full cycle with current assignments, active stops, the map, individual and team exports, and a freshly generated Excel file. No schedule changes are saved.</p>
    {pending ? <Pending /> : <Button onClick={() => setRevision(value => value + 1)}>Trace full cycle through Excel</Button>}
    {error && <p role="alert">{error}</p>}
  </>
  const missing = data.store_trace.filter(row => row['Missing Stage'])
  const mismatch = new Set(data.stages.map(row => row.Stores).filter(Number.isFinite)).size > 1 ||
    data.checks.some(row => row.missing || row.extra)
  const sections = [
    ['Validation self-test', data.validator], ['Store trace', data.store_trace], ['Missing stores', missing],
    ['Assigned stores', data.assigned], ['Saved active rows', data.saved_active], ['Export query rows', data.export_rows],
    ['Generated Excel counts', data.workbook_counts], ['Full team export source', data.full_team_schedule_view],
    ['Individual export source', data.individual_schedule_view],
  ]
  return <Panel title={'Full cycle export trace · ' + data.name}>
    <Button onClick={() => setRevision(value => value + 1)}>Refresh trace</Button>
    {data.validator.some(row => !row.Pass) && <p role="alert">The schedule validator failed its self-test. Review the failures before changing schedules.</p>}
    {mismatch ? <p role="alert">Store counts or identities differ between stages. Check completed stops and ownership changes before making repairs.</p>
      : <p role="status">Numeric stage counts and active store comparisons agree.</p>}
    <TraceTable rows={data.checks} />
    <h3>Unique stores by stage</h3><TraceTable rows={data.stages} />
    <h3>Monthly store counts</h3><TraceTable rows={data.pipeline_counts} />
    {sections.map(([title, rows]) => <details key={title}><summary>{title} · {rows.length}</summary>
      <TraceTable rows={rows} />
    </details>)}
  </Panel>
}


function ExportCheck({ workspace, path, plan, employee, onExpired }) {
  const [month, setMonth] = useState('')
  const { data, error } = useResource(path + '?health=1&employee=' + employee + '&month=' + month, onExpired)
  const reports = scheduleReports(workspace, 'pmtcheck', {run:plan.id, employee, month}, null, !!data)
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
      {reports.action('summary')}
      <Grid id="Metric" rows={data.summary} columns={{ Metric: 'Assignment and export comparison', Count: 'Stores' }} />
      {Object.entries({
        assigned_missing_export: 'Assigned stores absent from export',
        stale_scheduled: 'Active stops with changed ownership',
        export_extra: 'Exported stores outside this assignment',
      }).map(([key, label]) => data[key].length > 0 && <details key={key}>
        <summary>{label} · {data[key].length}</summary>
        {reports.action(key)}
        <Grid rows={data[key]} id="store_number" columns={key === 'assigned_missing_export'
          ? { store_number: 'Store', city: 'City', state: 'State', scheduled_technician: 'Scheduled PMT', scheduled_date: 'Date' }
          : scheduledColumns} />
      </details>)}
    </>}
    {reports.center}
    <ExportTrace path={path} employee={employee} onExpired={onExpired} />
  </>
}

const problems = [
  { value: 'balance', label: 'Too few stops or uneven months' },
  { value: 'territory', label: 'Territories changed' },
  { value: 'duplicate', label: 'Wrong technician or duplicate stop' },
  { value: 'export', label: 'Corrected Excel or PDF' },
]

export default function PmtHealth({ workspace, plan, path, onExpired, navigate, onRebuild, reviewConflicts }) {
  const [problem, setProblem] = useState('')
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
  const diagnosis = problem || (plan.cleanup.conflicts.length ? 'duplicate' : ['territory','balance','export'][rank(current)])
  const conflicts = plan.cleanup.conflicts
  const reports = scheduleReports(workspace, 'pmtplan', {run:plan.id, version:plan.version}, ['health'])
  return <Panel title="PMT schedule health" action={reports.action('health')} subtitle={plan.name + ' · Counts distinct stores in this cycle. Completed assignments count toward coverage.'}>
    <div className="stats-grid">
      <Stat label="Reconcile territory" value={count(0)} icon={AlertTriangle} tone="red" detail="Technicians with ownership changes" />
      <Stat label="Review balance" value={count(1)} icon={Wrench} tone="yellow" detail="Missing stores or months over target" />
      <Stat label="Protected" value={count(2)} icon={CheckCircle} tone="mint" detail="No repair recommended" />
    </div>
    <Grid id="employee_id" rows={team.map(row => ({ ...row,
      published: plan.published_targets?.[row.employee_id] ?? 'Unavailable',
      Technician: <Button onClick={() => select(String(row.employee_id))}>{row.Technician}</Button>,
      status: <span className={'health-status ' + levels[row[action]].color}>{levels[row[action]].label}</span>,
    }))} columns={{ Technician: 'Technician', status: 'Next step', 'Current Assigned Stores': 'Assigned',
      'Future Scheduled Stores': 'Active assigned', Completed: 'Completed', 'Accounted For': 'Accounted for',
      'Missing From Schedule': 'Missing', 'Scheduled Not Assigned': 'Wrong owner', 'Assigned Elsewhere': 'Elsewhere',
      'Monthly Target': 'Health target', published: 'Published target', 'Months Over Target': 'Over health target' }} />
    <div className="filterbar">
      <Select label="Check technician" value={id} onChange={select}
        options={team.map(row => ({ value: String(row.employee_id), label: row.Technician }))} />
      <strong className={'health-status ' + levels[current[action]].color}>{current[action]}</strong>
    </div>
    <p>{current.Technician} · {current['Accounted For']} of {current['Current Assigned Stores']} assignments covered · Health target {current['Monthly Target']} · Published target {plan.published_targets?.[id] ?? 'unavailable'}</p>
    <p className="thresholds">Health checks use the current technician target or the cycle default. The published target shows the monthly goal saved with this route. Older plans may lack this value.</p>
    {months.length ? <div className="filterbar">{months.map(([name, total]) =>
      <span key={name} className={'health-status ' + (total > current['Monthly Target'] ? 'orange' : 'blue')}>{name} · {total}</span>)}</div>
      : <p>No active stops in this cycle.</p>}
    {Object.entries(gapLabels).map(([key, label]) => current.gaps[key].length > 0 &&
      <p key={key}><strong>{label} · </strong>{current.gaps[key].join(', ')}</p>)}
    <div className="filterbar">
      <Select label="What looks wrong?" value={diagnosis} onChange={setProblem} options={problems} />
      <strong className={'health-status ' + levels[team[0][action]].color}>
        {count(0) ? count(0) + ' need territory reconciliation' : count(1) ? count(1) + ' need balance review' : 'All reviewed PMTs protected'}
      </strong>
    </div>
    <div aria-live="polite">
      {diagnosis === 'balance' && <>
        <p>{current['Missing From Schedule']} missing · {current['Scheduled Not Assigned']} scheduled under the wrong owner · {current['Assigned Elsewhere']} assigned here but scheduled elsewhere.</p>
        {rank(current) === 0 ? <p>Review territory changes before rebuilding this route.</p> :
          rank(current) === 2 ? <p>No changes recommended for this technician.</p> :
          <p>Verify assignments in Areas &amp; Maps, then review the start month and monthly target before rebuilding this PMT’s route.</p>}
      </>}
      {diagnosis === 'territory' && <p>Choose the effective date and monthly target in reconciliation. Review the proposed transfers and both routes before applying them. If ownership is already correct, review balance for the affected technician.</p>}
      {diagnosis === 'duplicate' && (conflicts.length ? <>
        <p>{conflicts.length} stores with conflicts in this plan. Review the stop to keep for each store before confirming.</p>
        <Button onClick={reviewConflicts}>Review schedule conflicts</Button>
      </> : <p>No duplicate or wrong-owner active stops found in this cycle.</p>)}
      {diagnosis === 'export' && <p>Compare assigned stores with export counts first. Use Published exports for the full team Excel or PDF for this plan.</p>}
    </div>
    <div className="filterbar">
      <Button variant={rank(current) === 0 ? 'primary' : 'secondary'} destination="Schedule reconciliation" onClick={() => navigate('Schedule reconciliation', plan.id)}>Review territory changes</Button>
      {canRebuild && <Button variant={rank(current) === 1 ? 'primary' : 'secondary'} onClick={() => onRebuild(id)}>Review this PMT for rebuild</Button>}
      <Button onClick={() => setCheck(!check)}>{check ? 'Close export check' : 'Compare export counts'}</Button>
      <Button icon={ArrowRight} destination="Published schedules" onClick={() => navigate('Published schedules', plan.id)}>Published exports</Button>
    </div>
    {check && <ExportCheck workspace={workspace} key={id} path={path} plan={plan} employee={id} onExpired={onExpired} />}
  </Panel>
}
