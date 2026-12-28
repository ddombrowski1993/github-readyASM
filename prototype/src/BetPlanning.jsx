import ScheduleEmail from './ScheduleEmail'
import ScheduleDefaults from './ScheduleDefaults'
import {SectionHint} from './ContextHelp'
import { scheduleReports } from './ScheduleExports'
import { useEnabled } from './availability'
import { useDraftGuard } from './draftGuard'
import ScheduleSteps, {ScheduleSetup} from './ScheduleSteps'
import React, { lazy, Suspense, useState } from 'react'
import PlanningScope from './PlanningScope'
import { CalendarDays, Download } from 'lucide-react'
import { BetCapacity, BetRoute } from './BetRoute'
import { Button, Panel, Select, Stat } from './ui'
import { Pending, post, useResource } from './live'
import { Grid } from './RecordTable'

const GeographicMap = lazy(() => import('./GeographicMap'))
const weekdays = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']
const localDay = value => new Date(value.getTime() - value.getTimezoneOffset() * 60_000).toISOString().slice(0, 10)
const directionName = value => 'Start ' + value.slice(6) + ', then closest store'
const markUnfinished = 'Mark selected stops Not Completed'

function BetRunState({ run, path, onSaved, onExpired, stops, deferred = [], area }) {
  const deferredEnabled = useEnabled()('Deferred Work Orders')
  const paused = run.status === 'Paused'
  const adjusting = Boolean(stops)
  const action = adjusting ? 'adjust' : paused ? 'resume' : 'pause'
  const titles = { adjust: 'Weather, call-off or manual adjustment', pause: 'Pause BET schedule', resume: 'Resume BET schedule' }
  const reasons = ['Rain Delay', 'Snow Delay', 'Crew Call-Off', 'Team Unavailable', markUnfinished,
    { value: 'Manual Schedule Adjustment', label: 'Move stops to a later date' }, 'Other',
    ...(deferredEnabled ? ['Deferred Work Orders Completed Instead'] : []), 'Pull Future Work Forward']
  const [form, setForm] = useState({ affected: localDay(new Date()), resume: localDay(new Date()),
    capacity: 2, weekdays, notes: '', confirm: false, reason: reasons[0], ids: [], deferred_ids: [] })
  const marking = adjusting && form.reason === markUnfinished
  const movesStops = paused || (adjusting && !marking && form.ids.length > 0)
  const choices = (stops || []).filter(row => row.schedule_date?.slice(0, 10) === form.affected
    && (marking || (row.work_type === 'Brand Enhancement'
      && ['Scheduled', 'Needs Rescheduled', 'Rain Delay', 'Rescheduled', 'Not Completed'].includes(row.status))))
  const selected = choices.filter(row => form.ids.includes(row.id))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [preview, setPreview] = useState(null)
  const pulling = adjusting && form.reason === 'Pull Future Work Forward'
  const [opened, setOpened] = useState(false)
  const team = area ? Number(area) : selected.length ? selected[0].team_id : run.team_id
  const nearby = useResource(deferredEnabled && opened && team && deferred.length && !pulling && !marking
    ? path.split('/bet-published/')[0] + '/bet-planning/area/' + team + '?nearby=1' : null, onExpired)
  const orders = nearby.data?.orders ?? deferred.filter(row => !row.assigned_employee_id &&
    (!row.assigned_team_id || row.assigned_team_id === team))
  const set = (key, value) => {
    setError('')
    setForm(previous => ({ ...previous, confirm: false, [key]: value,
      ...(key === 'reason' || key === 'affected' ? { ids: [], deferred_ids: [] } :
        key === 'ids' && !area && (choices.find(row => value.includes(row.id))?.team_id ?? run.team_id) !== team
          ? { deferred_ids: [] } : {}) }))
    if (key !== 'confirm') setPreview(null)
  }
  async function submit(event) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      const expected = marking ? Object.fromEntries(selected.map(row => [row.id, row.status])) : undefined
      const reviewing = adjusting && !marking && !preview
      const result = await post(path + '/state', { ...form, action, expected, preview: reviewing,
        area: area ? Number(area) : undefined, review: preview?.review })
      if (reviewing) setPreview(result)
      else onSaved(result)
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally { setBusy(false) }
  }
  return <details onToggle={event => { if (event.currentTarget.open) setOpened(true) }}>
    <summary>{titles[action]}</summary>
    <form onSubmit={submit}><fieldset disabled={busy} style={{ border: 0, padding: 0, minWidth: 0 }}>
      <div className="filterbar">
        <label className="select-control">{pulling ? 'Future source date' : adjusting ? 'Affected BET date' : 'Pause start date'}<input type="date" required value={form.affected}
          onChange={e => set('affected', e.target.value)} /></label>
        {movesStops && <>
          <label className="select-control">{pulling ? 'Working date to fill' : adjusting ? 'Target BET date' : 'Resume date'}<input type="date" required
            min={pulling ? undefined : form.affected} max={pulling ? form.affected : undefined} value={form.resume}
            onChange={e => set('resume', e.target.value)} /></label>
          <label className="select-control">Stops per day<input type="number" required min={1} max={50} value={form.capacity}
            onChange={e => set('capacity', Number(e.target.value))} /></label>
        </>}
      </div>
      {movesStops && <fieldset><legend>Work days after the change</legend>
        <div className="filterbar">{['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'].map(day =>
          <label className="checkbox-row" key={day}><input type="checkbox" checked={form.weekdays.includes(day)}
            onChange={e => set('weekdays', e.target.checked ? [...form.weekdays, day] : form.weekdays.filter(value => value !== day))} />{day}</label>)}</div>
      </fieldset>}
      {adjusting && <>
        <Select label="BET adjustment reason" value={form.reason} options={reasons} onChange={value => set('reason', value)} />
        <fieldset><legend>{marking ? 'Scheduled and completed stops' : 'Unfinished stops on the affected date'}</legend>
          {!choices.length && <p>No matching stops for this date.</p>}
          {choices.map(row => <label className="checkbox-row" key={row.id}><input type="checkbox" checked={form.ids.includes(row.id)}
              onChange={e => set('ids', e.target.checked ? [...form.ids, row.id] : form.ids.filter(id => id !== row.id))} />
              Stop {row.stop} · Store {row.store_number || 'Unavailable'} · {row.team_name || 'Unassigned'} · {row.work_type} · {row.status}</label>)}
        </fieldset>
        {deferredEnabled && !pulling && !marking && deferred.length > 0 && <fieldset><legend>Deferred work to assign on the affected date</legend>
          {nearby.pending ? <p>Checking nearby work…</p> : !orders.length ? <p>No eligible deferred work for this team.</p> :
            <p>{nearby.data?.filtered ? 'Within ' + nearby.data.radius + ' miles of ' + nearby.data.label :
              (nearby.data?.label ? 'No orders within ' + nearby.data.radius + ' miles of ' + nearby.data.label : 'City location unavailable') +
              ' · Showing all eligible orders.'}</p>}
          {!nearby.pending && orders.map(row => <label className="checkbox-row" key={row.id}><input type="checkbox"
            checked={form.deferred_ids.includes(row.id)} onChange={e => set('deferred_ids', e.target.checked
              ? [...form.deferred_ids, row.id] : form.deferred_ids.filter(id => id !== row.id))} />
            {row.work_order_number || row.title} · Store {row.store_number || 'Unavailable'} · {row.priority || 'No priority'}
            {row['Miles From City Center'] != null && ' · ' + row['Miles From City Center'] + ' mi'}
            <span>{[row.city, row.state, row.due_date?.slice(0, 10), row.title, row.description].filter(Boolean).join(' · ')}</span>
          </label>)}
        </fieldset>}
        {marking ? <p>{selected.length} selected. Dates and route order stay the same. Leave notes blank to keep current notes.
          {selected.some(row => row.status === 'Completed') && <strong> This reverses recorded completion and reopens linked completed deferred orders.</strong>}
        </p> : <p>Later unfinished stops for the selected team may also move to respect daily capacity.</p>}
      </>}
      <label className="select-control">Schedule adjustment notes<textarea maxLength={8000} value={form.notes}
        onChange={e => set('notes', e.target.value)} /></label>
      {preview && <>
        <p role="status">{preview.items} selected stops · projected schedule finish {preview.end_date}.</p>
        <p>{preview.changes.filter(row => row.impact === 'Downstream').length} downstream changes · {preview.changes.filter(row => row.previous && row.previous !== row.proposed).length} dates moving{deferredEnabled && <> · {preview.deferred_added} deferred orders to add</>}. No changes saved yet.</p>
        <Grid id="key" rows={preview.changes.map((row, key) => ({ ...row, key }))}
          columns={{ impact: 'Impact', store: 'Store', team: 'Team', previous: 'Current date', old_stop: 'Current stop', proposed: 'New date', stop: 'New stop' }} />
      </>}
      {(!adjusting || marking || preview) && <label className="checkbox-row"><input type="checkbox" checked={form.confirm} onChange={e => set('confirm', e.target.checked)} />
        Confirm {action} for {run.schedule_name}</label>}
      <Button variant="primary" type="submit" disabled={busy || ((!adjusting || marking || preview) && !form.confirm) || (movesStops && !form.weekdays.length)
        || (adjusting && !form.ids.length && !form.deferred_ids.length)}>
        {marking ? markUnfinished : pulling && !preview ? 'Preview pull-forward' : adjusting && !preview ? 'Preview BET adjustment' : adjusting ? 'Apply BET adjustment' : paused ? 'Apply resume' : 'Apply pause'}
      </Button>
      {error && <p role="alert">{error}</p>}
    </fieldset></form>
  </details>
}

const betStopStatuses = ['Scheduled', 'Completed', 'Not Completed', 'Rain Delay', 'Needs Rescheduled', 'Rescheduled', 'Skipped', 'Cancelled']

function BetStopEditor({ path, rows, versions, area, onSaved, onExpired }) {
  const [day, setDay] = useState('')
  const [status, setStatus] = useState('All')
  const matches = rows.filter(row => (!day || row.schedule_date?.slice(0, 10) === day)
    && (status === 'All' || row.status === status))
  const [id, setId] = useState('')
  const [form, setForm] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const change = (key, value) => setForm(previous => ({ ...previous, [key]: value }))
  function choose(value) {
    setId(value)
    setError('')
    const row = rows.find(stop => String(stop.id) === value)
    setForm(row ? { date: row.schedule_date?.slice(0, 10), status: row.status, version: versions[row.id],
      area: area ? Number(area) : undefined,
      sequence: row.stop ?? 1, notes: row.notes || '' } : null)
  }
  async function submit(event) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      await post(path + '/stops/' + id, form)
      onSaved()
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally { setBusy(false) }
  }
  return <details>
    <summary>Edit a saved BET stop</summary>
    <div className="filterbar">
      <label className="select-control">Filter stop date<input type="date" value={day}
        onChange={e => { setDay(e.target.value); choose('') }} /></label>
      <Select label="Filter stop status" value={status} options={['All', ...betStopStatuses]}
        onChange={value => { setStatus(value); choose('') }} />
      <Button onClick={() => { setDay(''); setStatus('All'); choose('') }}>Clear filters</Button>
    </div>
    <p>{matches.length} of {rows.length} stops</p>
    <Select label="BET stop to edit" value={id} onChange={choose} options={[
      { value: '', label: 'Choose a stop' }, ...matches.map(row => ({ value: String(row.id),
        label: [row.schedule_date?.slice(0, 10), row.team_name || 'Unassigned', 'Stop ' + row.stop, 'Store ' + (row.store_number || 'Unavailable'), row.work_type, row.status].join(' · ') })),
    ]} />
    {form && <form onSubmit={submit}>
      <div className="filterbar">
        <label className="select-control">BET stop date<input type="date" required value={form.date}
          onChange={e => change('date', e.target.value)} /></label>
        <label className="select-control">BET stop sequence<input type="number" required min={1} max={2147483647}
          value={form.sequence} onChange={e => change('sequence', Number(e.target.value))} /></label>
        <Select label="BET stop status" value={form.status} options={betStopStatuses} onChange={value => change('status', value)} />
      </div>
      <label className="select-control">BET stop notes<textarea maxLength={8000} value={form.notes}
        onChange={e => change('notes', e.target.value)} /></label>
      <Button variant="primary" type="submit" disabled={busy}>Save BET stop</Button>
      {error && <p role="alert">{error}</p>}
    </form>}
  </details>
}

function BetRunDelete({ run, path, stops, onDeleted, onExpired }) {
  const [confirmation, setConfirmation] = useState('')
  const [resetStores, setResetStores] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const completed = stops.filter(row => row.status === 'Completed').length
  async function remove(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      onDeleted(await post(path + '/delete', { confirmation, reset_completed_stores: resetStores }))
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally { setBusy(false) }
  }
  return <details>
    <summary>Delete saved BET schedule<SectionHint title="Delete saved BET schedule"/></summary>
    <form onSubmit={remove}>
      <p>Deleting {run.schedule_name} permanently removes all {stops.length} schedule stops and releases unfinished deferred work orders.</p>
      {completed > 0 && <label className="checkbox-row"><input type="checkbox" checked={resetStores}
        onChange={e => setResetStores(e.target.checked)} /> Reset completed stores in this run to Not Started</label>}
      <label className="select-control">Type DELETE to confirm BET schedule deletion
        <input value={confirmation} onChange={e => setConfirmation(e.target.value)} />
      </label>
      <Button type="submit" disabled={busy || confirmation !== 'DELETE'}>Delete BET schedule</Button>
      {error && <p role="alert">{error}</p>}
    </form>
  </details>
}

function PublishedBet({ workspace, revision, initialRun, rememberRun, onExpired }) {
  const deferredEnabled = useEnabled()('Deferred Work Orders')
  const base = 'workspaces/' + workspace + '/bet-published'
  const [updates, setUpdates] = useState(0)
  const [notice, setNotice] = useState('')
  const runs = useResource(base + '?revision=' + revision + ':' + updates, onExpired)
  const [selected, setSelected] = useState(String(revision || initialRun || ''))
  const [area, setArea] = useState('')
  const teams = Object.assign({}, ...(runs.data || []).map(row => row.areas))
  const filtered = (runs.data || []).filter(row => !area || row.areas?.[area])
  const missing = Boolean(runs.data && selected && !runs.data.some(row=>String(row.id)===selected))
  const run = missing ? null : filtered.find(row => String(row.id) === selected) ?? filtered[0]
  React.useEffect(()=>{
    if (runs.data && !missing) rememberRun(selected && run ? run.id : '')
  },[runs.data,run?.id,rememberRun,missing,selected])
  const path = run ? base + '/' + run.id : null
  const scope = area ? '&team=' + area : ''
  const details = useResource(path ? path + '?revision=' + updates + scope + '&deferred=' + Number(deferredEnabled) : null, onExpired)
  const reports = scheduleReports(workspace, 'betsaved', {run:run?.id, team:area, revision:updates},
    ['schedule','summary','daily',details.data?.history.length && 'history',
      deferredEnabled && details.data?.stops.some(row => row.work_type === 'Deferred Work Order') && 'deferred'], !!details.data)
  return <Panel id="published" title="Saved BET schedules" action={reports.action('summary')}>
    {missing && <p role="alert">The requested schedule is unavailable in this workspace.
      <Button onClick={()=>setSelected('')}>Browse available runs</Button></p>}
    {runs.data && <Select label="Revision team or area" value={area} onChange={value => { setArea(value); setSelected(''); setNotice('') }}
      options={[{ value: '', label: 'All BET teams' }, ...Object.entries(teams).map(([value, label]) => ({ value, label }))]} />}
    {area && <p>Showing team stops, revisions and exports. Select all teams to pause, resume or delete the entire run.</p>}
    {notice && <p role="status">{notice}</p>}
    {!runs.data ? <Pending error={runs.error} /> : missing && runs.data.length ? null : !run ? <p>No BET schedules found.</p> : <>
      <Select label="BET schedule run" value={String(run.id)} onChange={value => { setSelected(value); setNotice('') }}
        options={filtered.map(row => ({ value: String(row.id), label: '#' + row.id + ' · ' + row.schedule_name + ' · ' + row.status }))} />
      {run.status==='Published' && details.data && <ScheduleEmail key={path+scope+updates} path={path} run={run.id} workspace={workspace} service="BET" team={area} onExpired={onExpired}/>}
      <p>{run.owner} · {run.start_date?.slice(0, 10)} to {run.end_date?.slice(0, 10)} · {run.unfinished} unfinished BET stops across this run</p>
      {!area && ['Published', 'Paused'].includes(run.status) && <BetRunState key={run.id + ':' + run.status} run={run} path={path}
        onExpired={onExpired} onSaved={result => {
          setNotice(result.status === 'Paused' ? 'BET schedule paused.' : 'BET schedule resumed. ' + result.items + ' stops moved.')
          setUpdates(value => value + 1)
        }} />}
      {!details.data ? <Pending error={details.error} /> : <>
        <div className="stats-grid" aria-label="BET run summary">
          {[['total', 'BET stops', 'blue'], ['completed', 'Completed', 'green'], ['remaining', 'Remaining', 'orange'],
            ['original_finish', 'Original stop finish', 'teal'], ['current_finish', 'Current finish', 'blue'],
            ['revision', 'Revision entries', 'teal']].map(([key, label, tone]) => {
              const value = details.data.summary[key]
              return <Stat key={key} label={label} value={typeof value === 'string' ? value.slice(0, 10) : value ?? 'Unavailable'}
                icon={CalendarDays} tone={tone} />
            })}
        </div>
        {details.data.summary.last_adjustment_date && <p>Latest revision {details.data.summary.last_adjustment_date.slice(0, 10)} · {details.data.summary.last_adjustment_reason}</p>}
        {!area && <BetRunDelete key={run.id + ':delete:' + updates} run={run} path={path} stops={details.data.stops} onExpired={onExpired}
          onDeleted={result => {
            setNotice('Deleted ' + result.name + ' and ' + result.items + ' stops.')
            setSelected(''); rememberRun('')
            setUpdates(value => value + 1)
          }} />}
        <BetStopEditor key={run.id + ':' + updates + scope} path={path} area={area} versions={details.data.versions} rows={details.data.stops} onExpired={onExpired}
          onSaved={() => { setNotice('BET stop saved.'); setUpdates(value => value + 1) }} />
        {run.status === 'Published' && <BetRunState key={run.id + ':adjust:' + updates + scope + deferredEnabled} run={run} path={path}
          stops={details.data.stops} area={area} deferred={details.data.deferred_choices} onExpired={onExpired} onSaved={result => {
            setNotice(result.marked ? result.items + ' stops marked ' + result.marked + '. Dates unchanged.'
              : 'BET schedule adjusted. ' + result.items + ' selected stops moved.' +
              (result.deferred_added ? ' ' + result.deferred_added + ' deferred work orders assigned.' : ''))
            setUpdates(value => value + 1)
          }} />}
        <div className="download-row">
          {[['schedule', 'Schedule Excel', details.data.stops.length], ['history', 'Change Log Excel', details.data.history.length],
            ['daily', 'Daily Summary Excel', details.data.stops.length],
            ['deferred', 'Deferred WO Swaps Excel', deferredEnabled && details.data.stops.some(row => row.work_type === 'Deferred Work Order')]]
            .filter(([, , available]) => available).map(([key, label]) => <div key={key} className="filterbar">
              <a className="button" href={'/api/' + path + '?export=' + key + scope}><Download size={16} /> {label}</a>
              {reports.action(key,'pdf')}
            </div>)}
        </div>
        <Grid id="id" columns={{ schedule_date: 'Date', stop: 'Stop', store_number: 'Store', address: 'Address',
          city: 'City', team_name: 'Team', work_type: 'Work type', status: 'Status', notes: 'Notes' }}
          rows={details.data.stops.map(row => ({ ...row, schedule_date: row.schedule_date?.slice(0, 10) }))} />
        <details><summary>Daily BET schedule status</summary>
          <Grid id="key" columns={{ schedule_date: 'Date', team_name: 'Team', work_type: 'Work type', status: 'Status', Count: 'Stops' }}
            rows={details.data.daily.map((row, key) => ({ ...row, key, schedule_date: row.schedule_date?.slice(0, 10) }))} />
        </details>
        {!!details.data.history.length && <>
          <h3>Revision history</h3>
          <Grid id="revision" columns={{ revision: 'Revision', change_date: 'Date', adjustment_type: 'Adjustment', notes: 'Notes' }}
            rows={details.data.history.map(row => ({ ...row, change_date: row.change_date?.slice(0, 10) }))} />
        </>}
        {reports.center}
      </>}
    </>}
  </Panel>
}

export default function BetPlanning({ role, ...props }) {
  return <PlanningScope role={role} service="Brand Enhancement" onExpired={props.onExpired}>
    <WorkspacePlanning {...props} />
  </PlanningScope>
}

function WorkspacePlanning({ workspace, navigate, onExpired, initialRun, rememberRun }) {
  const today = new Date()
  const end = new Date(today)
  end.setDate(end.getDate() + 4)
  const [settings, setSettings] = useState({
    start: localDay(today), end: localDay(end), capacity: 2, direction: 'start center',
    weekdays, exclude_completed: true, include_unassigned: false,
  })
  const [team, setTeam] = useState('')
  const [manual, setManual] = useState(false)
  const [orders, setOrders] = useState({})
  const [editing, setEditing] = useState(false)
  const [period, setPeriod] = useState('Custom date range')
  const [crew, setCrew] = useState(1)
  const [draft, setDraft] = useState(null)
  const [showMap, setShowMap] = useState(false)
  const [name, setName] = useState('')
  const [notes, setNotes] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [notice, setNotice] = useState('')
  const [revision, setRevision] = useState(0)
  const path = 'workspaces/' + workspace + '/bet-planning'
  const options = useResource(path + '?' + new URLSearchParams({
    manual, 'exclude-completed': settings.exclude_completed, revision,
  }), onExpired, true)
  const selectedTeam = team || String(options.data?.teams[0]?.id ?? '')
  const area = options.data?.teams.find(row => String(row.id) === selectedTeam)
  const teamName = area?.team_name ?? ''
  const order = orders[selectedTeam] || []
  const params = { ...settings, team: Number(selectedTeam), capacity: Number(settings.capacity), ...(manual ? { manual: order } : {}) }

  const hasOrders = Object.values(orders).some(ids => ids.length)
  useDraftGuard(() => !!(name || notes || draft || editing || hasOrders))
  function discardable(dirty) {
    return !dirty || window.confirm('Discard affected BET route edits or schedule details?')
  }
  function invalidate() {
    setDraft(null); setConfirmed(false); setProblem(''); setNotice('')
  }

  function setting(key, value) {
    setSettings(previous => ({ ...previous, [key]: value,
      ...(key === 'start' && period === 'Through end of year' && value ? { end: value.slice(0, 4) + '-12-31' } : {}) }))
    invalidate()
  }

  const reports = scheduleReports(workspace,'betdraft',{recipe:params,version:draft?.signature,
    team:selectedTeam,start:settings.start,end:settings.end}, ['rows','stats',draft?.conflicts.length && 'conflicts',
    draft?.missing_coordinates.length && 'missing_coordinates'], !!draft && !busy && !editing)
  function changeOrder(ids) {
    setOrders(previous => ({ ...previous, [selectedTeam]: ids }))
    invalidate()
  }

  async function run(action) {
    setBusy(true); setProblem(''); setNotice('')
    try {
      if (action === 'draft') {
        setConfirmed(false)
        setDraft(await post(path + '/draft', params))
      } else if (action === 'publish') {
        const result = await post(path + '/publish', {
          ...params, confirm: confirmed, signature: draft.signature, name: name || teamName + ' · ' + settings.start, notes,
        })
        invalidate()
        setOrders(previous => {
          const remaining = { ...previous }
          if (manual) delete remaining[selectedTeam]
          return remaining
        })
        setName(''); setNotes('')
        setRevision(result.id)
        setNotice('Published ' + result.created + ' Brand Enhancement stops in schedule #' + result.id + '.')
      } else {
        const response = await fetch('/api/' + path + '/' + action, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...params, signature: draft?.signature }),
        })
        if (response.status === 401) { onExpired(); return }
        if (!response.ok) {
          const body = await response.json().catch(() => ({}))
          throw new Error(body.error || 'Could not export the draft.')
        }
        const url = URL.createObjectURL(await response.blob())
        const link = document.createElement('a')
        link.href = url
        link.download = action === 'manual-csv' ? 'brand_enhancement_manual_route.csv' :
          action === 'route-csv' ? 'brand_enhancement_draft_route.csv' : 'bet-draft.' + action
        link.click()
        window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setProblem(failure.message)
    } finally { setBusy(false) }
  }

  if (!options.data) return <Pending error={options.error} />
  const manualStores = options.data.stores
  return <>
    <ScheduleSteps service="BET" draft={draft} initialRun={initialRun} navigate={navigate}/>
    <Panel id="create" title="Build Brand Enhancement schedule" action={<Button destination="View Schedule" navigate={navigate}>View schedules</Button>}>
      {options.error && <Pending error={options.error} />}
      {!options.data.teams.length && <ScheduleSetup service="BET" navigate={navigate}/>}
      <details open><summary>BET settings</summary>
      <form onSubmit={event => { event.preventDefault(); run('draft') }}>
        <fieldset disabled={busy} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
        <div className="filterbar">
          <Select label="Brand Enhancement team" value={selectedTeam}
            options={options.data.teams.map(row => ({ value: String(row.id), label: row.team_name }))}
            onChange={value => { if (discardable(editing || name || notes)) {
              setTeam(value); setName(''); setNotes(''); invalidate()
            } }} />
          <Select label="Schedule period" value={period} options={['Custom date range', 'Through end of year']}
            onChange={value => {
              setPeriod(value)
              if (value === 'Through end of year' && settings.start) setting('end', settings.start.slice(0, 4) + '-12-31')
            }} />
          <label className="select-control">First work day <input required type="date" value={settings.start}
            onChange={e => setting('start', e.target.value)} /></label>
          <label className="select-control">Last work day <input required type="date" value={settings.end}
            onChange={e => { setPeriod('Custom date range'); setting('end', e.target.value) }} /></label>
          <label className="select-control">Crew size<input required type="number" min={1} max={20} value={crew}
            onChange={e => setCrew(e.target.value)} /></label>
          <label className="select-control">Stores per day <input required type="number" min={1} max={40} value={settings.capacity}
            onChange={e => setting('capacity', e.target.value)} /></label>
        </div>
        <details className="extra-tools">
          <summary>Advanced BET options · {manual?'Manual route':directionName(settings.direction)} · {settings.weekdays.join(', ')||'Select work days'}
            {!manual && settings.include_unassigned?' · Include unassigned':''}{settings.exclude_completed?' · Skip completed':' · Include completed'}
          <SectionHint title="Advanced BET options"/></summary>
          <ScheduleDefaults service="BET" options={options.data} settings={settings} locked={!!draft || editing || manual}
            apply={next=>{setSettings(previous=>({...previous,...next}));invalidate()}}/>
        <div className="filterbar">
          <Select label="Route direction" value={settings.direction} onChange={value => setting('direction', value)}
            options={options.data.directions.map(value => ({ value, label: directionName(value) }))} />
        </div>
        <fieldset><legend>Allowed work days</legend><div className="filterbar">{options.data.days.map(day => <label className="checkbox-row" key={day}>
          <input type="checkbox" checked={settings.weekdays.includes(day)} onChange={e => setting('weekdays',
            e.target.checked ? [...settings.weekdays, day] : settings.weekdays.filter(value => value !== day))} /> {day}
        </label>)}</div></fieldset>
        <div className="filterbar">
          <label className="checkbox-row"><input type="checkbox" checked={manual}
            onChange={e => { if (discardable(editing)) { setManual(e.target.checked); invalidate() } }} /> Build a manual map route</label>
          {!manual && <label className="checkbox-row"><input type="checkbox" checked={settings.include_unassigned}
            onChange={e => setting('include_unassigned', e.target.checked)} /> Include unassigned stores</label>}
          <label className="checkbox-row"><input type="checkbox" checked={settings.exclude_completed}
            onChange={e => { if (discardable(editing || hasOrders)) {
              setOrders({}); setting('exclude_completed', e.target.checked)
            } }} /> Exclude stores marked completed</label>
        </div>
        </details>
        <p>{area?.city || teamName} · Crew of {crew}. Stores per day sets the capacity for the entire crew.</p>
        <BetCapacity path={path} settings={settings} team={selectedTeam} revision={revision} onExpired={onExpired} />
        {editing && <p role="status">Apply or discard the pending stop edits before generating your draft.</p>}
        <Button type="submit" variant="primary" disabled={!selectedTeam || !settings.weekdays.length || (manual && !order.length) || editing || busy}>Generate BET draft</Button>
        </fieldset>
      </form>
      </details>
    </Panel>
    {manual && <BetRoute key={selectedTeam + ':' + settings.exclude_completed} stores={manualStores} order={order} changeOrder={changeOrder} path={path}
      team={Number(selectedTeam)} excluded={options.data.excluded}
      settings={settings} download={() => run('manual-csv')} busy={busy} onExpired={onExpired} onEditing={setEditing} />}
    {problem && <p role="alert">{problem}</p>}
    {notice && <p role="status">{notice}</p>}
    {draft && <Panel id="review" title="Review BET draft" action={reports.action('stats')}>
      <div className="stats-grid"><Stat label="Eligible stores" value={draft.stats.eligible} icon={CalendarDays} tone="blue" />
        <Stat label="Draft stops" value={draft.rows.length} icon={CalendarDays} tone="green" detail={settings.capacity + ' per day'} />
        <Stat label="Schedule days" value={new Set(draft.rows.map(row => row.schedule_date)).size} icon={CalendarDays} tone="teal" />
        <Stat label="Unscheduled" value={draft.stats.eligible - draft.rows.length} icon={CalendarDays} tone="orange" />
        <Stat label="Straight-line miles" value={draft.rows.reduce((sum, row) => sum + Number(row.distance_from_previous || 0), 0).toFixed(1)}
          detail="Between stops on the same day" icon={CalendarDays} tone="blue" />
        <Stat label="Draft finish" value={draft.rows.at(-1)?.schedule_date.slice(0, 10) || '—'} icon={CalendarDays} tone="green" />
      </div>
      {draft.stats.eligible > draft.rows.length && <p role="alert">The date range is too short for all selected stores. Only the listed stops will be published.</p>}
      {reports.heading('missing_coordinates')}
      {!!draft.missing_coordinates.length && <Grid rows={draft.missing_coordinates} columns={{ store_number: 'Store without coordinates', city: 'City', address: 'Address' }} />}
      {reports.heading('conflicts')}
      {!!draft.conflicts.length && <Grid rows={draft.conflicts} columns={{ store_number: 'Conflicting store', schedule_name: 'Saved schedule', schedule_date: 'Date', status: 'Status' }} />}
      <Grid rows={draft.rows.map(row => ({ ...row, schedule_date: row.schedule_date.slice(0, 10),
        day: new Date(row.schedule_date.slice(0, 10) + 'T12:00:00').toLocaleDateString('en-US', { weekday: 'long' }) }))}
        columns={{ schedule_date: 'Date', day: 'Day', sequence_number: 'Stop', store_number: 'Store', city: 'City',
          address: 'Address', status: 'Status', distance_from_previous: 'Straight-line miles from previous stop' }} />
      {!!draft.rows.length && <>
        <div className="download-row"><Button onClick={() => setShowMap(!showMap)}>{showMap ? 'Hide BET draft map' : 'Show BET draft map'}</Button>
          {['xlsx', 'pdf', 'csv', 'html'].map(format => <Button key={format} icon={Download} onClick={() => run(format)} disabled={busy}>
            {({ xlsx: 'Draft Excel', pdf: 'Draft PDF', csv: 'Full draft CSV', html: 'Draft map HTML' })[format]}</Button>)}
          <Button icon={Download} onClick={() => run('route-csv')} disabled={busy}>Draft route CSV</Button>
        </div>
        {showMap && <Suspense fallback={<Pending />}><p>Dashed lines show stop order, not driving directions.</p>
          <GeographicMap title="BET draft stops" stores={draft.rows.map((row, index) => ({
            ...row, id: row.store_id, routeOrder: index + 1,
          }))} numberFor={row => row.routeOrder}
          routes={[draft.rows.map(row => [row.longitude, row.latitude])]}
          describe={row => ['Stop ' + row.sequence_number, row.schedule_date.slice(0, 10)]} /></Suspense>}
        <div className="filterbar">
          <label className="select-control">Schedule name <input value={name} maxLength={200}
            placeholder={teamName + ' · ' + settings.start} onChange={e => setName(e.target.value)} /></label>
          <label className="select-control">Publish notes <input value={notes} maxLength={1000} onChange={e => setNotes(e.target.value)} /></label>
          <label className="checkbox-row"><input type="checkbox" checked={confirmed}
            onChange={e => setConfirmed(e.target.checked)} /> Confirm publishing the reviewed BET draft</label>
          <Button variant="primary" disabled={editing || busy || !confirmed || !!draft.conflicts.length} onClick={() => run('publish')}>Publish BET schedule</Button>
        </div>
      </>}
      {reports.center}
    </Panel>}
    <PublishedBet initialRun={initialRun} rememberRun={rememberRun} key={revision} workspace={workspace} revision={revision} onExpired={onExpired} />
  </>
}
