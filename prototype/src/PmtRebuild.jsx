import { rebuildDates, visitDate } from './pmtVisitDate'
import React, { lazy, Suspense, useState } from 'react'
import { AlertTriangle, CheckCircle, ClipboardList, MapPin, Store, Users } from 'lucide-react'
import { Button, Panel, Select, Stat } from './ui'
import { Pending, post } from './live'
import { Grid } from './workflows'

const GeographicMap = lazy(() => import('./GeographicMap'))
const describe = row => [row.date, 'Stop ' + row.position, row.action]

export default function PmtRebuild({ plan, initial, path, onSaved, onExpired, active, review, setReview }) {
  const people = new Map(plan.people.map(row => [String(row.employee_id), row.technician_name]))
  for (const row of plan.rows) if (row.employee_id != null) people.set(String(row.employee_id), row.technician)
  const first = plan.start.slice(0, 7), last = plan.end.slice(0, 7)
  const today = new Date()
  const month = today.getFullYear() + '-' + String(today.getMonth() + 1).padStart(2, '0')
  const employee = people.has(String(initial)) ? Number(initial) : ''
  const capacityFor = id => Math.min(plan.published_targets?.[id] || plan.target || 10, 50)
  const [form, setForm] = useState({
    employee, capacity: capacityFor(employee),
    start: month >= first && month <= last ? month : first,
    reason: 'Repair PMT schedule from current Areas and Maps assignments.',
  })
  React.useEffect(() => {
    if (!active) { setConfirmed(false); setShow(false) }
  }, [active])
  const [show, setShow] = useState(false)
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const mounted = React.useRef(false)
  React.useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  const [error, setError] = useState('')
  const counts = review?.counts
  function change(values) {
    if (busy) return
    setForm(current => ({ ...current, ...values }))
    setReview(null); setConfirmed(false); setError(''); setShow(false)
  }
  async function request(save) {
    if (!people.has(String(form.employee))) return
    setError(''); setBusy(true)
    try {
      const result = await post(path + (save ? '/apply-rebuild' : '/preview-rebuild'), {
        ...form, version: plan.version, ...(save ? { confirm: confirmed, signature: review.signature } : {}),
      })
      if (save) onSaved({ ...result, action: 'rebuild' })
      else if (mounted.current) { setReview(result); setConfirmed(false) }
    } catch (failure) {
      setReview(null); setConfirmed(false)
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally { setBusy(false) }
  }
  return <Panel title="Rebuild from current assignments"
    subtitle="Rebuild from the selected month through June or December, or the plan end if earlier. Other release cycles and completed visits stay unchanged.">
    <div className="filterbar">
      <Select label="Rebuild technician" value={String(form.employee)} disabled={busy}
        options={[...(!form.employee ? [{ value: '', label: 'Choose a technician' }] : []),
          ...Array.from(people, ([value, label]) => ({ value, label }))]} onChange={value => change({
          employee: Number(value), capacity: capacityFor(value) })} />
      <label className="select-control">Rebuild from<input type="month" disabled={busy} min={first} max={last}
        value={form.start} onChange={e => change({ start: e.target.value })} /></label>
      <label className="select-control">Rebuild monthly target<input type="number" disabled={busy} min={1} max={50}
        value={form.capacity} onChange={e => change({ capacity: Number(e.target.value) })} /></label>
    </div>
    <label className="select-control">Reason for rebuilding<textarea aria-label="Reason for rebuilding" value={form.reason} disabled={busy}
      maxLength={1000} onChange={e => change({ reason: e.target.value })} /></label>
    {!form.employee && <p role="status">The selected technician has no eligible assignments or saved stops in this plan.</p>}
    <Button variant="primary" disabled={busy || !form.employee || !form.reason.trim() || !form.start} onClick={() => request(false)}>
      {busy ? 'Working…' : 'Preview rebuild'}
    </Button>
    {error && <p role="alert">{error}</p>}
    {review && <>
      <h3>{review.first} through {review.last} · {people.get(String(form.employee))}</h3>
      <div className="stats-grid">
        <Stat label="Assigned" value={counts.assigned_count} icon={Store} tone="teal" />
        <Stat label="Active and assigned" value={counts.active_count} icon={ClipboardList} tone="blue" />
        <Stat label="Completed" value={counts.completed_count} icon={CheckCircle} tone="green" />
        <Stat label="Missing from route" value={counts.assigned_not_scheduled_count} icon={AlertTriangle} tone="orange" />
        <Stat label="No longer assigned" value={counts.scheduled_no_longer_assigned_count} icon={Store} tone="orange" />
        <Stat label="Scheduled elsewhere" value={counts.assigned_scheduled_elsewhere_count} icon={Users} tone="blue" />
      </div>
      {!!counts.completed_elsewhere_count && <p>
        {counts.completed_elsewhere_count} assigned {counts.completed_elsewhere_count === 1 ? 'store was' : 'stores were'} completed
        by another PMT earlier in this cycle. Those visits stay with the original technician.
      </p>}
      <h3>Proposed · {review.rows.length} scheduled · {review.overflow.length} to backlog</h3>
      <Button disabled={busy} onClick={() => change({})}>Discard rebuild preview</Button>
      {!!review.rows.length && <>
        <Button icon={MapPin} onClick={() => setShow(!show)}>{show ? 'Hide rebuilt route' : 'Show rebuilt route'}</Button>
        {show && <Suspense fallback={<Pending />}><GeographicMap title="Rebuilt PMT stop order" describe={describe} numberFor={row => row.position}
          stores={review.rows.map(row => ({ ...rebuildDates(row), id: row.store_id, store_number: row.store }))}
          routes={[review.rows.map(row => [row.longitude, row.latitude])]} /></Suspense>}
        <Grid id="store_id" rows={review.rows.map(rebuildDates)} columns={{ store: 'Store', action: 'Action', previous: 'Current PMT',
          was: 'Current date', date: 'Proposed date', position: 'Stop' }} />
      </>}
      {!!review.removed.length && <>
        <h3>{review.removed.length} active stops leaving the schedule</h3>
        <Grid id="schedule_item_id" rows={review.removed.map(row => ({ ...row, schedule_date: visitDate(row) }))} columns={{ store_number: 'Store', technician: 'Current PMT',
          schedule_date: 'Date', status: 'Current status' }} />
      </>}
      {!!review.overflow.length && <>
        <h3>Backlog · missing coordinates or over capacity</h3>
        <Grid id="store_id" rows={review.overflow} columns={{ store_number: 'Store', store_city: 'City', store_state: 'State' }} />
      </>}
      {review.conflicts.length ? <div role="alert">
        <h3>Resolve overlapping work before applying</h3>
        {review.conflicts.map((message, i) => <p key={i}>{message}</p>)}
      </div> : <>
        <label className="checkbox-row"><input type="checkbox" checked={confirmed} disabled={busy}
          onChange={e => setConfirmed(e.target.checked)} />Confirm route changes, removals and overflow</label>
        <Button variant="primary" disabled={!confirmed || busy} onClick={() => request(true)}>Apply rebuilt schedule</Button>
      </>}
    </>}
  </Panel>
}
