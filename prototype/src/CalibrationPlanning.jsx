import ScheduleEmail from './ScheduleEmail'
import ScheduleDefaults from './ScheduleDefaults'
import {SectionHint} from './ContextHelp'
import { scheduleReports } from './ScheduleExports'
import { useEnabled } from './availability'
import { useDraftGuard } from './draftGuard'
import ScheduleSteps, {ScheduleSetup} from './ScheduleSteps'
import React, { lazy, Suspense, useState } from 'react'
import { CalendarDays, Download } from 'lucide-react'
import { Button, Panel, Select, Stat } from './ui'
import { Pending, post, useResource } from './live'
import { Grid, Pager } from './RecordTable'
import { ManagedSchedule } from './ViewSchedule'

const GeographicMap = lazy(() => import('./GeographicMap'))
const EmployeeTeams = lazy(() => import('./EmployeeTeams'))
const defaultDays = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']
const pushStatuses = ['Scheduled', 'Needs Rescheduled', 'Rescheduled', 'Not Completed']
const pushReasons = ['Weather / Freezing', 'Call Off', 'Could Not Complete', 'Truck Issue', 'Other']
const periods = [{ value: 'months', label: 'Number of months' }, { value: 'year', label: 'Through end of year' },
  { value: 'custom', label: 'Custom end date' }]
const dateText = value => new Date(value.getTime() - value.getTimezoneOffset() * 60_000).toISOString().slice(0, 10)

function periodEnd(start, period, months, customEnd) {
  if (period === 'custom') return customEnd
  if (!start || (period === 'months' && (!Number.isInteger(months) || months < 1 || months > 12))) return ''
  const date = new Date(start + 'T12:00:00')
  if (period === 'year') date.setMonth(11, 31)
  else { date.setDate(1); date.setMonth(date.getMonth() + months, 0) }
  return dateText(date)
}
const home = 'Technician Home Address'
const base = 'Assigned Base City'
const manual = 'Manual Start Location'
const draftColumns = { schedule_date: 'Date', sequence_number: 'Stop', store_number: 'Store',
  address: 'Address', city: 'City', status: 'Status', distance_from_previous: 'Miles from previous',
  latitude: 'Latitude', longitude: 'Longitude', store_id: 'Store ID' }

function Field({ label, ...props }) {
  return <label className="select-control">{label}<input aria-label={label} {...props} /></label>
}

function DraftEditor({ draft, statuses, busy, save, pending, setPending }) {
  const rows = pending ?? draft.rows.map(row => ({
    store_id: row.store_id, store_number: row.store_number, schedule_date: row.schedule_date.slice(0, 10),
    sequence_number: row.sequence_number, status: row.status,
  }))
  const change = (id, field, value) => setPending(rows.map(row => row.store_id === id ? { ...row, [field]: value } : row))
  return <form onSubmit={event => { event.preventDefault(); save(rows) }}>
    <fieldset disabled={busy} style={{ border: 0, padding: 0, minWidth: 0 }}>
    <Grid id="store_id" columns={{ store_number: 'Store', date: 'Date', order: 'Stop order', statusEditor: 'Status' }}
      rows={rows.map(row => ({
        ...row,
        date: <Field label={'Date for store ' + row.store_number} type="date" required value={row.schedule_date}
          onChange={e => change(row.store_id, 'schedule_date', e.target.value)} />,
        order: <Field label={'Order for store ' + row.store_number} type="number" min={1} required value={row.sequence_number}
          onChange={e => change(row.store_id, 'sequence_number', Number(e.target.value))} />,
        statusEditor: <Select label={'Status for store ' + row.store_number} value={row.status} options={statuses}
          onChange={value => change(row.store_id, 'status', value)} />,
      }))} />
    <Button variant="primary" type="submit" disabled={busy}>Apply Calibration draft edits</Button>
    <Button type="button" disabled={!pending || busy} onClick={() => {
      if (window.confirm('Discard unapplied Calibration stop changes?')) setPending(null)
    }}>Discard stop changes</Button>
    </fieldset>
  </form>
}

function PublishedStopEditor({ stop, statuses, path, onSaved, onExpired }) {
  const [form, setForm] = useState({ date: stop.schedule_date?.slice(0, 10) || '', status: stop.status,
    sequence: stop.sequence_number, notes: stop.completion_notes || '' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const change = (field, value) => setForm(current => ({ ...current, [field]: value }))
  async function save(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await post(path + '/' + stop.id, form)
      onSaved()
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally { setBusy(false) }
  }
  return <form onSubmit={save}>
    <div className="filterbar">
      <Field label="Published stop date" type="date" required value={form.date} onChange={e => change('date', e.target.value)} />
      <Field label="Published stop sequence" type="number" min={1} max={2147483647} required value={form.sequence}
        onChange={e => change('sequence', Number(e.target.value))} />
      <Select label="Published stop status" value={form.status} options={statuses} onChange={value => change('status', value)} />
    </div>
    <label className="select-control">Published stop notes
      <textarea value={form.notes} maxLength={8000} onChange={e => change('notes', e.target.value)} />
    </label>
    <Button variant="primary" type="submit" disabled={busy}>Save published Calibration stop</Button>
    {error && <p role="alert">{error}</p>}
  </form>
}

function CalibrationDelete({ path, label, message, onDeleted, onExpired }) {
  const [confirmation, setConfirmation] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function remove(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const result = await post(path + '/delete', { confirmation })
      setConfirmation('')
      onDeleted(result)
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally { setBusy(false) }
  }
  return <details>
    <summary>{label}</summary>
    <form onSubmit={remove}>
      <p>{message}</p>
      <div className="filterbar">
        <Field label={'Type DELETE to confirm ' + label.toLowerCase()} value={confirmation} onChange={e => setConfirmation(e.target.value)} />
        <Button type="submit" disabled={busy || confirmation !== 'DELETE'}>{label}</Button>
      </div>
      {error && <p role="alert">{error}</p>}
    </form>
  </details>
}

function CalibrationPushback({ path, rows, workdays, onSaved, onExpired }) {
  const [form, setForm] = useState({ affected: '', resume: '', reason: pushReasons[0], capacity: 2,
    weekdays: defaultDays, notes: '' })
  const [excluded, setExcluded] = useState([])
  const [preview, setPreview] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const eligible = rows.filter(row => row.schedule_date?.slice(0, 10) === form.affected && pushStatuses.includes(row.status))
  const ids = eligible.filter(row => !excluded.includes(row.id)).map(row => row.id)
  function change(key, value) {
    setForm(current => ({ ...current, [key]: value }))
    setPreview(null)
    if (key === 'affected') setExcluded([])
  }
  async function submit(event) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      const result = await post(path + '/push', { ...form, ids, preview: !preview, review: preview?.review, confirm: Boolean(preview) })
      if (preview) { setPreview(null); setExcluded([]); onSaved(result.moved) }
      else setPreview(result)
    } catch (failure) {
      setPreview(null)
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally { setBusy(false) }
  }
  return <details>
    <summary>Weather or call-off pushback<SectionHint title="Weather or call-off pushback"/></summary>
    <form onSubmit={submit}>
      <div className="filterbar">
        <Field label="Affected date" type="date" required value={form.affected} onChange={e => change('affected', e.target.value)} />
        <Field label="Resume date" type="date" required value={form.resume} onChange={e => change('resume', e.target.value)} />
        <Select label="Pushback reason" value={form.reason} options={pushReasons} onChange={value => change('reason', value)} />
        <Field label="Stores per day after push" type="number" min={1} max={10} required value={form.capacity}
          onChange={e => change('capacity', Number(e.target.value))} />
      </div>
      <fieldset><legend>Work days after push</legend><div className="filterbar">
        {workdays.map(day => <label className="checkbox-row" key={day}><input type="checkbox" checked={form.weekdays.includes(day)}
          onChange={e => change('weekdays', e.target.checked ? [...form.weekdays, day] : form.weekdays.filter(value => value !== day))} /> {day}</label>)}
      </div></fieldset>
      <fieldset><legend>Stops to push</legend>
        {eligible.length ? eligible.map(row => <label className="checkbox-row" key={row.id}>
          <input type="checkbox" checked={!excluded.includes(row.id)} onChange={e => {
            setExcluded(current => e.target.checked ? current.filter(id => id !== row.id) : [...current, row.id]); setPreview(null)
          }} /> Store {row.store_number} · {row.status}
        </label>) : <p>No eligible unfinished stops on the selected date.</p>}
      </fieldset>
      <label className="select-control">Pushback notes
        <textarea value={form.notes} maxLength={8000} onChange={e => change('notes', e.target.value)} />
      </label>
      {preview && <>
        <p role="status">{preview.stops} selected · {preview.workdays} workdays · selected finish {preview.selected_finish}
          {' · '}{preview.changes.length - preview.stops} downstream changes · schedule finish <strong>{preview.finish}</strong></p>
        <Grid id="id" rows={preview.changes} columns={{ store: 'Store', source: 'Reason', previous: 'From',
          previous_order: 'Old stop', previous_status: 'Was', date: 'To', sequence: 'New stop', status: 'New status' }} />
      </>}
      <Button variant="primary" type="submit" disabled={busy || !ids.length || !form.weekdays.length}>
        {preview ? 'Confirm Calibration pushback' : 'Preview Calibration pushback'}
      </Button>
      {error && <p role="alert">{error}</p>}
    </form>
  </details>
}

function RunHistory({ runs, select, query, setQuery, action }) {
  const [page, setPage] = useState(1)
  const matches = runs.filter(row => [row.id, row.schedule_name, row.technician, row.status, row.start_date, row.end_date]
    .join(' ').toLowerCase().includes(query.trim().toLowerCase()))
  const current = Math.min(page, Math.max(1, Math.ceil(matches.length / 25)))
  return <details>
    <summary>Calibration schedule history ({runs.length})</summary>
    {action}
    <div className="filterbar">
      <Field label="Search Calibration history" type="search" value={query}
        onChange={event => { setQuery(event.target.value); setPage(1) }} />
    </div>
    <Grid id="id" columns={{ id: 'Run', schedule_name: 'Schedule', technician: 'Technician', start_date: 'Start',
      end_date: 'End', status: 'Status' }}
      rows={matches.slice((current - 1) * 25, current * 25).map(row => ({
        ...row, start_date: row.start_date?.slice(0, 10), end_date: row.end_date?.slice(0, 10),
      }))}
      action={row => <Button onClick={() => select(String(row.id))}>Review run #{row.id}</Button>} />
    <Pager page={current} total={matches.length} setPage={setPage} allowJump />
  </details>
}

function PublishedCalibration({ workspace, revision, initialRun, rememberRun, statuses, workdays, onExpired }) {
  const basePath = 'workspaces/' + workspace + '/calibration-published'
  const [runRevision, setRunRevision] = useState(0)
  const runs = useResource(basePath + '?revision=' + revision + ':' + runRevision, onExpired)
  const [selection, setSelection] = useState(String(revision || initialRun || ''))
  const [item, setItem] = useState('')
  const [stopRevision, setStopRevision] = useState(0)
  const [saved, setSaved] = useState(false)
  const [deleted, setDeleted] = useState('')
  const [pushed, setPushed] = useState('')
  const missing = Boolean(runs.data && selection && !runs.data.some(row=>String(row.id)===selection))
  const run = missing ? null : runs.data?.find(row => String(row.id) === selection) ?? runs.data?.[0]
  React.useEffect(()=>{
    if (runs.data && !missing) rememberRun(selection && run ? run.id : '')
  },[runs.data,run?.id,rememberRun,missing,selection])
  const path = run ? basePath + '/' + run.id : null
  const stops = useResource(path ? path + '?revision=' + stopRevision : null, onExpired)
  const stop = stops.data?.find(row => String(row.id) === item)
  const [query,setQuery] = useState('')
  const reports = scheduleReports(workspace,'calsaved',{run:run?.id,search:query,revision:stopRevision},
    ['history',stops.data && 'schedule'], !!runs.data)
  function selectRun(value) {
    setSelection(value); setItem(''); setSaved(false); setDeleted(''); setPushed('')
  }
  return <Panel id="published" title="Published Calibration schedules">
    {missing && <p role="alert">The requested schedule is unavailable in this workspace.
      <Button onClick={()=>selectRun('')}>Browse available runs</Button></p>}
    {deleted && <p role="status">{deleted}</p>}
    {pushed && <p role="status">{pushed}</p>}
    {!runs.data ? <Pending error={runs.error} /> : missing && runs.data.length ? null : !run ? <p>No Calibration schedules have been published yet.</p> : <>
      <RunHistory runs={runs.data} select={selectRun} query={query} setQuery={setQuery} action={reports.action('history')} />
      <div className="filterbar">
        <Select label="Calibration schedule run" value={String(run.id)} onChange={selectRun}
          options={runs.data.map(row => ({ value: String(row.id), label: row.schedule_name + ' · #' + row.id }))} />
        {run.status==='Published' && stops.data && <ScheduleEmail key={path+stopRevision} path={path} run={run.id} workspace={workspace} service="Calibration" onExpired={onExpired}/>}
        {['xlsx', 'pdf'].map(format => <a key={format} className="button" href={'/api/' + path + '?format=' + format}>
          <Download size={16} /> {format === 'xlsx' ? 'Published Excel' : 'Published PDF'}
        </a>)}
      </div>
      <p>Saved period {run.start_date?.slice(0, 10)} to {run.end_date?.slice(0, 10)} · {run.technician || 'Unassigned'} · {run.status}</p>
      {stops.data && <p>{stops.data.length} stops · Last listed stop <strong>{stops.data.at(-1)?.schedule_date?.slice(0, 10) || 'Unavailable'}</strong></p>}
      {!stops.data ? <Pending error={stops.error} /> : <Grid id="id" columns={{
        schedule_date: 'Date', sequence_number: 'Stop', technician: 'Technician', store_number: 'Store',
        address: 'Address', city: 'City', state: 'State', status: 'Status', completion_notes: 'Notes',
      }} rows={stops.data.map(row => ({ ...row, schedule_date: row.schedule_date?.slice(0, 10) }))} />}
      {stops.data && <CalibrationPushback key={run.id + ':' + stopRevision} path={path} rows={stops.data} workdays={workdays} onExpired={onExpired}
        onSaved={count => { setPushed('Pushed ' + count + ' Calibration stop(s).'); setStopRevision(value => value + 1)
          setRunRevision(value => value + 1) }} />}
      {!!stops.data?.length && <Select label="Edit published Calibration stop" value={item}
        options={[{ value: '', label: 'Choose a stop' }, ...stops.data.map(row => ({
          value: String(row.id), label: 'Store ' + row.store_number + ' · ' + row.schedule_date?.slice(0, 10),
        }))]} onChange={value => { setItem(value); setSaved(false) }} />}
      {stop && <>
        <PublishedStopEditor key={stop.id + ':' + stopRevision} stop={stop} statuses={statuses}
          path={path} onExpired={onExpired} onSaved={() => { setStopRevision(value => value + 1); setSaved(true) }} />
        <CalibrationDelete key={stop.id} path={path + '/' + stop.id} label="Delete Calibration stop"
          message={'Permanently remove the stop for store ' + stop.store_number + '.'} onExpired={onExpired}
          onDeleted={() => { setItem(''); setSaved(false); setStopRevision(value => value + 1); setDeleted('Calibration stop deleted.') }} />
      </>}
      {saved && <p role="status">Published Calibration stop saved.</p>}
      <CalibrationDelete key={'run-' + run.id} path={path} label="Delete Calibration schedule"
        message={'Permanently remove ' + run.schedule_name + ' and all its stops.'} onExpired={onExpired}
        onDeleted={result => { setSelection(''); rememberRun(''); setItem(''); setSaved(false); setRunRevision(value => value + 1)
          setDeleted('Calibration schedule deleted with ' + result.items + ' stop(s).') }} />
      {reports.center}
    </>}
  </Panel>
}

export default function CalibrationPlanning({ workspace, role, navigate, onExpired, initialRun, rememberRun }) {
  const enabled = useEnabled()
  const [requested, setManaged] = useState(false)
  const managed = requested && enabled('View Schedule')
  return <>
    {enabled('View Schedule') && ['Manager', 'Admin'].includes(role) && <div className="filterbar" role="group" aria-label="Calibration scope">
      <Button aria-pressed={!managed} onClick={() => setManaged(false)}>Workspace Calibration</Button>
      <Button aria-pressed={managed} onClick={() => setManaged(true)}>Managed Calibration</Button>
    </div>}
    {managed && <ManagedSchedule fixedGroup="Calibration" onExpired={onExpired} />}
    <div hidden={managed} style={managed ? undefined : { display: 'contents' }}>
      <WorkspaceCalibration initialRun={initialRun} rememberRun={rememberRun} workspace={workspace} navigate={navigate} onExpired={onExpired} />
    </div>
  </>
}

function WorkspaceCalibration({ workspace, navigate, onExpired, initialRun, rememberRun }) {
  const [teams, setTeams] = useState(false)
  const [openedTeams, setOpenedTeams] = useState(false)
  const [pending, setPending] = useState(null)
  const now = new Date()
  const [period, setPeriod] = useState('months')
  const [months, setMonths] = useState(1)
  const [settings, setSettings] = useState({
    start: dateText(now), end: dateText(new Date(now.getFullYear(), now.getMonth() + 1, 0)), basis: home,
    capacity: 2, weekdays: defaultDays, direction: 'closest to start', base_city: '', base_state: '', location: '',
    latitude: '', longitude: '',
  })
  const [technician, setTechnician] = useState('')
  const [draft, setDraft] = useState(null)
  const [edits, setEdits] = useState([])
  const [editing, setEditing] = useState(false)
  const [map, setMap] = useState(false)
  const [confirmed, setConfirmed] = useState(false)
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [notice, setNotice] = useState('')
  const [revision, setRevision] = useState(0)
  const path = 'workspaces/' + workspace + '/calibration-planning'
  const options = useResource(path, onExpired)
  const selected = options.data?.technicians.find(row => String(row.id) === technician) ?? options.data?.technicians[0]
  const end = periodEnd(settings.start, period, months, settings.end)

  useDraftGuard(() => !!(draft || pending || name))
  function discardable() {
    return !(pending || edits.length) || window.confirm('Discard Calibration stop edits and reset the draft?')
  }
  function reset() {
    setPending(null)
    setDraft(null); setEdits([]); setEditing(false); setConfirmed(false); setProblem(''); setNotice('')
  }
  function set(key, value) {
    if (!discardable()) return
    setSettings(previous => ({ ...previous, [key]: value }))
    reset()
  }
  const recipeFor = changes => ({
    ...settings, end, employee: selected?.id, capacity: Number(settings.capacity), edits: changes,
    latitude: settings.latitude === '' ? null : Number(settings.latitude),
    longitude: settings.longitude === '' ? null : Number(settings.longitude),
  })
  const reports = scheduleReports(workspace,'caldraft',{recipe:recipeFor(edits),version:draft?.signature,
    employee:selected?.id,start:settings.start,end},['rows','capacity',draft?.conflicts.length && 'conflicts'],
    !!draft && !busy && !pending)
  async function run(action, changes = edits) {
    if (busy || (action !== 'draft' && pending)) return
    if (action === 'draft' && !changes.length && !discardable()) return
    setBusy(true); setProblem(''); setNotice('')
    const recipe = recipeFor(changes)
    try {
      if (action === 'draft') {
        setDraft(await post(path + '/draft', recipe))
        setPending(null); setEdits(changes); setEditing(false); setConfirmed(false)
      } else if (action === 'publish') {
        const result = await post(path + '/publish', { ...recipe, confirm: confirmed, signature: draft.signature,
          name: name || 'Calibration · ' + selected.full_name + ' · ' + settings.start })
        reset(); setName('')
        setRevision(result.id)
        setNotice('Published Calibration schedule #' + result.id + ' with ' + result.created + ' stops.')
      } else {
        const response = await fetch('/api/' + path + '/' + action, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...recipe, signature: draft.signature }),
        })
        if (response.status === 401) { onExpired(); return }
        if (!response.ok) {
          const body = await response.json().catch(() => ({}))
          throw new Error(body.error || 'Could not export the draft.')
        }
        const url = URL.createObjectURL(await response.blob())
        const link = document.createElement('a')
        link.href = url
        link.download = action === 'html' ? 'calibration_route_map.html' :
          action === 'route-csv' ? 'calibration_route.csv' : 'calibration-draft.' + action
        link.click()
        window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setProblem(failure.message)
    } finally { setBusy(false) }
  }

  if (!options.data) return <Pending error={options.error} />
  return <>
    <ScheduleSteps service="Calibration" draft={draft} initialRun={initialRun} navigate={navigate}/>
    <Button aria-expanded={teams} onClick={() => { setOpenedTeams(true); setTeams(!teams) }}>{teams ? 'Close Calibration teams' : 'Manage Calibration teams'}</Button>
    {openedTeams && <div hidden={!teams}><Suspense fallback={<Pending />}>
      <EmployeeTeams calibration workspace={workspace} onExpired={onExpired} />
    </Suspense></div>}
    <Panel id="create" title="Build Calibration schedule" action={<Button destination="View Schedule" navigate={navigate}>View schedules</Button>}>
      <details open><summary>Calibration settings</summary>
      {!selected ? <ScheduleSetup service="Calibration" navigate={navigate}/> : <form onSubmit={e => { e.preventDefault(); run('draft', []) }}>
        <fieldset disabled={busy} style={{ border: 0, margin: 0, padding: 0, minWidth: 0 }}>
        <div className="filterbar">
          <Select label="Calibration technician" value={String(selected.id)} onChange={value => { if ((!name || window.confirm('Discard the schedule name before switching technician?')) && discardable()) {
              setName(''); setTechnician(value); reset()
            } }}
            options={options.data.technicians.map(row => ({ value: String(row.id), label: row.full_name }))} />
          <Field label="Start date" type="date" required value={settings.start} onChange={e => set('start', e.target.value)} />
          <Select label="Schedule period" value={period} options={periods} onChange={value => { if (discardable()) { setPeriod(value); reset() } }} />
          {period === 'months' && <Field label="Months to schedule" type="number" min={1} max={12} required
            value={months} onChange={e => { if (discardable()) { setMonths(Number(e.target.value)); reset() } }} />}
          {period === 'custom' ? <Field label="End date" type="date" required value={settings.end} onChange={e => set('end', e.target.value)} />
            : <p>End date <strong>{end || '—'}</strong></p>}
          <Field label="Stores per day" type="number" required min={1} max={10} value={settings.capacity} onChange={e => set('capacity', e.target.value)} />
        </div>
        <details className="extra-tools">
          <summary>Advanced Calibration options · {settings.basis} · {settings.direction} · {settings.weekdays.join(', ')||'Select work days'}
            {settings.basis===manual && ' · '+[settings.location,settings.latitude,settings.longitude].filter(Boolean).join(' ')}
            {settings.basis===base && ' · '+[settings.base_city,settings.base_state].filter(Boolean).join(' ')}
          <SectionHint title="Advanced Calibration options"/></summary>
          <ScheduleDefaults service="Calibration" options={options.data} settings={settings} locked={!!draft || editing}
            apply={next=>{setSettings(previous=>({...previous,...next}));reset()}}/>
        <div className="filterbar">
          <Select label="Routing start" options={options.data.bases} value={settings.basis} onChange={value => set('basis', value)} />
          <Select label="Route direction" options={options.data.directions} value={settings.direction} onChange={value => set('direction', value)} />
          {settings.basis === base && <>
            <Field label="Base city" maxLength={120} value={settings.base_city} placeholder={selected.base_city || selected.home_city}
              onChange={e => set('base_city', e.target.value)} />
            <Field label="Base state" maxLength={2} value={settings.base_state} placeholder={selected.base_state || selected.home_state}
              onChange={e => set('base_state', e.target.value)} />
          </>}
          {settings.basis === manual && <>
            <Field label="Manual start location" maxLength={200} value={settings.location} onChange={e => set('location', e.target.value)} />
            <Field label="Start latitude" type="number" step="any" min={-90} max={90} value={settings.latitude} onChange={e => set('latitude', e.target.value)} />
            <Field label="Start longitude" type="number" step="any" min={-180} max={180} value={settings.longitude} onChange={e => set('longitude', e.target.value)} />
          </>}
        </div>
        <fieldset><legend>Allowed work days</legend><div className="filterbar">
          {options.data.days.map(day => <label className="checkbox-row" key={day}><input type="checkbox"
            checked={settings.weekdays.includes(day)} onChange={e => set('weekdays', e.target.checked
              ? [...settings.weekdays, day] : settings.weekdays.filter(value => value !== day))} /> {day}</label>)}
        </div></fieldset>
        </details>
        <Button type="submit" variant="primary" disabled={busy || !settings.weekdays.length || !end}>Generate Calibration draft</Button>
        </fieldset>
      </form>}
      </details>
    </Panel>
    {problem && <p role="alert">{problem}</p>}
    {notice && <p role="status">{notice}</p>}
    {draft && <Panel id="review" title="Review Calibration draft" action={reports.action('capacity')} subtitle={'Route start · ' + draft.start_label}>
      {draft.warning && <p role="status">{draft.warning}</p>}
      <div className="stats-grid">
        <Stat label="Assigned stores with coordinates" value={draft.eligible} icon={CalendarDays} tone="blue" />
        <Stat label="Draft stops" value={draft.rows.length} icon={CalendarDays} tone="green" />
        <Stat label="Estimated route miles" value={draft.total_miles} icon={CalendarDays} tone="orange" />
        <Stat label="Start to first store miles" value={draft.first_leg_miles} icon={CalendarDays} tone="blue" />
        <Stat label="Between-stop miles" value={draft.route_miles} icon={CalendarDays} tone="teal" />
        <Stat label="Scheduled workdays" value={new Set(draft.rows.map(row => row.schedule_date)).size} icon={CalendarDays} tone="green" />
        <Stat label="Stores per week" value={draft.capacity.stores_per_week} icon={CalendarDays} tone="blue" />
        <Stat label="Workdays in range" value={draft.capacity.workdays} icon={CalendarDays} tone="blue" />
        <Stat label="Workdays needed" value={draft.capacity.days_needed} icon={CalendarDays} tone="orange" />
        <Stat label="Estimated finish" value={draft.capacity.estimated_finish || 'Unavailable'} icon={CalendarDays} tone="teal" />
      </div>
      {draft.capacity.exceeds_range && <p role="status">At the selected capacity, the estimated finish is after the schedule end date.</p>}
      {reports.heading('conflicts')}
      {!!draft.conflicts.length && <Grid rows={draft.conflicts} columns={{ store_number: 'Conflicting store', schedule_name: 'Saved schedule',
        schedule_date: 'Date', status: 'Status' }} />}
      <Grid rows={draft.rows.map(row => ({ ...row, schedule_date: row.schedule_date.slice(0, 10) }))} columns={draftColumns} />
      {!!draft.rows.length && <>
        <div className="download-row">
          <Button aria-expanded={editing} onClick={() => setEditing(!editing)}>{editing ? 'Close editor' : 'Edit Calibration draft'}</Button>
          <Button onClick={() => setMap(!map)}>{map ? 'Hide Calibration map' : 'Show Calibration map'}</Button>
          {['xlsx', 'pdf', 'csv'].map(format => <Button key={format} icon={Download} disabled={busy || !!pending} onClick={() => run(format)}>
            {({ xlsx: 'Draft Excel', pdf: 'Draft PDF', csv: 'Draft CSV' })[format]}</Button>)}
          <Button icon={Download} disabled={busy || !!pending} onClick={() => run('html')}>Export Calibration route map</Button>
          <Button icon={Download} disabled={busy || !!pending} onClick={() => run('route-csv')}>Export Calibration route CSV</Button>
        </div>
        {pending && <p role="status">Apply or discard the pending stop changes before exporting or publishing.</p>}
        {editing && <DraftEditor pending={pending} setPending={setPending} draft={draft} statuses={options.data.statuses} busy={busy} save={changes => run('draft', changes)} />}
        {map && <Suspense fallback={<Pending />}>
          <p>Dashed lines show stop order. Mileage is estimated from straight-line distances.</p>
          <GeographicMap title="Calibration draft map"
          routes={[draft.rows.map(row => [row.longitude, row.latitude])]}
          numberFor={row => row.routeOrder}
          stores={draft.rows.map((row, index) => ({ ...row, id: row.store_id, routeOrder: index + 1 }))}
          describe={row => ['Stop ' + row.sequence_number, row.schedule_date.slice(0, 10)]} /></Suspense>}
        <div className="filterbar">
          <Field label="Calibration schedule name" maxLength={200} value={name} onChange={e => setName(e.target.value)} />
          <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />
            Confirm publishing the reviewed Calibration draft</label>
          <Button variant="primary" disabled={busy || !!pending || !confirmed || !!draft.conflicts.length}
            onClick={() => run('publish')}>Publish Calibration schedule</Button>
        </div>
      </>}
      {reports.center}
    </Panel>}
    <PublishedCalibration initialRun={initialRun} rememberRun={rememberRun} key={revision} workspace={workspace} revision={revision} statuses={options.data.statuses}
      workdays={options.data.days} onExpired={onExpired} />
  </>
}
