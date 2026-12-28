import { scheduleReports } from './ScheduleExports'
import { currentMonth } from './pmtVisitDate'
import React, { useMemo, useState } from 'react'
import { AlertTriangle, CalendarDays, ClipboardList, Download, Store } from 'lucide-react'
import { Button, Panel, SearchBox, Select, Stat } from './ui'
import { Grid, Pager } from './workflows'
import { Pending, post, useResource } from './live'

const periods = [1, 2, 3, 4, 5, 6, 9, 12]
const stopKey = row => row.backlog_id ? 'b' + row.backlog_id : row.schedule_item_id ? 's' + row.schedule_item_id : ''
const stats = { technician: 'PMT', assigned_stores: 'Assigned', unique_stores_scheduled: 'Scheduled',
  monthly_target: 'Monthly target', period_capacity: 'Capacity', assigned_stores_not_scheduled: 'Missing',
  scheduled_not_completed: 'Unfinished exceptions' }

function rotationPeople(review) {
  const people = new Map()
  const names = new Set(), repeated = new Set()
  for (const row of [...review.summary, ...review.gaps]) {
    if (row.employee_id == null || people.has(row.employee_id)) continue
    const name = row.technician || 'Unnamed technician'
    if (names.has(name)) repeated.add(name)
    names.add(name)
    people.set(row.employee_id, name)
  }
  const labels = new Map([...people].map(([id, name]) => [id, repeated.has(name) ? name + ' · PMT #' + id : name]))
  const display = row => ({ ...row, technician: labels.get(row.employee_id) || 'Unassigned' })
  const affected = new Set(review.gaps.map(row => row.employee_id).filter(id => id != null))
  return {
    summary: review.summary.map(display),
    gaps: review.gaps.map(display),
    options: [...affected].map(id => ({ value: String(id), label: labels.get(id) }))
      .sort((a, b) => a.label.localeCompare(b.label)),
  }
}

export default function PmtRotation({ workspace, endpoint, onExpired }) {
  const { data, error } = useResource('workspaces/' + workspace + '/pmt-manage', onExpired)
  return data ? <Rotation workspace={workspace} runs={data} endpoint={endpoint} onExpired={onExpired} /> : <Pending error={error} />
}

function Rotation({ workspace, runs, endpoint, onExpired }) {
  const [run, setRun] = useState(String(runs[0]?.id || ''))
  const [period, setPeriod] = useState(!runs.length)
  const [start, setStart] = useState(runs[0]?.cycle_start.slice(0, 7) || currentMonth())
  const [months, setMonths] = useState(periods.includes(runs[0]?.months) ? String(runs[0].months) : '6')
  const [review, setReview] = useState(null)
  const [employee, setEmployee] = useState('')
  const [page, setPage] = useState(1)
  const [backlogPage, setBacklogPage] = useState(1)
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  function filterBacklog(term, value) {
    setSearch(term); setStatus(value); setBacklogPage(1); setConfirmEdits(false)
  }
  const [confirm, setConfirm] = useState(false)
  const [confirmEdits, setConfirmEdits] = useState(false)
  const [edits, setEdits] = useState({})
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  function clear() {
    filterBacklog('', '')
    setReview(null); setEmployee(''); setPage(1); setBacklogPage(1); setConfirm(false)
    setConfirmEdits(false); setEdits({}); setError(''); setMessage('')
  }
  const query = period ? { start, months: Number(months) } : { run: Number(run) }
  async function send(action = '') {
    if (busy) return
    setBusy(true); setError(''); setMessage('')
    try {
      if (action) {
        const result = await post(endpoint + '/rotation-' + action, {
          ...query, signature: review.signature, confirm: action === 'edit' ? confirmEdits : confirm,
          ...(action === 'edit' ? { edits: Object.values(edits) } : {}),
        })
        clear()
        setMessage('Carryover saved · ' + result.created + ' created · ' + result.updated + ' updated.' +
          (result.retained ? ' Already open · ' + result.retained + ' retained.' : ''))
      } else clear()
      setReview(await post(endpoint + '/rotation', query))
    } catch (problem) {
      if (problem.status === 401) onExpired()
      else setError(problem.message)
    } finally { setBusy(false) }
  }
  async function download(action) {
    setBusy(true); setError('')
    try {
      const response = await fetch('/api/' + endpoint + '/rotation-' + action, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...query, signature: review.signature }),
      })
      if (response.status === 401) { onExpired(); return }
      if (!response.ok) throw Error((await response.json()).error || 'Unable to export this review.')
      const link = document.createElement('a')
      link.href = URL.createObjectURL(await response.blob())
      link.download = action === 'backlog' ? 'pmt_carryover_not_scheduled.xlsx' :
        period ? 'pmt_rotation_gaps.xlsx' : 'pmt_stores_missing_from_run_' + run + '.xlsx'
      link.click()
      setTimeout(() => URL.revokeObjectURL(link.href), 1000)
    } catch (error) { setError(error.message) } finally { setBusy(false) }
  }
  function edit(row, fields) {
    const key = stopKey(row)
    const initial = { kind: row.backlog_id ? 'backlog' : 'stop', id: row.backlog_id || row.schedule_item_id,
      status: row.status, reason: row.reason || '', notes: row.notes || '' }
    const next = { ...initial, ...edits[key], ...fields }
    const changes = { ...edits, [key]: next }
    if (Object.keys(initial).every(name => initial[name] === next[name])) delete changes[key]
    setEdits(changes); setConfirmEdits(false); setConfirm(false)
  }
  const changes = Object.keys(edits).length
  const { gaps, summary, options } = useMemo(() => review ? rotationPeople(review) : { gaps: [] }, [review])
  const backlog = review?.backlog || []
  const missing = period ? gaps.filter(row => row.source === 'Missing From Selected Period').length : gaps.length
  const filtered = employee ? gaps.filter(row => String(row.employee_id) === employee) : gaps
  const count = statuses => backlog.filter(row => statuses.includes(row.status)).length
  const matches = useMemo(() => {
    const term = search.trim().toLowerCase()
    const fields = /^\d+$/.test(term) ? ['store_number'] : ['technician', 'store_number', 'city', 'source', 'reason', 'notes']
    return backlog.filter(row => (!status || status === row.status) && (!term ||
      fields.some(key => String(row[key] ?? '').toLowerCase().includes(term))))
  }, [backlog, search, status])
  const visible = matches.slice((backlogPage - 1) * 25, backlogPage * 25)
  const hiddenChanges = changes - visible.filter(row => edits[stopKey(row)]).length
  const reports = scheduleReports(workspace, 'rotation', { ...query, employee, search, status, version: review?.signature },
    null, !!review && !busy && !changes)
  return <Panel title="Rotation gaps and carryover" action={reports.action('summary')} subtitle="Check assigned stores against the dates of a published plan or choose a period. Schedule exceptions appear separately in the custom period review.">
    <div className="tabs">
      <Button disabled={busy || !runs.length || !!changes} className={!period ? 'selected' : ''} onClick={() => { clear(); setPeriod(false) }}>Published period</Button>
      <Button disabled={busy || !!changes} className={period ? 'selected' : ''} onClick={() => { clear(); setPeriod(true) }}>Custom period</Button>
    </div>
    <div className="filterbar">
      {period ? <>
        <label className="select-control">Schedule period starts<input type="month" value={start} disabled={busy || !!changes}
          onChange={e => { clear(); setStart(e.target.value) }} /></label>
        <Select label="Months to check" value={months} options={periods.map(String)} onChange={v => { clear(); setMonths(v) }} disabled={busy || !!changes} />
      </> : <Select label="Check published run" value={run} disabled={busy || !!changes} onChange={v => { clear(); setRun(v) }}
        options={runs.map(r => ({ value: String(r.id), label: '#' + r.id + ' · ' + r.run_name + ' · ' + r.cycle_start + ' – ' + r.cycle_end }))} />}
      <Button variant="primary" disabled={busy || !!changes || (period && !start)} onClick={() => send()}>Check rotation gaps</Button>
    </div>
    {busy && <p role="status">Checking rotation records…</p>}
    {message && <p role="status">{message}</p>}
    {error && <p role="alert">{error}</p>}
    {review && <>
      <h3>{review.name}</h3>
      <div className="stats-grid">
        <Stat label="Missing assigned stores" value={missing} icon={Store} tone="orange" />
        <Stat label="Affected technicians" value={options.length} icon={CalendarDays} tone="blue" />
        {period && <Stat label="Total PMT rotation gaps" value={gaps.length} icon={ClipboardList} tone="mint" />}
        {period && <Stat label="Scheduled exceptions" value={gaps.length - missing} icon={AlertTriangle} tone="red" />}
      </div>
      {!!summary.length && <Grid rows={summary} columns={stats} id="employee_id" />}
      {!gaps.length ? <p>No missing stores{period ? ' or scheduled exceptions' : ''} in this period.</p> : <>
        <div className="filterbar">
          {reports.action('gaps')}
          <Select label="Gap detail technician" options={[{ value: '', label: 'All PMTs' }, ...options]} value={employee}
            onChange={v => { setEmployee(v); setPage(1); setConfirm(false) }} />
          <Button icon={Download} disabled={busy} onClick={() => download('export')}>Export all gaps</Button>
        </div>
        <Grid rows={filtered.slice((page - 1) * 25, page * 25)} columns={{ technician: 'PMT', store_number: 'Store',
          city: 'City', state: 'State', ...(period ? { source: 'Gap type' } : {}), status: 'Status', reason: 'Reason' }} />
        {filtered.length > 25 && <Pager page={page} setPage={setPage} total={filtered.length} />}
        <p>Showing {filtered.length} of {gaps.length} gaps. Save rotation gaps and Export all gaps include all technicians. Section downloads use your technician filter.
          Open records keep their status and notes. Cancelled stops enter carryover as Not Completed.</p>
        <label className="checkbox-row"><input type="checkbox" checked={confirm} disabled={busy || !!changes}
          onChange={e => setConfirm(e.target.checked)} /> Save all {gaps.length} gaps to carryover</label>
        <Button disabled={!confirm || busy || !!changes} onClick={() => send('save')}>Save rotation gaps</Button>
      </>}
      <div className="filterbar"><h3>Open backlog and scheduled exceptions</h3>{reports.action('backlog')}</div>
      <p>Includes workspace records{period ? ' and live gaps from this period' : ''}. Live missing stores need to be saved before editing.</p>
      <div className="stats-grid">
        <Stat label="Open records" value={backlog.length} icon={ClipboardList} tone="blue" />
        <Stat label="Not scheduled" value={count(['Not Scheduled'])} icon={Store} tone="orange" />
        <Stat label="Carryover or missed" value={count(['Carryover', 'Not Completed', 'Needs Rescheduled', 'Rescheduled', 'Rain Delay', 'Skipped'])} icon={CalendarDays} tone="yellow" />
        <Stat label="Overdue" value={count(['Overdue'])} icon={AlertTriangle} tone="red" />
      </div>
      <div className="filterbar">
        <SearchBox placeholder="Find backlog store, PMT or notes…" value={search} onChange={value => filterBacklog(value, status)} />
        <Select label="Backlog status" value={status} onChange={value => filterBacklog(search, value)}
          options={[{ value: '', label: 'All statuses' }, ...[...new Set(backlog.map(row => row.status).filter(Boolean))].sort()]} />
        <Button disabled={!status && !search} onClick={() => filterBacklog('', '')}>Reset backlog filters</Button>
      </div>
      {(status || search) && <p>{matches.length} of {backlog.length} saved and proposed rows match. Filters use saved values. Totals and Export carryover include all rows. Section downloads use these filters.</p>}
      <Grid rows={visible.map(row => {
        const key = stopKey(row), value = edits[key] || row
        const suffix = ' for ' + row.store_number + ' · ' + row.source
        return { ...row,
          status: key ? <select aria-label={'Status' + suffix} disabled={busy} value={value.status} onChange={e => edit(row, { status: e.target.value })}>
            {[...new Set([row.status, ...review.statuses])].map(option => <option key={option}>{option}</option>)}</select> : row.status,
          reason: key ? <input aria-label={'Reason' + suffix} disabled={busy} value={value.reason || ''} maxLength={row.backlog_id ? 240 : 8000}
            onChange={e => edit(row, { reason: e.target.value })} /> : row.reason,
          notes: row.backlog_id ? <input aria-label={'Notes' + suffix} disabled={busy} value={value.notes || ''} maxLength={8000}
            onChange={e => edit(row, { notes: e.target.value })} /> : row.notes,
        }
      })} columns={{ technician: 'PMT', store_number: 'Store', city: 'City', source: 'Source', status: 'Status', reason: 'Reason',
        cycles_missed: 'Cycles missed', priority_score: 'Priority', last_scheduled_month: 'Last scheduled', last_completed_date: 'Last completed', notes: 'Notes' }} />
      {matches.length > 25 && <Pager page={backlogPage} setPage={value => { setBacklogPage(value); setConfirmEdits(false) }} total={matches.length} allowJump />}
      {hiddenChanges > 0 && <p role="status">{hiddenChanges} pending {hiddenChanges === 1 ? 'change' : 'changes'} outside this page will also be saved.</p>}
      <div className="filterbar">
        <Button icon={Download} disabled={busy || !backlog.length} onClick={() => download('backlog')}>Export carryover</Button>
        {!!changes && <>
          <label className="checkbox-row"><input type="checkbox" checked={confirmEdits} disabled={busy}
            onChange={e => setConfirmEdits(e.target.checked)} /> Confirm {changes} carryover changes</label>
          <Button disabled={!confirmEdits || busy} onClick={() => send('edit')}>Save carryover changes</Button>
          <Button disabled={busy} onClick={() => { setEdits({}); setConfirmEdits(false) }}>Discard carryover edits</Button>
        </>}
      </div>
    </>}
    {reports.center}
  </Panel>
}
