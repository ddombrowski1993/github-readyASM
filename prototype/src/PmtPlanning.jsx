import React, { lazy, Suspense, useState } from 'react'
import { CalendarDays, MapPin } from 'lucide-react'
import { Grid } from './workflows'
import { Pending, post, useResource } from './live'
import { Button, Panel, Select } from './ui'

const GeographicMap = lazy(() => import('./GeographicMap'))
const publications = {
  'new-cycle': {
    label: 'Start a New Cycle', review: 'Review new cycle', save: 'Publish new cycle',
    description: 'Check all assignments and monthly targets. Preserve completed work and snapshot schedules before archiving unfinished overlaps.',
    confirm: 'Confirm publishing this cycle and archiving reviewed unfinished overlaps',
  },
  'add-missing': {
    label: 'Add Missing Stops', review: 'Review missing stops', save: 'Add missing stops',
    description: 'Add only missing technician, store and month combinations. Existing stops stay in place.',
    confirm: 'Confirm adding only the missing stops',
  },
  'replace-unfinished': {
    label: 'Replace Unfinished Stops', review: 'Review replacement', save: 'Replace unfinished stops',
    description: 'Snapshot earlier runs and supersede all unfinished stops for the draft technicians in this period, including stores omitted from the draft. Completed stops stay in place.',
    confirm: 'Confirm replacing all listed unfinished stops for these technicians',
  },
}
const currentMonth = () => new Date().toISOString().slice(0, 7)
const upcomingMonth = () => {
  const now = new Date()
  return new Date(Date.UTC(now.getFullYear(), now.getMonth() + 1, 1)).toISOString().slice(0, 7)
}

export default function PmtPlanning({ workspace, navigate, onExpired }) {
  const endpoint = 'workspaces/' + workspace + '/pmt-planning'
  const [revision, setRevision] = useState(0)
  const { data, error } = useResource(endpoint + '?rev=' + revision, onExpired, true)
  return <><h1>PMT Monthly Scheduler</h1>
    <Panel title="Planning workspace" subtitle="Generate a draft or review a carryover-priority route using current PMT assignments."
      action={<><Button onClick={() => navigate('Carryover & Backlog')}>Carryover &amp; Backlog</Button>
        <Button onClick={() => navigate('Published schedules')}>Published schedules</Button></>} />
    {error && data && <p role="alert">{error}</p>}
    {!data ? <Pending error={error} /> : data.technicians.length ? <>
      <DraftBuilder data={data} endpoint={endpoint} onExpired={onExpired} refresh={() => setRevision(value => value + 1)} />
      <PriorityRoute data={data} endpoint={endpoint} onExpired={onExpired} />
    </> : <Panel title="Technician assignments"><p>No active PMT assignments are available in this workspace.</p></Panel>}
  </>
}

function DraftBuilder({ data, endpoint, onExpired, refresh }) {
  const [start, setStart] = useState(currentMonth)
  const [end, setEnd] = useState(currentMonth)
  const [mode, setMode] = useState(data.modes[0])
  const [direction, setDirection] = useState(data.directions[0])
  const [directions, setDirections] = useState({})
  const [publication, setPublication] = useState('new-cycle')
  const choice = publications[publication]
  const [target, setTarget] = useState(10)
  const [useSaved, setUseSaved] = useState(false)
  const [disabled, setDisabled] = useState([])
  const [stores, setStores] = useState({})
  const [overrides, setOverrides] = useState({})
  const [options, setOptions] = useState({ avoid_weekends: true, avoid_holidays: true, avoid_pto: true })
  const [draft, setDraft] = useState(null)
  const [review, setReview] = useState(null)
  const [edits, setEdits] = useState([])
  const [editorOpen, setEditorOpen] = useState(false)
  const [runName, setRunName] = useState('')
  const [publishConfirmed, setPublishConfirmed] = useState(false)
  const effectiveName = runName || ('PMT · ' + start + (end !== start ? ' to ' + end : ''))
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [notice, setNotice] = useState('')
  const [confirm, setConfirm] = useState(false)
  const selected = data.technicians.filter(row => !disabled.includes(row.id))
  const activeTarget = row => overrides[row.id] == null ? (useSaved ? row.saved_target : Number(target)) : Number(overrides[row.id])
  function invalidate() { setDraft(null); setEdits([]); setEditorOpen(false); setReview(null); setPublishConfirmed(false); setConfirm(false); setNotice(''); setProblem('') }
  function draftParameters() {
    return {
      start, end, mode, direction, default_target: Number(target), use_saved: useSaved, ...options,
      technicians: selected.map(row => ({
        id: row.id, direction: directions[row.id] || direction,
        ...(overrides[row.id] == null ? {} : { target: Number(overrides[row.id]) }),
        ...(stores[row.id] ? { stores: stores[row.id] } : {}),
      })),
    }
  }
  async function submit(event) {
    event.preventDefault()
    invalidate()
    setBusy(true)
    try {
      setDraft(await post(endpoint + '/draft', draftParameters()))
    } catch (error) {
      if (error.status === 401) onExpired()
      else setProblem(error.message)
    } finally { setBusy(false) }
  }
  async function publish(save) {
    setBusy(true); setProblem(''); setNotice('')
    try {
      const result = await post(endpoint + (save ? '/publish-' + publication : '/publish-review'), {
        ...draftParameters(), edits, publication, name: effectiveName,
        ...(save ? { confirm: publishConfirmed, signature: review.signature } : {}),
      })
      if (save) {
        invalidate()
        setNotice('Published PMT run #' + result.run_id + ' · ' + result.created + ' created · ' + result.skipped +
          ' duplicates skipped · ' + result.archived + ' archived · ' + result.completed_kept + ' completed stops preserved from the cycle.')
      } else {
        if (JSON.stringify(result.draft) !== JSON.stringify(draft.draft)
          || JSON.stringify(result.unscheduled) !== JSON.stringify(draft.unscheduled)) {
          throw new Error('The proposed route changed. Generate a fresh draft and review the stops again.')
        }
        setReview(result)
        setPublishConfirmed(false)
      }
    } catch (error) {
      setReview(null)
      setPublishConfirmed(false)
      if (error.status === 401) onExpired()
      else setProblem(error.message)
    } finally { setBusy(false) }
  }
  async function applyEdits(changes) {
    setBusy(true); setProblem(''); setReview(null); setPublishConfirmed(false)
    try {
      const updated = await post(endpoint + '/draft', { ...draftParameters(), edits: changes })
      setDraft(updated)
      setEdits(changes)
      setEditorOpen(false)
      setNotice('Draft dates and stop order updated.')
    } catch (error) {
      if (error.status === 401) onExpired()
      else setProblem(error.message)
    } finally { setBusy(false) }
  }
  async function downloadDraft(format) {
    setBusy(true); setProblem('')
    try {
      const response = await fetch('/api/' + endpoint + '/draft-' + format, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...draftParameters(), edits }),
      })
      if (response.status === 401) { onExpired(); return }
      if (!response.ok) {
        const body = await response.json().catch(() => ({}))
        throw new Error(body.error || 'Could not export the draft.')
      }
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url
      link.download = 'pmt-draft.' + format
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (error) {
      setProblem(error.message)
    } finally { setBusy(false) }
  }
  async function saveTargets() {
    setBusy(true); setProblem(''); setNotice('')
    try {
      const result = await post(endpoint + '/targets', {
        confirm, targets: selected.map(row => ({ id: row.id, version: row.version, target: activeTarget(row) })),
      })
      refresh()
      setConfirm(false)
      setNotice(result.saved + ' monthly targets saved to employee profiles.')
    } catch (error) {
      if (error.status === 401) onExpired()
      else setProblem(error.message)
    } finally { setBusy(false) }
  }
  return <Panel title="Build draft" subtitle="Choose the cycle, release stores, and review the generated stops and overflow.">
    <form onSubmit={submit}>
      <div className="inline-edit">
        <label>Start month<input type="month" value={start} required onChange={event => { setStart(event.target.value); invalidate() }} /></label>
        <label>End month<input type="month" value={end} required onChange={event => { setEnd(event.target.value); invalidate() }} /></label>
        <label>Default monthly target<input type="number" min="1" max="60" value={target} required
          onChange={event => { setTarget(event.target.value); invalidate() }} /></label>
        <Select label="Default route direction" value={direction} options={data.directions} onChange={value => { setDirection(value); invalidate() }} />
        <Select label="Schedule mode" value={mode} options={data.modes} onChange={value => { setMode(value); invalidate() }} />
      </div>
      <div className="inline-edit">
        <label className="checkbox-row"><input type="checkbox" checked={useSaved}
          onChange={event => { setUseSaved(event.target.checked); invalidate() }} />Use saved technician targets</label>
        {Object.entries({ avoid_weekends: 'Avoid weekends', avoid_holidays: 'Avoid holidays', avoid_pto: 'Avoid PTO / call-off' }).map(([key, label]) =>
          <label className="checkbox-row" key={key}><input type="checkbox" checked={options[key]}
            onChange={event => { setOptions({ ...options, [key]: event.target.checked }); invalidate() }} />{label}</label>)}
      </div>
      <div className="planning-technicians">
      {data.technicians.map(row => <details key={row.id} className="help-section">
        <summary>{row.name} · {(stores[row.id] ?? row.stores).length} released · {activeTarget(row)} stores/month · {directions[row.id] || direction}</summary>
        <div className="inline-edit">
          <label className="checkbox-row"><input type="checkbox" checked={!disabled.includes(row.id)}
            onChange={event => { setDisabled(event.target.checked ? disabled.filter(id => id !== row.id) : [...disabled, row.id]); invalidate() }} />
            Include {row.name}</label>
          <Select label={'Route for ' + row.name} value={directions[row.id] || ''}
            options={[{ value: '', label: 'Use default · ' + direction }, ...data.directions]}
            onChange={value => { setDirections({ ...directions, [row.id]: value }); invalidate() }} />
          <label>Monthly override<input type="number" min="1" max="60" value={overrides[row.id] ?? ''}
            onChange={event => { setOverrides({ ...overrides, [row.id]: event.target.value || null }); invalidate() }} /></label>
          <Button type="button" onClick={() => { setStores({ ...stores, [row.id]: undefined }); invalidate() }}>Release all assigned stores</Button>
        </div>
        <div className="planning-store-list">{row.stores.map(store => <label key={store.store_id}>
          <input type="checkbox" checked={!stores[row.id] || stores[row.id].includes(store.store_id)} onChange={event => {
            const ids = stores[row.id] ?? row.stores.map(item => item.store_id)
            setStores({ ...stores, [row.id]: event.target.checked ? [...ids, store.store_id] : ids.filter(id => id !== store.store_id) })
            invalidate()
          }} /> {store.store_number} · {store.store_city}
        </label>)}</div>
      </details>)}
      </div>
      <div className="inline-edit">
        <Button type="submit" variant="primary" icon={CalendarDays} disabled={busy || !selected.length}>Generate draft</Button>
        <label className="checkbox-row"><input type="checkbox" checked={confirm} onChange={event => setConfirm(event.target.checked)} />Confirm saving targets to employee profiles</label>
        <Button type="button" disabled={busy || !selected.length || !confirm} onClick={saveTargets}>Save monthly targets</Button>
      </div>
    </form>
    {problem && <p role="alert">{problem}</p>}
    {notice && <p role="status">{notice}</p>}
    {draft && <>
      <p className="thresholds">Draft preview · {draft.draft.length} stops proposed · {draft.unscheduled.length} unscheduled</p>
      <Grid id="employee_id" rows={draft.targets} columns={{ technician_name: 'Technician', assigned_stores: 'Released',
        monthly_target: 'Monthly target', total_cycle_capacity: 'Cycle capacity', leftover_stores: 'Over capacity' }} />
      {!!draft.routes.length && <>
        <h3>Route comparison</h3>
        <p className="thresholds">Estimated straight-line miles between stores, including links between months. Home travel is excluded. A single stop has no mileage to compare.</p>
        <Grid id="employee_id" rows={draft.routes} columns={{ technician: 'Technician', direction: 'Route choice',
          stops: 'Stops', miles: 'Draft miles', recommended: 'Recommended route miles' }} />
      </>}
      <SchedulePreview rows={draft.draft} dateField="schedule_date" orderField="sequence_number" technicianField="technician" />
      {!!draft.unscheduled.length && <Grid id="store_id" rows={draft.unscheduled} columns={{
        Technician: 'Technician', 'Store Number': 'Store', Reason: 'Unscheduled reason',
      }} />}
      {!!draft.draft.length && <Button disabled={busy} onClick={() => { setEditorOpen(!editorOpen); setReview(null); setPublishConfirmed(false) }}>
        {editorOpen ? 'Close draft editor' : 'Edit draft dates and stop order'}
      </Button>}
      {!!draft.draft.length && !editorOpen && <div className="download-row">
        <Button disabled={busy} onClick={() => downloadDraft('xlsx')}>Draft route workbook</Button>
        <Button disabled={busy} onClick={() => downloadDraft('pdf')}>Draft route report PDF</Button>
      </div>}
      {editorOpen && <DraftEditor rows={draft.draft} busy={busy} apply={applyEdits} />}
      {!!draft.draft.length && !editorOpen && <><div className="inline-edit">
        <label>Schedule name <input disabled={busy} maxLength={220} value={effectiveName} onChange={event => {
          setRunName(event.target.value); setReview(null); setPublishConfirmed(false)
        }} /></label>
        <Select label="How do you want to publish?" disabled={busy} value={publication}
          options={Object.entries(publications).map(([value, item]) => ({ value, label: item.label }))}
          onChange={value => { setPublication(value); setReview(null); setPublishConfirmed(false); setProblem('') }} />
        <Button onClick={() => publish(false)} disabled={busy}>{choice.review}</Button>
      </div><p className="thresholds">{choice.description}</p></>}
      {review && <Panel title={choice.review} subtitle={effectiveName + ' · ' + start + ' to ' + end}>
        {!!review.coverage.length && <Grid id="employee_id" columns={{ technician: 'Technician', assigned_stores: 'Assigned stores', draft_stops: 'Draft stops' }} rows={review.coverage} />}
        {!!review.issues.length && <Grid columns={{ technician: 'Technician', store_number: 'Store', problem: 'Fix before publishing' }} rows={review.issues} />}
        {!!review.overlaps.length && <Grid id="item_id" columns={{ saved_schedule: 'Saved schedule', run_id: 'Run ID', store_number: 'Store',
          technician: 'Technician', schedule_date: 'Scheduled date', status: 'Current status', action: 'On publish' }}
          rows={review.overlaps.map(row => ({ ...row, schedule_date: row.schedule_date.slice(0, 10) }))} />}
        {review.blocked && <p role="alert">{review.blocked}</p>}
        {!review.blocked && !review.issues.length && <>
          <label className="checkbox-row"><input type="checkbox" checked={publishConfirmed} onChange={event => setPublishConfirmed(event.target.checked)} />
            {choice.confirm}</label>
          <Button variant="primary" disabled={busy || !publishConfirmed} onClick={() => publish(true)}>{choice.save}</Button>
        </>}
      </Panel>}
    </>}
  </Panel>
}

function DraftEditor({ rows, busy, apply }) {
  const [changes, setChanges] = useState(() => rows.map(row => ({
    employee_id: row.employee_id, store_id: row.store_id,
    schedule_date: row.schedule_date.slice(0, 10), sequence_number: row.sequence_number,
  })))

  function update(index, field, value) {
    setChanges(current => current.map((row, position) => index === position ? { ...row, [field]: value } : row))
  }

  return <form onSubmit={event => { event.preventDefault(); apply(changes) }}>
    <Grid columns={{ technician: 'Technician', store: 'Store', month: 'Planned month', date: 'Scheduled date', position: 'Stop order' }}
      rows={rows.map((row, index) => ({
        technician: row.technician,
        store: row.store_number,
        month: row.month,
        date: <input required type="date" aria-label={'Date for store ' + row.store_number} value={changes[index].schedule_date}
          onChange={event => update(index, 'schedule_date', event.target.value)} />,
        position: <input required type="number" min="1" aria-label={'Stop order for store ' + row.store_number} value={changes[index].sequence_number}
          onChange={event => update(index, 'sequence_number', Number(event.target.value))} />,
      }))} />
    <Button type="submit" variant="primary" disabled={busy}>Apply draft edits</Button>
  </form>
}

function PriorityRoute({ data, endpoint, onExpired }) {
  const [employee, setEmployee] = useState(String(data.technicians[0].id))
  const [month, setMonth] = useState(upcomingMonth)
  const [direction, setDirection] = useState(data.directions[1])
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [success, setSuccess] = useState('')
  async function apply() {
    setBusy(true); setError(''); setSuccess('')
    try {
      const result = await post(endpoint + '/apply-priority', {
        employee: Number(employee), start: month, direction, review: preview.review, confirm,
      })
      setSuccess(result.saved + ' stops saved to the published schedule.')
      setPreview(null)
      setConfirm(false)
    } catch (error) {
      if (error.status === 401) onExpired()
      else setError(error.message)
    } finally { setBusy(false) }
  }
  async function submit(event) {
    event.preventDefault()
    setBusy(true); setError(''); setPreview(null); setConfirm(false); setSuccess('')
    try { setPreview(await post(endpoint + '/priority', { employee: Number(employee), start: month, direction })) }
    catch (error) {
      if (error.status === 401) onExpired()
      else setError(error.message)
    } finally { setBusy(false) }
  }
  return <Panel title="Carryover priority route" subtitle="Preview prior-cycle carryover ahead of the rest of the technician’s eligible territory.">
    <form className="inline-edit" onSubmit={submit}>
      <Select label="Priority technician" value={employee} options={data.technicians.map(row => ({ value: String(row.id), label: row.name }))}
        onChange={value => { setEmployee(value); setPreview(null); setConfirm(false) }} />
      <label>Priority start month<input type="month" value={month} required onChange={event => { setMonth(event.target.value); setPreview(null); setConfirm(false) }} /></label>
      <Select label="Priority direction" value={direction} options={data.directions.slice(1)} onChange={value => { setDirection(value); setPreview(null); setConfirm(false) }} />
      <Button type="submit" disabled={busy} variant="primary">Preview priority route</Button>
    </form>
    {error && <p role="alert">{error}</p>}
    {success && <p role="status">{success}</p>}
    {preview && <>
      <p className="thresholds">{preview.run_name} · {preview.monthly_target} stores/month · {preview.priority_count} priority stores · {preview.already_handled} already handled</p>
      <SchedulePreview rows={preview.route} dateField="Proposed Date" orderField="Proposed Stop" technicianField="technician_name" />
      {!!preview.overflow.length && <Grid id="store_id" rows={preview.overflow} columns={{ store_number: 'Store', Reason: 'Overflow reason' }} />}
      {!!preview.route.length && <div className="inline-edit">
        <label className="checkbox-row"><input type="checkbox" checked={confirm} onChange={event => setConfirm(event.target.checked)} />
          Confirm replacing this technician’s upcoming route with the reviewed stop order</label>
        <Button variant="primary" onClick={apply} disabled={busy || !confirm}>Apply priority route to published schedule</Button>
      </div>}
    </>}
  </Panel>
}

function SchedulePreview({ rows, dateField, orderField, technicianField }) {
  const [show, setShow] = useState(false)
  const [technician, setTechnician] = useState('')
  const names = [...new Set(rows.map(row => row[technicianField]))].filter(Boolean)
  const visible = rows.filter(row => !technician || row[technicianField] === technician)
  const routes = new Map()
  if (show) for (const row of visible) {
    if (!Number.isFinite(row.latitude) || !Number.isFinite(row.longitude)) continue
    const key = row[technicianField] + ':' + row[dateField].slice(0, 7)
    if (!routes.has(key)) routes.set(key, [])
    routes.get(key).push([row.longitude, row.latitude])
  }
  return <>
    <div className="map-selection">
      <Select label="Preview technician" value={technician} options={[{ label: 'All technicians', value: '' }, ...names]} onChange={setTechnician} />
      <Button icon={MapPin} onClick={() => setShow(!show)}>{show ? 'Hide draft map' : 'Show draft map'}</Button>
    </div>
    {show && <Suspense fallback={<Pending />}>
      <p className="thresholds">Dashed lines show proposed stop order, not driving directions.</p>
      <GeographicMap title="PMT draft route map" stores={visible.map(row => ({ ...row, id: row.store_id }))}
        routes={[...routes.values()]} describe={row => [row[technicianField], 'Stop ' + row[orderField]]} />
    </Suspense>}
    <Grid id="store_id" rows={visible} columns={{ [technicianField]: 'Technician', [dateField]: 'Date', [orderField]: 'Stop', store_number: 'Store' }} />
  </>
}
