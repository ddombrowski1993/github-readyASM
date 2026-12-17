import {SectionHint} from './ContextHelp'
import { rebuildDates, visitDate } from './pmtVisitDate'
import { scheduleReports } from './ScheduleExports'
import { useEnabled } from './availability'
import React, { lazy, Suspense, useRef, useState } from 'react'
import { CalendarDays, CheckCircle, ClipboardList, MapPin, Store, Users } from 'lucide-react'
import { Button, Panel, SearchBox, Select, Stat } from './ui'
import { Pending, post, useResource } from './live'
import { Grid, Pager } from './workflows'

const GeographicMap = lazy(() => import('./GeographicMap'))
const PmtAddStops = lazy(() => import('./PmtAddStops'))
const PmtRebuild = lazy(() => import('./PmtRebuild'))
const PmtMapRoute = lazy(() => import('./PmtMapRoute'))
const PmtHealth = lazy(() => import('./PmtHealth'))
const PmtOverview = lazy(() => import('./PmtOverview'))
const key = row => String(row.schedule_item_id)
const month = row => row.schedule_date.slice(0, 7)
const choice = row => ({ value: key(row), label: '#' + row.sequence_number + ' · Store ' + row.store_number })

function CompletionEvidence({ workspace, plan, manual }) {
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const section = manual ? 'manual' : 'other'
  const reports = scheduleReports(workspace, 'pmtplan', { run:plan.id, version:plan.version, search }, [section])
  const evidence = plan.rows.filter(row => row.manual === manual)
  const rows = evidence.filter(row =>
    [row.technician,row.store_number,row.schedule_date,row.notes].join(' ').toLowerCase().includes(search.trim().toLowerCase()))
  return <details>
    <summary>{manual ? 'Manual completions counted' : 'Other completed statuses excluded'} · {evidence.length}</summary>
    {reports.action(section)}
    <SearchBox value={search} onChange={value => {setSearch(value); setPage(1)}} placeholder="Find completion evidence…" />
    <Grid rows={rows.slice((page-1)*25,page*25)} id="schedule_item_id" columns={{
      technician:'Technician', store_number:'Store', schedule_date:'Date', status:'Status', notes:'Completion notes',
      schedule_source:'Source', created_at:'Created', updated_at:'Updated', employee_id:'Technician ID', schedule_item_id:'Stop ID',
    }} />
    <Pager page={page} setPage={setPage} total={rows.length} allowJump />
  </details>
}

export default function PmtManage({ onPlanChanged, workspace, navigate, initialRun = '', rememberRun, route, onExpired, layers, receivers }) {
  const enabled = useEnabled()
  const endpoint = 'workspaces/' + workspace + '/pmt-manage'
  const [revision, setRevision] = useState(0)
  const [selection, setSelection] = useState(initialRun)
  const [message, setMessage] = useState('')
  const [receipt, setReceipt] = useState(null)
  const routeGuard = useRef(null)
  const editGuard = useRef(null)
  const canLeaveRoute = () => (!routeGuard.current || routeGuard.current()) && (!editGuard.current || editGuard.current())
  const runs = useResource(endpoint + '?rev=' + revision, onExpired)
  const selected = selection || String(runs.data?.[0]?.id || '')
  const available = runs.data?.some(run => String(run.id) === selected)
  React.useEffect(() => {
    if (runs.data && (!available || selected !== initialRun)) rememberRun?.(available ? selected : '')
  }, [runs.data, available, selected, initialRun, rememberRun])
  const path = available ? endpoint + '/' + selected : null
  const detail = useResource(path && path + '?rev=' + revision, onExpired)
  function saved(result) {
    onPlanChanged?.()
    setReceipt(result.action === 'map' ? result : null)
    if (result.action === 'delete-plan') {
      setMessage('Deleted ' + result.name + ' · ' + result.count + ' stops removed.' +
        (result.snapshots ? ' A read-only snapshot is available under Published schedules.' : ''))
      setSelection('')
    } else if (result.action === 'archive-outside') {
      setMessage(result.count + ' active stops outside the schedule period archived. Completed records retained.')
    } else if (result.action === 'map') {
      setMessage('Route saved · ' + result.export_visible_rows + ' stops verified for export · ' + result.superseded +
        ' previous stops superseded. A snapshot is available under Published schedules.')
    } else if (result.action === 'resolve') {
      setMessage('Resolved ' + result.stores + (result.stores === 1 ? ' store conflict' : ' store conflicts') + ' · ' + result.moved + ' moved · ' +
        result.superseded + ' superseded · ' + result.resequenced_rows + ' stops renumbered.')
    } else if (result.action === 'rebuild') {
      setMessage('Rebuilt ' + result.scheduled + ' of ' + result.assigned + ' assigned stores · ' + result.overflow +
        ' in overflow · ' + result.created + ' added · ' + result.updated + ' updated · ' + result.superseded +
        ' superseded. The previous plan is saved under Published schedules.')
    } else if (result.action === 'add') {
      setMessage(result.created + (result.created === 1 ? ' stop' : ' stops') + ' added · ' + result.updated + ' updated · ' +
        result.superseded + ' superseded. Verified ' + result.export_visible_rows +
        (result.export_visible_rows === 1 ? ' changed stop' : ' changed stops') + ' for export.')
    } else {
      setMessage(result.updated + ' stops updated · ' + result.removed + ' removed. The previous plan is available under Published schedules.')
    }
    setRevision(value => value + 1)
  }
  return <Panel title="Manage published PMT schedules" subtitle="Edit active routes without changing store assignments."
    action={enabled('Schedule reconciliation') && <Button disabled={!runs.data || (!!selected && !runs.data.some(run => String(run.id) === selected))}
      onClick={() => canLeaveRoute() && navigate('Schedule reconciliation', selected)}>Reconcile assignments</Button>}>
    {message && <p role="status">{message}</p>}
    {receipt && <details open>
      <summary>Saved route verification · {receipt.technician}</summary>
      <Grid id="month" rows={Object.keys(receipt.employee_month_counts).sort((a, b) => Date.parse(a) - Date.parse(b)).map(month => ({
        month, proposed: receipt.expected_month_counts[month] || 0, exported: receipt.export_month_counts[month] || 0,
        total: receipt.employee_month_counts[month],
      }))} columns={{ month: 'Month', proposed: 'Proposed stops', exported: 'Verified in export', total: 'All active PMT stops' }} />
    </details>}
    {!runs.data ? <Pending error={runs.error} /> : !selected ? <p>No published schedules yet.</p> : <>
      <div className="filterbar">
        <Select label="Published PMT plan" value={available ? selected : ''}
          options={[...(!available ? [{value: '', label: 'Choose an available plan'}] : []),
            ...runs.data.map(run => ({ value: String(run.id), label: run.run_name + ' · #' + run.id }))]}
          onChange={id => { if (canLeaveRoute()) { setMessage(''); setReceipt(null); setSelection(id) } }} />
        <Button onClick={() => { if (canLeaveRoute()) { setMessage(''); setReceipt(null); setRevision(value => value + 1) } }}>Reload plan</Button>
      </div>
      {!available ? <p role="alert">This plan is no longer published in this workspace. Choose a plan to continue.</p> :
        !detail.data ? <Pending error={detail.error} /> :
        <Plan workspace={workspace} key={selected + ':' + revision} plan={detail.data} layers={layers} receivers={receivers} path={path} routeGuard={routeGuard} editGuard={editGuard}
          initialRoute={selected===initialRun?route:null} remember={(employee,month)=>rememberRun(selected,false,{employee,month})}
          navigate={navigate} onExpired={onExpired} onSaved={saved} />}
    </>}
  </Panel>
}

const recordFields = { schedule_date: 'Date', sequence_number: 'Stop', technician: 'Scheduled PMT',
  assigned_technician: 'Current owner', store_number: 'Store', address: 'Address', city: 'City', state: 'State',
  zip: 'ZIP', status: 'Status', cycle_label: 'Cycle', notes: 'Completion notes' }

function PlanRecords({ workspace, plan, path, onExpired }) {
  const [term, search] = useState('')
  const [status, setStatus] = useState('')
  const [period, setPeriod] = useState('')
  const [page, setPage] = useState(1)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const options = (name, values) => [{ label: name, value: '' }, ...[...new Set(values.filter(Boolean))].sort()]
  const query = term.trim().toLowerCase()
  const rows = plan.rows.filter(row => (!status || row.status === status) && (!period || month(row) === period)
    && (!query || Object.keys(recordFields).some(k => String(row[k] ?? '').toLowerCase().includes(query))))
    .sort((a,b) => a.schedule_date.localeCompare(b.schedule_date) || (a.technician || '').localeCompare(b.technician || '')
      || a.sequence_number - b.sequence_number)
  async function download() {
    setBusy(true); setError('')
    try {
      const response = await fetch('/api/' + path + '?records=xlsx')
      if (response.status === 401) return onExpired()
      if (!response.ok) throw Error('Unable to export this schedule. Refresh and try again.')
      const link = document.createElement('a')
      link.href = URL.createObjectURL(await response.blob())
      link.download = 'pmt_schedule_plan_' + plan.id + '.xlsx'
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 1000)
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  const reports = scheduleReports(workspace, 'pmtplan',
    { run:plan.id, version:plan.version, search:query, status, month:period }, ['records'])
  return <section aria-label="Full schedule records">
    {reports.heading('records')}
    <p>The table shows active and completed stops in this cycle. Export Full Schedule includes all eligible active stops across the plan, regardless of table filters.</p>
    <div className="filterbar">
      <SearchBox value={term} placeholder="Search schedule records…" onChange={v => { search(v); setPage(1) }} />
      <Select label="Record month" value={period} options={options('All months', plan.rows.map(month))}
        onChange={v => { setPeriod(v); setPage(1) }} />
      <Select label="Record status" value={status} options={options('All statuses', plan.rows.map(row => row.status))}
        onChange={v => { setStatus(v); setPage(1) }} />
      <Button disabled={busy} onClick={download}>{busy ? 'Preparing workbook…' : 'Export Full Schedule'}</Button>
    </div>
    {error && <p role="alert">{error}</p>}
    <Grid columns={recordFields} rows={rows.slice((page-1)*25,page*25)} id="schedule_item_id" />
    <Pager page={page} total={rows.length} setPage={setPage} allowJump />
  </section>
}

function PreviewGrid({ rows, ...props }) {
  const [requested, setPage] = useState(1)
  const page = Math.min(requested, Math.max(1, Math.ceil(rows.length / 25)))
  return <>
    <Grid {...props} rows={rows.slice((page - 1) * 25, page * 25)} />
    {rows.length > 25 && <Pager page={page} setPage={setPage} total={rows.length} allowJump />}
  </>
}

function ChangePreviews({ additions, rebuild, moves, open }) {
  const [expanded, setExpanded] = useState(false)
  return <details className="help-section" onToggle={event => setExpanded(event.currentTarget.open)}>
    <summary>Preview pending changes · {[additions, rebuild, moves].filter(Boolean).length}</summary>
    {expanded && <>
    <p>Each preview compares against the saved plan. Saving one change refreshes this plan and clears other previews.</p>
    {additions && <>
      <h3>Additions and transfers · {additions.rows.length} stops</h3>
      <PreviewGrid id="store_id" rows={additions.rows.map(row => ({ ...row, 'Proposed Date': visitDate(row, 'Proposed Date') }))} columns={{ technician: 'PMT', store_number: 'Store',
        'Proposed Date': 'Proposed date', 'Proposed Stop': 'Stop', 'Manual or Auto-Filled': 'Source' }} />
      <Button onClick={() => open('add')}>Review additions</Button>
    </>}
    {rebuild && <>
      <h3>Rebuild · {rebuild.removed.length} leaving the schedule · {rebuild.overflow.length} in overflow</h3>
      <PreviewGrid id="store_id" rows={rebuild.rows.map(rebuildDates)} columns={{ store: 'Store', action: 'Action', previous: 'Current PMT',
        was: 'Current date', date: 'Proposed date', position: 'Stop' }} />
      <Button onClick={() => open('rebuild')}>Review rebuild</Button>
    </>}
    {moves && <>
      <h3>Manual changes · {moves[0].technician}</h3>
      <PreviewGrid id="schedule_item_id" rows={moves} columns={{ store_number: 'Store', city: 'City', state: 'State',
        schedule_date: 'Saved date', sequence_number: 'Saved stop', date: 'Proposed date', sequence: 'Proposed stop',
        status: 'Proposed status', notes: 'Notes' }} />
    </>}
    </>}
  </details>
}

function Plan({ plan: savedPlan, layers, receivers, navigate, initialRoute, remember, routeGuard, editGuard, ...actions }) {
  const conflictPanel = useRef(null)
  const [tool, switchTool] = useState('')
  function setTool(next) {
    if (!routeGuard.current || routeGuard.current()) switchTool(next)
  }
  const [additions, setAdditions] = useState(null)
  const [rebuild, setRebuild] = useState(null)
  const [moves, setMoves] = useState(null)
  const pendingMoves = Boolean(moves)
  React.useEffect(() => {
    if (!pendingMoves) return
    editGuard.current = () => window.confirm('Discard unsaved changes to published stops?')
    function warn(event) { event.preventDefault(); event.returnValue = true }
    window.addEventListener('beforeunload', warn)
    return () => {
      editGuard.current = null
      window.removeEventListener('beforeunload', warn)
    }
  }, [pendingMoves, editGuard])
  const [rebuildId, setRebuildId] = useState('')
  const plan = React.useMemo(() => ({ ...savedPlan, rows: savedPlan.rows.map(row =>
    row.month_only ? { ...row, schedule_date: visitDate(row) } : row) }), [savedPlan])
  const { counts, rows } = plan
  const people = new Map(rows.filter(row => row.employee_id != null).map(row => [String(row.employee_id), row.technician]))
  for(const person of plan.people) if(!people.has(String(person.employee_id))) people.set(String(person.employee_id),person.technician_name)
  for(const person of receivers) if(!people.has(String(person.id))) people.set(String(person.id),person.name)
  const [chosen, setTechnician] = useState(initialRoute?.employee || '')
  const technician=chosen || String(rows.find(row => row.editable)?.employee_id ?? people.keys().next().value ?? '')
  const [period, setPeriod] = useState(initialRoute?.month || '')
  const route = rows.filter(row => String(row.employee_id) === technician)
  const months = [...new Set(rows.map(month))].sort()
  const date = period || route.map(month).sort()[0] || 'all'
  const eligible = plan.people.some(p=>String(p.employee_id)===technician)
  const allMonths = date === 'all'
  const matches = allMonths ? route : route.filter(row => month(row) === date)
  const editable = matches.filter(row => row.editable).sort((a, b) =>
    month(a).localeCompare(month(b)) || a.sequence_number - b.sequence_number)
  const protectedRows = matches.filter(row => !row.editable)
  return <>
    <p>{plan.start} to {plan.end}</p>
    <div className="stats-grid">
      <Stat label="Active PMTs" value={counts.technicians} icon={Users} tone="teal" />
      <Stat label="Active stores" value={counts.stores} detail={counts.active + ' active stops'} icon={Store} tone="blue" />
      <Stat label="Assigned without active stops" value={counts.missing} detail="Includes assigned stores already completed" icon={ClipboardList} tone="orange" />
      <Stat label="Manual completions" value={counts.manual} detail={counts.other_completed + ' other completed statuses'} icon={CheckCircle} tone="green" />
    </div>
    {counts.active !== counts.stores && <p role="alert">Some stores have multiple visits or a visit has no store. Check the release cycles, returns and schedule conflicts before rebuilding.</p>}
    {counts.active < counts.assigned / 2 && <p role="alert">This plan has {counts.active} active {counts.active === 1 ? 'stop' : 'stops'} against {counts.assigned} assigned stores. If you expected the full team, check the selected schedule.</p>}
    <details><summary>Selected schedule summary · #{plan.id}</summary>
      <div className="import-counts">{Object.entries({
        'Current assigned stores': counts.assigned, 'Active stops': counts.active, 'Cancelled or skipped in current rows': counts.cancelled,
        'All schedule records': plan.cleanup.total,
        'Saved technicians': counts.saved.technicians, 'Saved stores': counts.saved.stores,
        'Saved unscheduled': counts.saved.unscheduled,
      }).map(([label,value]) => <span key={label}><b>{value ?? 'Unavailable'}</b>{label}</span>)}</div>
      <p>Current rows keep recurring visits in different release cycles and separate targeted returns. Saved counts reflect the run record. Manual completions require a completed status and a “Completed on” note.</p>
      <Grid columns={{status:'Status',current:'Current rows',raw:'All saved rows'}} id="status"
        rows={Object.entries(plan.cleanup.breakdown).sort((a,b) => b[1]-a[1]).map(([status,raw]) =>
          ({status,raw,current:counts.breakdown[status] ?? 0}))} />
      {[true,false].map(manual => <CompletionEvidence workspace={actions.workspace} key={plan.version + manual} plan={plan} manual={manual} />)}
    </details>
    {!!plan.cleanup.outside.length && <Cleanup plan={plan} {...actions} />}
    {!!plan.cleanup.conflicts.length && <div ref={conflictPanel} tabIndex={-1} aria-label="Plan conflicts" role="region">
      <Conflicts key={plan.version} plan={plan} {...actions} />
    </div>}
    {!!people.size && <div className="filterbar">
      <Select label="Scheduled PMT" value={technician} disabled={tool === 'map'}
        options={[...(!people.has(technician)?[{value:technician,label:'Unavailable technician'}]:[]),
          ...Array.from(people, ([value, label]) => ({ value, label }))]}
        onChange={value => {
          if (editGuard.current && !editGuard.current()) return
          const next=rows.filter(row=>String(row.employee_id)===value).map(month).sort()[0] || 'all'
          setTechnician(value);setPeriod(next);remember(value,next)
          if(!additions&&!rebuild)setTool('')
        }} />
      <Select label="Scheduled month" value={date} disabled={tool === 'map'}
        options={[...(!allMonths&&!months.includes(date)?[date]:[]),...months,{value:'all',label:'All months'}]}
        onChange={value => {
          if (editGuard.current && !editGuard.current()) return
          setPeriod(value); remember(technician,value)
          if (!additions && !rebuild) setTool('')
        }} />
      {!eligible && <p role="status">This PMT has no eligible store assignments. Select a PMT with assignments to build a route or add stops.</p>}
    </div>}
    <div className="filterbar">
      <Button onClick={() => setTool(tool === 'records' ? '' : 'records')}>{tool === 'records' ? 'Close schedule rows' : 'View all schedule rows'}</Button>
      <Button onClick={() => setTool(tool === 'health' ? '' : 'health')}>{tool === 'health' ? 'Close health review' : 'Schedule health'}</Button>
      <Button onClick={() => setTool(tool === 'overview' ? '' : 'overview')}>{tool === 'overview' ? 'Close overview' : 'Technician overview'}</Button>
      {!!plan.people.length && <Button disabled={!eligible} variant="primary" onClick={() => setTool(tool === 'map' ? '' : 'map')}>
        {tool === 'map' ? 'Close map builder' : 'Map Route Builder'}
      </Button>}
      {!!plan.people.length && <Button disabled={!eligible&&!additions} onClick={() => setTool(tool === 'add' ? '' : 'add')}>{tool === 'add' ? 'Close add stores' : 'Add or transfer assigned stores'}</Button>}
      {!!(plan.people.length || people.size) && <Button onClick={() => { setRebuildId(technician); setTool(tool === 'rebuild' ? '' : 'rebuild') }}>
        {tool === 'rebuild' ? 'Close rebuild' : 'Rebuild / Balance'}
      </Button>}
    </div>
    {(additions || rebuild || moves) && <ChangePreviews additions={additions} rebuild={rebuild} moves={moves} open={setTool} />}
    {tool === 'records' && <PlanRecords plan={plan} {...actions} />}
    {tool === 'overview' && <Suspense fallback={<Pending />}><PmtOverview run={plan.id} initial={technician} initialMonth={months.includes(period) ? period : ''} {...actions}
      rebuild={id => { setRebuildId(id); setTool('rebuild') }} /></Suspense>}
    {(tool === 'add' || additions) && <div hidden={tool !== 'add'}><Suspense fallback={<Pending />}>
      <PmtAddStops plan={plan} initialTechnician={technician} initialMonth={allMonths ? '' : date}
        review={additions} setReview={setAdditions} active={tool === 'add'} {...actions} />
    </Suspense></div>}
    {tool === 'health' && <Suspense fallback={<Pending />}><PmtHealth plan={plan} navigate={navigate}
      reviewConflicts={() => { conflictPanel.current?.focus(); conflictPanel.current?.scrollIntoView({ block: 'center' }) }}
      onRebuild={id => { setRebuildId(id); setTool('rebuild') }} {...actions} /></Suspense>}
    {(tool === 'rebuild' || rebuild) && <div hidden={tool !== 'rebuild'}><Suspense fallback={<Pending />}>
      <PmtRebuild plan={plan} initial={rebuildId} review={rebuild} setReview={setRebuild} active={tool === 'rebuild'} {...actions} />
    </Suspense></div>}
    {tool === 'map' && <Suspense fallback={<Pending />}><PmtMapRoute plan={plan} layers={layers} initial={technician} routeGuard={routeGuard} initialMonth={months.includes(period) ? period : ''} {...actions} /></Suspense>}
    {people.size ? <>
      {!!protectedRows.length && <details><summary>{protectedRows.length} completed or no longer assigned stops · Read only</summary>
        <Grid id="schedule_item_id" rows={protectedRows} columns={{ store_number: 'Store', schedule_date: 'Date', status: 'Status', notes: 'Notes' }} />
      </details>}
      {editable.length ? <RouteEditor key={technician + ':' + date} rows={editable} allMonths={allMonths} plan={plan} setMoves={setMoves} {...actions} />
        : <p>No editable stops for this technician in this month.</p>}
    </> : <p>This plan has no active or completed routes.</p>}
    <Cleanup plan={plan} deleting {...actions} />
  </>
}

function Conflicts({ plan, path, onExpired, onSaved }) {
  const { conflicts } = plan.cleanup
  const available = conflicts.filter(entry => !entry.issue).map(entry => entry.store)
  const [keep, setKeep] = useState(() => Object.fromEntries(conflicts.map(group => [group.store, group.keep])))
  const [preview, setPreview] = useState(null)
  const [selected, setSelected] = useState([])
  const [confirmed, setConfirmed] = useState(false)
  const [notes, setNotes] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  function choose(stores) {
    setConfirmed(false); setSelected(stores); setError(''); setPreview(null)
  }
  async function review(apply) {
    setBusy(true); setError('')
    try {
      const result = await post(path + (apply ? '/resolve-conflicts' : '/preview-conflicts'), {
        stores: selected, keep: selected.map(store => keep[store]), notes, version: plan.version,
        ...(apply && { confirm: confirmed, signature: preview.signature }),
      })
      if (apply) onSaved({ ...result, action: 'resolve' })
      else setPreview(result)
    } catch (failure) {
      setPreview(null); setConfirmed(false)
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally { setBusy(false) }
  }
  return <Panel title={'Schedule conflicts · ' + conflicts.length + (conflicts.length === 1 ? ' store' : ' stores')}
    subtitle="Keep one active visit for the current owner. Completed visits stay in the schedule history."
    help="Select a store and choose the visit to keep. For example, keeping April instead of March withdraws the March visit. Preview selected changes shows who will visit and which stops will be renumbered. Resolve selected conflicts saves a snapshot and revises the published schedule.">
    <div className="filterbar">
      <Button disabled={busy || !available.length} onClick={() => choose(available)}>Select all eligible</Button>
      <Button disabled={busy || !selected.length} onClick={() => choose([])}>Clear conflicts selection</Button>
    </div>
    {conflicts.map(group => <div key={group.store}>
      <label className="checkbox-row"><input type="checkbox" aria-label={'Resolve store ' + group.number}
        disabled={busy || !!group.issue} checked={selected.includes(group.store)}
        onChange={e => choose(e.target.checked ? [...selected, group.store] : selected.filter(id => id !== group.store))} />
        Store {group.number} · Assigned to {group.assigned || 'Unassigned'}
      </label>
      {group.issue && <p>{group.issue}</p>}
      {!group.issue && group.rows.length > 1 && <Select label={'Visit to keep for store ' + group.number}
        disabled={busy} value={keep[group.store]} options={group.rows.map(row => ({
          value: row.schedule_item_id,
          label: [visitDate(row), row.technician, 'Visit #' + row.schedule_item_id,
            row.schedule_item_id === group.keep && 'Recommended'].filter(Boolean).join(' · '),
        }))} onChange={value => {
          setKeep({ ...keep, [group.store]: Number(value) })
          choose(selected.includes(group.store) ? selected : [...selected, group.store])
        }} />}
      <Grid id="schedule_item_id" rows={group.rows.map(row => ({
        ...row, date: visitDate(row), action: group.issue ? 'Review required' :
          row.schedule_item_id !== keep[group.store] ? 'Withdraw' : row.employee_id === group.owner ? 'Keep' : 'Move to ' + group.assigned,
      }))} columns={{ technician: 'Scheduled PMT', date: 'Date', sequence_number: 'Stop', status: 'Status',
        conflict_type: 'Conflict', action: 'Proposed change' }} />
    </div>)}
    {!!selected.length && <>
      <label className="select-control">Resolution note<textarea aria-label="Resolution note" value={notes} disabled={busy} maxLength={1000}
        onChange={e => { setNotes(e.target.value); choose(selected) }} /></label>
      {!preview && <Button variant="primary" disabled={busy} onClick={() => review(false)}>
        {busy ? 'Checking visits…' : 'Preview selected changes'}
      </Button>}
      {preview && <>
        <h3>Published schedule changes · {preview.changes.length} visits</h3>
        <Grid id="schedule_item_id" rows={preview.changes.map(row => ({ ...row, date: visitDate(row) }))}
          columns={{ number: 'Store', schedule_item_id: 'Visit', date: 'Date', technician: 'Current PMT', after: 'Proposed PMT',
            sequence_number: 'Current stop', new_position: 'Proposed stop', action: 'Action' }} />
        <Button disabled={busy} onClick={() => choose(selected)}>Cancel preview</Button>
        {preview.issues.length ? <div role="alert">{preview.issues.map((issue, i) => <p key={i}>{issue}</p>)}</div> : <>
          <label className="checkbox-row"><input type="checkbox" checked={confirmed} disabled={busy}
            onChange={e => setConfirmed(e.target.checked)} />Confirm the listed changes to the published schedule</label>
          <Button variant="primary" disabled={!confirmed || busy} onClick={() => review(true)}>
            {busy ? 'Saving changes…' : 'Resolve selected conflicts (' + selected.length + ')'}
          </Button>
        </>}
      </>}
    </>}
    {error && <p role="alert">{error}</p>}
  </Panel>
}


function Cleanup({ plan, path, onExpired, onSaved, deleting = false }) {
  const [confirmation, setConfirmation] = useState('')
  const [confirm, setConfirm] = useState(false)
  const [notes, setNotes] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const { outside, total } = plan.cleanup
  const ids = outside.filter(row => row.active).map(row => row.schedule_item_id)
  async function save() {
    setBusy(true); setError('')
    try {
      onSaved(await post(path + (deleting ? '/delete-plan' : '/archive-outside'), {
        version: plan.version, confirm, ...(deleting ? { confirmation } : { ids, notes }),
      }))
    } catch (problem) {
      if (problem.status === 401) onExpired()
      else setError(problem.message)
      setConfirm(false)
    } finally { setBusy(false) }
  }
  return <details open={!deleting && ids.length > 0 ? true : undefined}>
    <summary>{deleting ? 'Delete entire PMT plan' : 'Outside the plan period · ' + ids.length + ' active'}</summary>
    {deleting ? <>
      <p role="alert">This marks {plan.name} as deleted and removes all {total} PMT stops in this plan, including completed records.
        A snapshot preserves the rows for historical review. Ownership stays unchanged.</p>
      <label className="select-control">Type DELETE to remove this plan
        <input value={confirmation} onChange={e => { setConfirmation(e.target.value); setConfirm(false) }} /></label>
    </> : <>
      <Grid id="schedule_item_id" rows={outside.map(row => ({ ...row, action: row.active ? 'Archive' : 'Keep' }))}
        columns={{ schedule_date: 'Date', sequence_number: 'Stop', technician: 'Scheduled PMT', assigned_technician: 'Assigned PMT',
          store_number: 'Store', city: 'City', state: 'State', status: 'Status', schedule_source: 'Source', notes: 'Notes', action: 'Action' }} />
      {!!ids.length && <label className="select-control">Cleanup note
        <textarea maxLength={8000} value={notes} onChange={e => { setNotes(e.target.value); setConfirm(false) }} /></label>}
    </>}
    {(deleting || ids.length > 0) && <>
      <label className="checkbox-row"><input type="checkbox" checked={confirm} onChange={e => setConfirm(e.target.checked)} />
        {deleting ? 'I understand this deletes the entire selected schedule plan.' : 'Archive all listed active stops outside this schedule period.'}
      </label>
      <Button disabled={busy || !confirm || (deleting && confirmation !== 'DELETE')} onClick={save}>
        {deleting ? 'Delete entire schedule plan' : 'Archive out-of-period stops'}
      </Button>
      {error && <p role="alert">{error}</p>}
    </>}
  </details>
}

function Completions({ rows, busy, edited, submit, reset, allMonths }) {
  const [ids, setIds] = useState([])
  const [search, setSearch] = useState('')
  const query = search.trim().toLowerCase()
  const matching = rows.filter(row => [row.store_number, row.city, row.notes].some(
    value => String(value ?? '').toLowerCase().includes(query)))
  const selected = new Set(ids)
  const matches = matching.map(row => row.schedule_item_id)
  const hidden = ids.length - matches.filter(id => selected.has(id)).length
  const [note, setNote] = useState('')
  const [date, setDate] = useState(() => {
    const now = new Date()
    return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
  })
  return <details className="help-section">
    <summary>Mark PMT stores completed · {rows[0].technician} · {allMonths ? 'All months' : month(rows[0])}<SectionHint title="Mark PMT stores completed"/></summary>
    {edited ? <p>Save or discard pending route edits before recording completions.</p> : <>
      <p>Only select visits that took place. The original schedule date and previous notes will be retained.</p>
      <div className="filterbar">
        <label className="select-control">Completed date<input type="date" value={date} disabled={busy}
          onChange={event => { setDate(event.target.value); reset() }} /></label>
        <label className="select-control">Completion note<input value={note} maxLength={8000} disabled={busy}
          onChange={event => { setNote(event.target.value); reset() }} /></label>
      </div>
      <div className="filterbar">
        <SearchBox value={search} onChange={setSearch} placeholder="Find store, city or completion notes…" />
        <Button disabled={busy || !matches.length || matches.every(id => selected.has(id))}
          onClick={() => { setIds([...new Set([...ids, ...matches])]); reset() }}>Select matching ({matching.length})</Button>
        <Button disabled={busy || !ids.length} onClick={() => { setIds([]); reset() }}>Clear selection</Button>
      </div>
      {!!hidden && <p role="status">{hidden} selected outside this search. Review includes all selected stores.</p>}
      <Grid id="schedule_item_id" rows={matching.map(row => ({ ...row, done: <input type="checkbox" disabled={busy}
        aria-label={'Mark completed ' + row.store_number + (allMonths ? ' on ' + row.schedule_date : '')} checked={ids.includes(row.schedule_item_id)}
        onChange={event => {
          setIds(event.target.checked ? [...ids, row.schedule_item_id] : ids.filter(id => id !== row.schedule_item_id))
          reset()
        }} /> }))} columns={{ done: 'Complete', sequence_number: 'Stop', store_number: 'Store',
        ...(allMonths && { schedule_date: 'Scheduled date' }), city: 'City', status: 'Recorded status', notes: 'Previous notes' }} />
      <Button disabled={busy || !date || !ids.length} onClick={() => submit(false, ids.map(id => ({
        id, completed_on: date, note,
      })))}>Review completions ({ids.length})</Button>
    </>}
  </details>
}


function RouteEditor({ rows, plan, path, onExpired, onSaved, setMoves, allMonths }) {
  React.useEffect(() => () => setMoves(null), [setMoves])
  const [edits, setEdits] = useState({})
  const [review, setReview] = useState(null)
  const [confirmed, setConfirmed] = useState(false)
  const [problem, setProblem] = useState('')
  const [busy, setBusy] = useState(false)
  const [page, setPage] = useState(1)
  const [show, setShow] = useState(false)
  const [from, setFrom] = useState(key(rows[0]))
  const [after, setAfter] = useState('')
  const values = row => edits[key(row)] || { id: row.schedule_item_id, date: row.schedule_date,
    sequence: row.sequence_number, status: row.status || 'Scheduled', notes: row.notes || '', remove: false }
  const proposedMonth = row => values(row).date.slice(0, 7)
  const ordered = [...rows].sort((a, b) =>
    (allMonths && proposedMonth(a).localeCompare(proposedMonth(b))) || values(a).sequence - values(b).sequence)
  const moveChoice = row => allMonths ? { value: key(row), label: proposedMonth(row) + ' · #' +
    values(row).sequence + ' · Store ' + row.store_number } : choice(row)
  const visible = ordered.filter(row => {
    const item = values(row)
    return !item.remove && item.date && (allMonths || proposedMonth(row) === month(row)) && !['Cancelled', 'Skipped'].includes(item.status)
  })
  const segments = [[]]
  let previousMonth
  if (show) for (const row of visible) {
    if (previousMonth && previousMonth !== proposedMonth(row)) segments.push([])
    previousMonth = proposedMonth(row)
    if (Number.isFinite(row.latitude) && Number.isFinite(row.longitude)) segments.at(-1).push([row.longitude, row.latitude])
    else segments.push([])
  }
  function stage(next) {
    setMoves(Object.keys(next).length ? rows.map(row => {
      const proposed = next[key(row)] || { date: row.schedule_date, sequence: row.sequence_number }
      return { ...row, ...proposed, status: proposed.remove ? 'Remove' : proposed.status || row.status }
    }).sort((a, b) => a.date.slice(0, 7).localeCompare(b.date.slice(0, 7)) || a.sequence - b.sequence) : null)
    setReview(null); setConfirmed(false); setProblem(''); setEdits(next)
  }
  function edit(row, updates) {
    stage({ ...edits, [key(row)]: { ...values(row), ...updates } })
  }
  function move() {
    const source = ordered.find(row => key(row) === from)
    const next = ordered.filter(row => key(row) !== from)
    const at = after ? next.findIndex(row => key(row) === after) + 1 : 0
    next.splice(at, 0, source)
    const target = after ? next[at - 1] : ordered[0]
    const destination = proposedMonth(target)
    const origin = proposedMonth(source)
    const proposed = { ...edits }
    const positions = new Map()
    for (const row of next) {
      const period = row === source ? destination : proposedMonth(row)
      if (allMonths && period !== origin && period !== destination) continue
      const sequence = (positions.get(period) || 0) + 1
      positions.set(period, sequence)
      proposed[key(row)] = { ...values(row), sequence,
        ...(allMonths && row === source && destination !== origin && {
          date: source.month_only ? destination : target.month_only ? '' : values(target).date,
        }) }
    }
    stage(proposed)
    setPage(Math.floor(at / 25) + 1)
  }
  async function submit(save, batch = null) {
    setBusy(true); setProblem('')
    try {
      const result = await post(path + (save ? '/save' : '/review'), {
        version: plan.version, edits: batch || review?.batch || Object.values(edits),
        ...(save ? { signature: review.signature, confirm: confirmed } : {}),
      })
      if (save) onSaved(result)
      else { setReview({ ...result, batch }); setConfirmed(false) }
    } catch (error) {
      setReview(null); setConfirmed(false)
      if (error.status === 401) onExpired()
      else setProblem(error.message)
    } finally { setBusy(false) }
  }
  return <>
    <div className="filterbar">
      <Button icon={MapPin} onClick={() => setShow(!show)}>{show ? 'Hide route' : 'Show active route'}</Button>
      {rows.length > 1 && <>
        <Select label="Move store" value={from} options={ordered.map(moveChoice)} onChange={id => { setFrom(id); setAfter('') }} />
        <Select label="Place after" value={after} options={[{ value: '', label: 'First stop' }, ...ordered.filter(row => key(row) !== from).map(moveChoice)]}
          onChange={setAfter} />
        <Button disabled={busy || (allMonths && ordered.some(row => !values(row).date || values(row).remove))} onClick={move}>Preview move</Button>
      </>}
    </div>
    {allMonths && <p className="thresholds">Moving between months renumbers both months. If the destination has no day, choose a date for any dated visit you move.</p>}
    {show && <Suspense fallback={<Pending />}>
      <p>Dashed lines show proposed stop order within {allMonths ? 'each month' : month(rows[0])}. They do not show driving directions.
        {' '}Removed, cancelled and skipped stops are excluded.</p>
      <GeographicMap title="Published PMT route" stores={visible.map(row => ({ ...row, id: row.schedule_item_id }))}
        routes={segments.filter(segment => segment.length > 1)} numberFor={row => values(row).sequence}
        describe={row => [values(row).date, 'Stop ' + values(row).sequence, row.city]} />
    </Suspense>}
    <Completions rows={rows} allMonths={allMonths} busy={busy} edited={!!Object.keys(edits).length} submit={submit}
      reset={() => { setReview(null); setConfirmed(false); setProblem('') }} />
    <p className="thresholds">Review changes before saving. Removing a stop leaves its store assignment intact. Reloading or switching plans, technicians or months discards pending edits.</p>
    {rows.some(row => row.month_only) && <p>Month-only visits have no booked day. Editing the month keeps that flexibility.</p>}
    <Grid id="id" columns={{ store: 'Store', date: 'Date or month', sequence: 'Stop', status: 'Status', notes: 'Notes', remove: 'Remove' }}
      rows={ordered.slice((page - 1) * 25, page * 25).map(row => {
        const item = values(row)
        const label = ' for store ' + row.store_number + (allMonths ? ' on ' + row.schedule_date : '')
        return { id: key(row), store: <><strong>{row.store_number}</strong> · {[row.city, row.state].filter(Boolean).join(', ')}</>,
          date: <input type={row.month_only ? 'month' : 'date'} aria-label={(row.month_only ? 'Published month' : 'Published date') + label}
            min={row.month_only ? plan.start.slice(0, 7) : plan.start} max={row.month_only ? plan.end.slice(0, 7) : plan.end}
            value={item.date} disabled={busy || item.remove} onChange={e => edit(row, { date: e.target.value })} />,
          sequence: <input type="number" min="1" style={{width: '5rem'}} aria-label={'Published stop' + label}
            value={item.sequence} disabled={busy || item.remove} onChange={e => edit(row, { sequence: Number(e.target.value) })} />,
          status: <select aria-label={'Published status' + label} value={item.status} disabled={busy || item.remove}
            onChange={e => edit(row, { status: e.target.value })}>{plan.statuses.map(value => <option key={value}>{value}</option>)}</select>,
          notes: <input aria-label={'Published notes' + label} value={item.notes} maxLength={8000} disabled={busy || item.remove}
            onChange={e => edit(row, { notes: e.target.value })} />,
          remove: <input type="checkbox" aria-label={'Remove scheduled stop' + label} checked={item.remove} disabled={busy}
            onChange={e => edit(row, { remove: e.target.checked })} /> }
      })} />
    {rows.length > 25 && <Pager page={page} setPage={setPage} total={rows.length} />}
    <div className="filterbar">
      <Button disabled={busy || !Object.keys(edits).length} icon={CalendarDays} onClick={() => submit(false)}>Review schedule changes</Button>
      <Button disabled={busy || !Object.keys(edits).length} onClick={() => stage({})}>Discard changes</Button>
    </div>
    {problem && <p role="alert">{problem}</p>}
    {review && <>
      <h3>Confirm changes to {plan.name}</h3>
      <Grid id="id" rows={review.rows} columns={{ store: 'Store', technician: 'PMT', before: 'Current', after: 'Proposed', notes: 'Notes' }} />
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />
        Confirm these edits and any listed removals. Save a read-only snapshot first.</label>
      <Button variant="primary" disabled={busy || !confirmed} onClick={() => submit(true)}>Save published changes</Button>
    </>}
  </>
}
