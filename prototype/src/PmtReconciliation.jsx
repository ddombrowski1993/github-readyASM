import React, { useState } from 'react'
import { CalendarDays, ClipboardList, Download, Shield } from 'lucide-react'
import { Button, Panel, Select, Stat } from './ui'
import { Pending, post, useResource } from './live'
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
  const [reason, setReason] = useState('')
  const [target, setTarget] = useState(10)
  const [selection, setSelection] = useState([])
  const [comparison, setComparison] = useState(null)
  const [busy, setBusy] = useState(false)
  const [exportError, setExportError] = useState('')
  const [allDates, setAllDates] = useState(false)
  const params = new URLSearchParams({ date, run, 'all-dates': allDates })
  const endpoint = 'workspaces/' + workspace + '/pmt-reconciliation?' + params
  const { data, error } = useResource(endpoint, onExpired, true)

  function resetComparison() {
    setSelection([])
    setComparison(null)
    setExportError('')
  }

  async function compare() {
    setBusy(true)
    setExportError('')
    try {
      setComparison(await post('workspaces/' + workspace + '/pmt-reconciliation/compare?' + params, {
        stops: selection, target: Number(target),
      }))
    } catch (problem) {
      if (problem.status === 401) onExpired()
      else setExportError(problem.message)
    } finally { setBusy(false) }
  }

  async function download() {
    setBusy(true)
    setExportError('')
    try {
      const response = await fetch('/api/' + endpoint, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reason }),
      })
      if (response.status === 401) { onExpired(); return }
      if (!response.ok) {
        const body = await response.json().catch(() => ({}))
        throw new Error(body.error || 'Could not export the reconciliation report.')
      }
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url
      link.download = 'pmt-reconciliation.xlsx'
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (problem) {
      setExportError(problem.message)
    } finally { setBusy(false) }
  }
  return <>
    <Panel title="Review schedule discrepancies" subtitle="Compare saved PMT stops with current store assignments and identify work that needs attention.">
      <div className="filterbar">
        <label className="select-control">Effective date <input type="date" value={date}
          onChange={event => {
            if (event.target.value) { setDate(event.target.value); resetComparison() }
          }} /></label>
        <Select label="Published schedule" value={run} onChange={value => { setRun(value); resetComparison() }}
          options={[{ value: '', label: 'All saved schedules' }, ...(data?.runs ?? []).map(row => ({
            value: String(row.id), label: '#' + row.id + ' · ' + row.run_name,
          }))]} />
        <label className="checkbox-row"><input type="checkbox" checked={allDates}
          onChange={event => { setAllDates(event.target.checked); resetComparison() }} /> Scan all dates</label>
      </div>
    </Panel>
    {error || !data ? <Pending error={error} /> : <>
      <Panel title="Reconciliation workbook" subtitle="Download conflicts, schedule gaps, affected technicians, and the original color legend.">
        <div className="filterbar">
          <label className="select-control">Report reason <input maxLength={250} value={reason}
            onChange={event => setReason(event.target.value)} /></label>
          <Button icon={Download} onClick={download} disabled={busy}>Download reconciliation workbook</Button>
        </div>
        {exportError && <p role="alert">{exportError}</p>}
      </Panel>
      <div className="stats-grid">
        <Stat label="Schedule conflicts" value={data.conflicts.length} icon={ClipboardList} tone="orange" />
        <Stat label="Assigned stores missing a schedule" value={data.assigned_not_scheduled.length} icon={CalendarDays} tone="blue" />
        <Stat label="Protected technicians" value={data.protected.length} icon={Shield} tone="green" />
      </div>
      <Panel title="Schedule conflicts">
        <Grid rows={data.conflicts.map(row => ({ ...row, schedule_date: row.schedule_date?.slice(0, 10) }))}
          id="schedule_item_id" columns={conflictColumns} action={row => row.assigned_employee_id &&
            row.assigned_employee_id !== row.scheduled_employee_id ? <input type="checkbox"
              aria-label={'Compare reassignment for store ' + row.store_number} checked={selection.includes(row.schedule_item_id)}
              onChange={event => {
                setSelection(event.target.checked ? [...selection, row.schedule_item_id] : selection.filter(id => id !== row.schedule_item_id))
                setComparison(null)
              }} /> : null} />
        <div className="filterbar">
          <label className="select-control">Monthly target <input type="number" min={1} max={60} value={target}
            onChange={event => { setTarget(event.target.value); setComparison(null) }} /></label>
          <Button onClick={compare} disabled={busy || !selection.length}>Preview selected changes</Button>
        </div>
        {comparison && <Panel title="Proposed schedule changes">
          <Grid rows={comparison.compare.map(row => ({
            ...row, old_schedule_date: row.old_schedule_date?.slice(0, 10), new_schedule_date: row.new_schedule_date?.slice(0, 10),
          }))} columns={{ store_number: 'Store', change_status: 'Change', old_technician: 'Current technician',
            new_technician: 'Proposed technician', old_schedule_date: 'Current date', new_schedule_date: 'Proposed date',
            old_sequence_number: 'Current stop', new_sequence_number: 'Proposed stop' }} />
        </Panel>}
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
