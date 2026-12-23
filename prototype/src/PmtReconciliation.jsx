import {SectionHint} from './ContextHelp'
import {focusSection} from './ScheduleSteps'
import DepartureReview, {DepartureHandoff} from './DepartureReview'
import SectionActions from './SectionActions'
import { scheduleReports } from './ScheduleExports'
import { useEnabled } from './availability'
import React, { useState } from 'react'
import { CalendarDays, ClipboardList, Download, Shield } from 'lucide-react'
import { Button, Panel, SearchBox, Select, Stat } from './ui'
import { Pending, post, useResource } from './live'
import { Grid, Pager } from './RecordTable'

const initialFilters = { technician: '', type: '', month: '', timing: '', transferable: false, search: '' }
const matches = (row, term, fields) => !term || Object.keys(fields).some(key =>
  String(row[key] ?? '').toLowerCase().includes(term))
const gapColumns = { store_number: 'Store', assigned_technician: 'Assigned technician', city: 'City',
  state: 'State', work_timing: 'Timing', conflict_type: 'Schedule gap', recommended_action: 'Recommended action' }

function Gaps({ rows, gaps, change }) {
  const {search, technician} = gaps
  const setSearch = value => change({...gaps,search:value})
  const setTechnician = value => change({...gaps,technician:value})
  const [page, setPage] = useState(1)
  const term = search.trim().toLowerCase()
  const filtered = rows.filter(row => (!technician || technician === row.assigned_technician) && matches(row, term, gapColumns))
  return <>
    <div className="filterbar">
      <SearchBox placeholder="Find a missing store…" value={search} onChange={v => { setPage(1); setSearch(v) }} />
      <Select label="Gap technician" options={choices(rows.map(row => row.assigned_technician))} value={technician}
        onChange={v => { setPage(1); setTechnician(v) }} />
    </div>
    <Grid rows={filtered.slice((page-1)*25,page*25).map(row => ({ ...row, conflict_type: issueLabel(row) }))}
      id="store_id" columns={gapColumns} />
    <Pager page={page} total={filtered.length} setPage={setPage} allowJump />
  </>
}
const choices = values => [{ value: '', label: 'All' }, ...new Set(values.filter(Boolean).sort())]
const techColumns = { technician: 'Technician', assigned_stores: 'Assigned stores',
  future_schedule_items: 'Unfinished stops', reconciliation_status: 'Status' }

function issueLabel({ color, conflict_type }) {
  const tone = color === 'Purple' ? 'violet' : color.toLowerCase() || 'gray'
  return <span className={'health-status ' + tone}>{conflict_type}</span>
}

function ScanSummary({ data }) {
  const info = data.diagnostics
  return <>
    <p>{info.assignments_loaded} {info.assignments_loaded===1?'assignment':'assignments'} · {info.schedule_runs_scanned} {info.schedule_runs_scanned===1?'run':'runs'} · {info.schedule_items_loaded} unfinished {info.schedule_items_loaded===1?'stop':'stops'} · Refreshed {new Date(info.scan_timestamp).toLocaleString()}</p>
    {data.preview_available === false && <p role="alert">Transfers are unavailable because the database account lacks temporary table access. You can still review conflicts and download the scan.</p>}
    {info.assignment_source && <details>
      <summary>Reconciliation scan diagnostics</summary>
      <p>Temporary tables for transfer previews · {data.preview_available ? 'Available' : 'Unavailable'}</p>
      <Grid id="name" columns={{ name: 'Diagnostic', value: 'Scan result' }} rows={Object.entries(info).map(([key, value]) => ({
        name: key.replaceAll('_', ' '), value: Array.isArray(value) ? value.join(', ') : String(value),
      }))} />
    </details>}
  </>
}

const visitDate = (day,monthOnly) => monthOnly ? day.slice(0,7)+' · Month only' : day?.slice(0,10)

function MonthReview({ label, rows, proposed = false }) {
  const groups = new Map()
  for (const row of rows) {
    if (!groups.has(row.month)) groups.set(row.month, [])
    groups.get(row.month).push({ ...row, schedule_date: visitDate(row.schedule_date,row.month_only) })
  }
  return <details>
    <summary>{label} · {rows.length} stops</summary>
    {[...groups].sort((a, b) => a[1][0].schedule_date.localeCompare(b[1][0].schedule_date)).map(([name, stops]) =>
      <details className="help-section" key={name}>
        <summary>{name} · {stops.length} stops</summary>
        <Grid rows={stops} columns={{ schedule_date: 'Date', sequence_number: 'Stop', technician: 'Technician',
          store_number: 'Store', city: 'City', state: 'State', status: 'Status', schedule_name: 'Run',
          ...(proposed ? { proposed_change: 'Proposed change' } : {}) }} />
      </details>)}
  </details>
}

function Conflicts({ data, protectedIds, selection, choose, filters, filter, busy }) {
  const [page, setPage] = useState(1)
  const { conflicts } = data
  const published = new Set(data.runs.map(row => row.id))
  const locked = row => protectedIds.includes(row.scheduled_employee_id) || protectedIds.includes(row.assigned_employee_id)
  const eligible = row => !locked(row) && published.has(row.pmt_schedule_run_id) && row.assigned_employee_id &&
    row.scheduled_employee_id && row.assigned_employee_id !== row.scheduled_employee_id
  const term = filters.search.trim().toLowerCase()
  const matching = conflicts.filter(row =>
    (!filters.technician || [row.assigned_technician, row.scheduled_technician].includes(filters.technician)) &&
    (!filters.type || row.conflict_type === filters.type) &&
    (!filters.month || row.month === filters.month) &&
    matches(row, term, conflictColumns) &&
    (!filters.transferable || eligible(row)))
  const shown = matching.filter(row => !filters.timing || row.work_timing === filters.timing)
  const visible = shown.slice((page-1)*25,page*25)
  const pageIds = visible.filter(eligible).map(row => row.schedule_item_id)
  const ids = shown.filter(eligible).map(row => row.schedule_item_id)
  const selected = new Set(selection)
  const select = (key, value) => { setPage(1); filter({ ...filters, [key]: value }) }
  const earlier = matching.filter(row => row.work_timing === 'Earlier unfinished work').length
  return <>
    <details>
      <summary>Conflict color guide</summary>
      {data.legend.map(row => <p key={row.color}>{issueLabel({ color: row.color, conflict_type: row.color })} {row.meaning}</p>)}
    </details>
    <div className="filterbar">
      <Select label="Technician filter" value={filters.technician} disabled={busy} onChange={value => select('technician', value)}
        options={choices(conflicts.flatMap(row => [row.assigned_technician, row.scheduled_technician]))} />
      <Select label="Conflict type" value={filters.type} disabled={busy} onChange={value => select('type', value)}
        options={choices(conflicts.map(row => row.conflict_type))} />
      <Select label="Conflict month" value={filters.month} disabled={busy} onChange={value => select('month', value)}
        options={choices(conflicts.map(row => row.month))} />
      <Select label="Work timing" value={filters.timing} disabled={busy} onChange={value => select('timing', value)}
        options={[{ value: '', label: 'All' }, 'Earlier unfinished work', 'Effective-date/future work']} />
      <label className="checkbox-row"><input type="checkbox" disabled={busy} checked={filters.transferable}
        onChange={event => select('transferable', event.target.checked)} /> Show transferable only</label>
      <fieldset disabled={busy} style={{ border: 0, margin: 0, padding: 0, minWidth: 0 }}>
        <SearchBox placeholder="Search conflicts…" value={filters.search} onChange={v => select('search', v)} />
      </fieldset>
      <Button disabled={busy} onClick={() => { setPage(1); filter(initialFilters) }}>Reset conflict filters</Button>
    </div>
    <div className="filterbar">
      {[['', 'All conflicts', matching.length], ['Earlier unfinished work', 'Earlier unfinished', earlier],
        ['Effective-date/future work', 'Effective date onward', matching.length - earlier]].map(([value,label,total]) =>
        <Button key={label} disabled={busy} aria-pressed={filters.timing === value}
          variant={filters.timing === value ? 'primary' : 'secondary'}
          onClick={() => { if (filters.timing !== value) select('timing',value) }}>{label} · {total}</Button>)}
    </div>
    <div className="filterbar">
      <label className="checkbox-row"><input type="checkbox" disabled={busy || !pageIds.length ||
        selection.length + pageIds.filter(id => !selected.has(id)).length > 500}
        checked={!!pageIds.length && pageIds.every(id => selected.has(id))}
        onChange={event => choose(event.target.checked ? [...new Set([...selection, ...pageIds])] :
          selection.filter(id => !pageIds.includes(id)))} /> Select all visible transfers</label>
      {shown.length > 25 && <Button disabled={busy || !ids.length || ids.length > 500}
        onClick={() => choose(ids)}>Select all matching transfers · {ids.length}</Button>}
      {!!selection.length && <Button disabled={busy} onClick={() => choose([])}>Clear transfer selection</Button>}
      <strong>{selection.length} selected · {shown.length} conflicts shown</strong>
    </div>
    {ids.length > 500 && <p>Filter to 500 or fewer transfers per review.</p>}
    {!!selection.length && <p>Selections carry across pages. Changing conflict filters clears the transfer review.</p>}
    <Grid id="schedule_item_id" rows={visible.map(row => ({ ...row, schedule_date: row.schedule_date?.slice(0, 10),
      assignment_effective_date: row.assignment_effective_date?.slice(0, 10), conflict_type: issueLabel(row) }))}
      columns={conflictColumns} action={row => eligible(row) ? <input type="checkbox"
        disabled={busy || (!selected.has(row.schedule_item_id) && selection.length >= 500)}
        aria-label={'Compare reassignment for store ' + row.store_number} checked={selected.has(row.schedule_item_id)}
        onChange={event => choose(event.target.checked ? [...selection, row.schedule_item_id] : selection.filter(id => id !== row.schedule_item_id))} />
        : locked(row) ? 'Protected' : 'Manual review'} />
    {shown.length > 25 && <Pager page={page} total={shown.length} setPage={setPage} allowJump />}
  </>
}


const conflictColumns = {
  store_number: 'Store', work_timing: 'Timing', schedule_date: 'Scheduled date', schedule_name: 'Run',
  scheduled_technician: 'Scheduled technician', assigned_technician: 'Assigned technician',
  conflict_type: 'Conflict', recommended_action: 'Recommended action',
  city: 'City', state: 'State', status: 'Status', assignment_effective_date: 'Effective date',
  resolution: 'Resolution', schedule_item_id: 'Item ID',
}

function LoadPackagePreview({ workspace, run, snapshot, revision, onExpired }) {
  const { data, error } = useResource('workspaces/' + workspace + '/pmt-reconciliation/' + run + '/history?' +
    new URLSearchParams({ format: 'preview', snapshot, revision }), onExpired)
  if (!data) return <Pending error={error} />
  return <PackagePreview data={data} />
}

export function PackagePreview({data}) {
  return <>
    <div className="import-counts" aria-label="Reconciled package totals">
      <span><b>{data.new}</b>New schedule rows</span>
      <span><b>{data.changed - (data.review || 0)}</b>Changed rows</span>
      {!!data.review && <span><b>{data.review}</b>Need review</span>}
      <span><b>{data.old}</b>Old snapshot rows</span>
      <span><b>{data.snapshot ? 'Yes' : 'No'}</b>Snapshot included</span>
    </div>
    {!data.new && <p role="status">There are no remaining stops from the current month onward.</p>}
    {!!data.rows.length && <details>
      <summary>Preview package changes{data.review ? ' and checks' : ''} · {data.rows.length} of {data.changed}</summary>
      <Grid columns={{ store_number: 'Store', 'Previous Technician': 'Previous technician', 'New Technician': 'New technician',
        month: 'Month', schedule_date: 'Date', sequence_number: 'Stop', status: 'Status', 'Change Type': 'Change' }}
        rows={data.rows.map(row => ({ ...row, schedule_date: row.schedule_date?.slice(0,10) }))} />
    </details>}
  </>
}

export default function PmtReconciliation({ workspace, effective, departing, scenario, reviewRange, initialRun = '', rememberRun, navigate, onExpired }) {
  const enabled = useEnabled()
  const local = new Date()
  const today = new Date(local.getTime() - local.getTimezoneOffset() * 60_000).toISOString().slice(0, 10)
  const [date, setDate] = useState(effective || today)
  const [run, setRun] = useState(initialRun)
  const [preset, setPreset] = useState(effective ? '' : 'today')
  const [filters, setFilters] = useState(initialFilters)
  const [snapshot, setSnapshot] = useState('')
  const [reason, setReason] = useState('Territory realignment after PMT assignment changes')
  const [target, setTarget] = useState(10)
  const [selection, setSelection] = useState([])
  const [protectedIds, setProtectedIds] = useState([])
  const [comparison, setComparison] = useState(null)
  const [confirmed, setConfirmed] = useState(false)
  const [revision, setRevision] = useState(0)
  const [result, setResult] = useState('')
  const [busy, setBusy] = useState(false)
  const [exportError, setExportError] = useState('')
  const [allDates, setAllDates] = useState(true)
  const params = new URLSearchParams({ date, preset, run, 'all-dates': allDates, revision })
  const endpoint = 'workspaces/' + workspace + '/pmt-reconciliation?' + params
  const { data, error } = useResource(endpoint, onExpired)

  const [gaps,setGaps] = useState({search:'',technician:''})
  const reports = scheduleReports(workspace,'reconcile',{run,date:data?.diagnostics.effective_date,
    all_dates:allDates,conflicts:filters,gaps,revision},null,!!data && !busy)
  function resetComparison() {
    setFilters(initialFilters)
    setSnapshot('')
    setResult('')
    choose([])
  }
  function choose(values) {
    setSelection(values)
    setComparison(null)
    setConfirmed(false)
    setExportError('')
  }

  async function compare(apply = false) {
    setBusy(true)
    setExportError('')
    try {
      const response = await post('workspaces/' + workspace + '/pmt-reconciliation/compare?' + params, {
        stops: selection, target: Number(target), protected:protectedIds,
        ...(apply ? { apply: true, signature: comparison.signature, reason } : {}),
      })
      setConfirmed(false)
      if (apply) {
        resetComparison()
        setResult(response.transferred + ' stops transferred. ' + response.snapshots_created + ' snapshots saved · ' +
          response.superseded + ' superseded · ' + response.rebuilt_rows + ' rebuilt · ' + response.rebuild_overflow + ' in overflow.')
        setRevision(value => value + 1)
      } else {
        setComparison(response)
        setResult('')
      }
    } catch (problem) {
      if (problem.status === 401) onExpired()
      else setExportError(problem.message)
    } finally { setBusy(false) }
  }

  async function download(compareWorkbook = false, history = '') {
    setBusy(true)
    setExportError('')
    try {
      const path = compareWorkbook ? ('workspaces/' + workspace + '/pmt-reconciliation/compare?' + params) : endpoint
      const payload = compareWorkbook ? { stops: selection, protected:protectedIds, target: Number(target), export: true, signature: comparison.signature } : { reason }
      const response = history ? await fetch('/api/workspaces/' + workspace + '/pmt-reconciliation/' + run + '/history?' +
        new URLSearchParams(history === 'updated' ? { format: history } : { snapshot })) : await fetch('/api/' + path, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
      })
      if (response.status === 401) { onExpired(); return }
      if (!response.ok) {
        const body = await response.json().catch(() => ({}))
        throw new Error(body.error || 'Could not export the reconciliation report.')
      }
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url
      link.download = history ? 'pmt-' + history + '-' + run + '.xlsx' : compareWorkbook ? 'pmt-reconciliation-comparison.xlsx' : 'pmt-reconciliation.xlsx'
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (problem) {
      setExportError(problem.message)
    } finally { setBusy(false) }
  }
  return <>
    <SectionActions title="Review Schedule Changes" status="Schedule reconciliation · PMT" help={<>
      <p>Use this after a technician leaves or assignments change. Choose the published schedule and effective date, then select Scan for conflicts.</p>
      <p>For example, if store 321 changed hands, select its transfer and use Preview repair. Review both technicians’ routes and any additional changes from rebuilding them.</p>
      <p>Scanning and previewing leave the plan unchanged. Apply selected changes revises the published schedule and saves a snapshot. Completed stops stay protected.</p>
      <Button destination="Carryover & Backlog" navigate={navigate}>Review earlier unfinished work</Button>
    </>}>
      {scenario && <p role="status">Opened from {scenario}. This review uses live assignments and scans the full run.
        Opening this review leaves the proposed assignments in the scenario.</p>}
      <h4>Choose schedule</h4>
      <div className="filterbar form-fields scan-fields">
        <Select label="Assignment effective date" value={preset} disabled={busy} onChange={value => {
          setDate(data?.diagnostics.effective_date || today); setPreset(value); resetComparison()
        }} options={[{ value: 'today', label: 'Immediately' }, { value: 'workday', label: 'Beginning of next workday' },
          { value: 'month', label: 'Beginning of next month' }, { value: '', label: 'Custom' }]} />
        <label className="select-control">Effective date <input type="date" disabled={busy} value={preset ? data?.diagnostics.effective_date || '' : date}
          onChange={event => {
            if (event.target.value) { setPreset(''); setDate(event.target.value); resetComparison() }
          }} /></label>
        <Select label="Published schedule" value={run} disabled={busy} onChange={value => { setRun(value); rememberRun?.(value); resetComparison() }}
          options={[{ value: '', label: 'All saved schedules' },
            ...(run && !data ? [{value: run, label: '#' + run + (error ? ' · Unavailable' : ' · Loading…')}] : []),
            ...(data?.runs ?? []).map(row => ({
            value: String(row.id), label: '#' + row.id + ' · ' + row.run_name,
          }))]} />
        <label className="checkbox-row"><input type="checkbox" disabled={busy} checked={allDates}
          onChange={event => { setAllDates(event.target.checked); resetComparison() }} /> Scan all dates</label>
        <Button variant={selection.length ? 'secondary' : 'primary'} disabled={busy || !data && !error}
          onClick={() => { resetComparison(); setRevision(value => value + 1) }}>Scan for conflicts</Button>
      </div>
      {data && <div className="scan-result">
        <div role="status">
          <strong>{data.conflicts.length} {data.conflicts.length===1?'conflict':'conflicts'} · {data.assigned_not_scheduled.length} {data.assigned_not_scheduled.length===1?'schedule gap':'schedule gaps'}</strong>
          <div>Scanning leaves the schedule unchanged. Review any transfers before applying them.</div>
        </div>
        {!!data.conflicts.length && <Button onClick={()=>focusSection('scan-conflicts')}>Review conflicts</Button>}
        {!!data.assigned_not_scheduled.length && <Button onClick={()=>focusSection('scan-gaps')}>Review schedule gaps</Button>}
      </div>}
      {run && data && enabled('equipment') && enabled('Published schedules') && <DepartureReview
        key={run + ':' + data.diagnostics.effective_date} workspace={workspace} run={run} initial={departing} reviewRange={run===initialRun?reviewRange:null}
        effective={data.diagnostics.effective_date} navigate={navigate} onExpired={onExpired}
        refreshed={(count,withdrawn,changes,day,followUp) => {
          resetComparison()
          setResult(<>{count} {count === 1 ? 'visit' : 'visits'} moved · {withdrawn} {withdrawn === 1 ? 'duplicate' : 'duplicates'} withdrawn.
            <DepartureHandoff run={run} effective={day} changes={changes} followUp={followUp} navigate={navigate}/></>)
          setRevision(value => value+1)
        }}/>}
      {data && <ScanSummary data={data} />}
      <div className="filterbar">
        <small>Scanning all dates includes earlier unfinished work. Only eligible transfers on published plans can be applied.</small>
      </div>
    </SectionActions>
    {result && <div role="status">{result}</div>}
    {error || !data ? <Pending error={error} /> : <>
      {run && enabled('equipment') && enabled('Published schedules') && <div className="filterbar">
        <Button onClick={()=>navigate('Published schedules',run,{route:{progress:true}})}>Review completion evidence</Button>
        <span>Choose a technician and reporting snapshot. Missing evidence does not prove a missed visit.</span>
      </div>}
      <Panel title="Reconciliation workbook" subtitle="Download conflicts, schedule gaps, affected technicians, and the original color legend.">
        <div className="filterbar">
          <label className="select-control">Report reason <input maxLength={250} value={reason} disabled={busy}
            onChange={event => { setReason(event.target.value); setConfirmed(false) }} /></label>
          <Button icon={Download} onClick={() => download()} disabled={busy}>Download reconciliation workbook</Button>
        </div>
        {exportError && <p role="alert">{exportError}</p>}
      </Panel>
      <div className="stats-grid">
        <Stat label="Schedule conflicts" value={data.conflicts.length} icon={ClipboardList} tone="orange" />
        <Stat label="Assigned stores missing a schedule" value={data.assigned_not_scheduled.length} icon={CalendarDays} tone="blue" />
        <Stat label="Affected technicians" value={data.affected.length} icon={ClipboardList} tone="red" />
        <Stat label="Protected technicians" value={data.protected.length} icon={Shield} tone="green" />
      </div>
      {!!run && <details className="extra-tools"><summary>Schedule history, snapshots and exports<SectionHint title="Schedule history, snapshots and exports"/></summary>
        <Panel title="Reconciled schedule history" subtitle="Download remaining stops, the optional older snapshot, and changes by month.">
        {!!data.snapshots.length && <p>{data.linked_snapshots ? 'Only snapshots linked to this plan are listed.' :
          'No snapshot records a link to this plan. Check the cycle and name before comparing older versions.'}</p>}
        <div className="filterbar">
          <Select label="Old schedule snapshot" value={snapshot} disabled={busy} onChange={value => { setSnapshot(value); setExportError('') }}
            options={[{ value: '', label: 'No snapshot' }, ...data.snapshots.map(row => ({
              value: String(row.id), label: '#' + row.id + ' · ' + row.run_name,
            }))]} />
          <Button icon={Download} disabled={busy} onClick={() => download(false, 'history')}>Reconciled schedule package</Button>
          <Button icon={Download} disabled={busy} onClick={() => download(false, 'updated')}>Export updated schedule</Button>
          {enabled('PMT Monthly Scheduler') && <Button disabled={busy} onClick={() => navigate('PMT Monthly Scheduler', run)}>Manage this schedule</Button>}
          {enabled('Published schedules') && <Button disabled={busy} onClick={() => navigate('Published schedules', run)}>Full schedule exports</Button>}
        </div>
        <LoadPackagePreview workspace={workspace} run={run} snapshot={snapshot} revision={revision} onExpired={onExpired} />
      </Panel></details>}
      <Panel id="scan-conflicts" title="Schedule conflicts" action={reports.action('conflicts')}>
        <details><summary>Protect technicians during repair · {protectedIds.length} selected<SectionHint title="Protect technicians during repair"/></summary>
          <p>Selected people keep their dates, stops and route order. Changing protection clears this transfer preview. Reassign remaining work has separate protections.</p>
          <div className="filterbar">
            {[...data.affected,...data.protected].map(row=><label className="checkbox-row" key={row.employee_id}>
              <input type="checkbox" checked={protectedIds.includes(row.employee_id)} disabled={busy}
                onChange={event=>{
                  setProtectedIds(event.target.checked ? [...protectedIds,row.employee_id] : protectedIds.filter(id=>id!==row.employee_id))
                  choose([])
                }} />Protect {row.technician} · #{row.employee_id}</label>)}
            {!!protectedIds.length && <Button disabled={busy} onClick={()=>{setProtectedIds([]);choose([])}}>Clear protections</Button>}
          </div>
        </details>
        <Conflicts data={data} protectedIds={protectedIds} selection={selection} choose={choose} filters={filters}
          filter={value => { setFilters(value); choose([]) }} busy={busy} />
        <div className="filterbar">
          <label className="select-control">Monthly target <input type="number" min={1} max={50} value={target} disabled={busy}
            onChange={event => { setTarget(event.target.value); choose(selection) }} /></label>
          <Button variant={selection.length && !comparison ? "primary" : "secondary"} onClick={() => compare()} disabled={busy || !data.preview_available || !selection.length || !Number.isInteger(Number(target)) || target < 1 || target > 50}>Preview repair</Button>
        </div>
        {comparison && <Panel title="Proposed schedule changes">
          <p>{selection.length} selected · {comparison.compare.filter(row => row.change_status !== 'No change').length} changed or resequenced · {comparison.protected.length} protected PMTs · {comparison.compare.length} rows compared</p>
          <p className="thresholds">{comparison.impact.transferred} transfers · {comparison.impact.rebuilt_rows} rebuilt stops · {comparison.impact.superseded} superseded · {comparison.impact.rebuild_overflow} in overflow</p>
          <p>Review both technicians’ routes. The rebuild can change other stops in the selected release half-year. Visits in other half-years stay unchanged.</p>
          {!!comparison.overlaps.length && <>
            <p role="alert">Resolve schedule and evidence conflicts across the PMT cycle before applying transfers. Completed work stays protected.</p>
            <Grid rows={comparison.overlaps} columns={{ store_number: 'Store', technician: 'Technician',
              schedule_date: 'Visit date', status: 'Status', saved_schedule: 'Schedule', run_id: 'Run ID' }} />
            {enabled('PMT Monthly Scheduler') && <Button disabled={busy} onClick={() => navigate('PMT Monthly Scheduler', run)}>Review published schedule</Button>}
          </>}
          <Grid rows={comparison.compare.map(row => ({
            ...row, old_schedule_date: visitDate(row.old_schedule_date,row.old_month_only), new_schedule_date: visitDate(row.new_schedule_date,row.new_month_only),
            source: row.selected ? 'Selected' : row.change_status === 'No change' ? 'Unchanged' : 'Also affected',
          }))} columns={{ store_number: 'Store', source: 'Scope', change_status: 'Change', old_technician: 'Current technician',
            new_technician: 'Proposed technician', old_schedule_date: 'Current date', new_schedule_date: 'Proposed date',
            old_sequence_number: 'Current stop', new_sequence_number: 'Proposed stop', city: 'City', state: 'State',
            old_month: 'Current month', new_month: 'Proposed month', status: 'Current status', new_status: 'Proposed status', schedule_name: 'Run', conflict_type: 'Conflict' }} />
          {!!comparison.overflow.length && <>
            <h3>Backlog changes</h3>
            <Grid rows={comparison.overflow} columns={{ store_number: 'Store', technician: 'Technician',
              reason: 'Reason', cycles_missed: 'Cycles missed', schedule_name: 'Run' }} />
          </>}
          <MonthReview rows={comparison.old_schedule} label="Old schedule" />
          <MonthReview rows={comparison.new_schedule} label="New schedule preview" proposed />
          <details><summary>Protected PMTs · {comparison.protected.length}</summary>
            <Grid id="employee_id" columns={techColumns} rows={comparison.protected} />
          </details>
          <Button icon={Download} onClick={() => download(true)} disabled={busy}>Download comparison workbook</Button>
          {!!comparison.compare.length && !comparison.overlaps.length && <>
            <label className="checkbox-row"><input type="checkbox" checked={confirmed}
              onChange={event => setConfirmed(event.target.checked)} /> Confirm the reviewed schedule changes</label>
            <p>Applying revises the published schedule and saves a recovery snapshot. Review all affected stops before confirming.</p>
            <div className="filterbar">
              <Button disabled={busy} onClick={() => choose(selection)}>Cancel preview</Button>
              <Button variant="primary" onClick={() => compare(true)} disabled={!confirmed || busy}>Apply selected changes</Button>
            </div>
          </>}
        </Panel>}
      </Panel>
      <Panel id="scan-gaps" title="Assigned stores missing a schedule" action={reports.action('assigned_not_scheduled')} subtitle="Includes stores scheduled under another PMT and assignments to technicians without a schedule. Use Schedule health for the full list of missing stops.">
        <Gaps rows={data.assigned_not_scheduled} gaps={gaps} change={setGaps} />
      </Panel>
      <Panel title="Affected technicians" action={reports.action('affected')}>
        <Grid rows={data.affected} id="employee_id" columns={techColumns} />
      </Panel>
      <Panel title="Protected technicians" action={reports.action('protected')}>
        <Grid rows={data.protected} id="employee_id" columns={techColumns} />
      </Panel>
      {reports.center}
    </>}
  </>
}
