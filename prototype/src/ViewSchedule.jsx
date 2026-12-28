import { scheduleReports } from './ScheduleExports'
import {label, useEnabled} from './availability'
import React, { lazy, Suspense, useState } from 'react'
import { Activity, CalendarDays, Download } from 'lucide-react'
import { Button, focusTask, Panel, Select, Stat } from './ui'
import { Pending, post, useResource } from './live'
import { Grid, Pager } from './RecordTable'

const GeographicMap = lazy(() => import('./GeographicMap'))
const groups = { all: 'All-in-One', pmt: 'PMT', bet: 'Brand Enhancement', calibration: 'Calibration' }
const schedulerPages = { pmt: 'PMT Monthly Scheduler', bet: 'BET Scheduler', calibration: 'Calibration' }
const agendaColumns = { schedule_date: 'Date', day_of_week: 'Day', sequence_number: 'Stop', store_number: 'Store',
  technician: 'Technician', team_name: 'Team', address: 'Address', city: 'City', state: 'State', work_type: 'Service',
  status: 'Status', problem: 'Issue', completion_notes: 'Notes' }
const combinedColumns = { 'Store Number': 'Store', City: 'City', 'PMT Service Month': 'PMT month', 'PMT Service Date': 'PMT date',
  'PMT Technician': 'PMT technician', 'Brand Enhancement Date': 'BET date', 'Brand Enhancement Team': 'BET team',
  'Calibration Date': 'Calibration date', 'Calibration Technician': 'Calibration technician', 'Same-Day Overlap': 'Same-day overlap',
  Address: 'Address', State: 'State', ZIP: 'ZIP', Latitude: 'Latitude', Longitude: 'Longitude' }

function AgendaControls({ group, title, review, onChange, onDraft }) {
  const [term, setTerm] = useState(review.search || '')
  return <form className="filterbar agenda-search" onSubmit={e => { e.preventDefault(); onChange({ ...review, search: term.trim() }) }}>
    <label className="select-control">Search {title}<input value={term} onChange={e => {
      setTerm(e.target.value); onDraft?.(e.target.value.trim())
    }}
      maxLength={120} placeholder="Store, address or owner" /></label>
    <Select label={'Sort ' + title} value={review.order || ''} options={[
      { value: '', label: 'Original order' }, { value: 'store', label: 'Store number' }, { value: 'city', label: 'City' },
      { value: 'state', label: 'State' }, { value: 'owner', label: group === 'bet' ? 'Team' : group === 'all' ? 'PMT' : 'Technician' },
      ...(group === 'all' ? [] : [{ value: 'date', label: 'Date' }, { value: 'status', label: 'Status' }]),
    ]} onChange={order => onChange({ ...review, order, descending: !!order && review.descending === true })} />
    <label className="checkbox-row"><input type="checkbox" disabled={!review.order} checked={!!review.descending}
      onChange={e => onChange({ ...review, descending: e.target.checked })} />Descending</label>
    <Button type="submit" variant={term.trim() !== (review.search || '') ? 'primary' : 'secondary'}>Search {title}</Button>
    <Button type="button" onClick={() => { setTerm(''); onDraft?.(''); onChange({}) }}>Reset {title} search and sort</Button>
  </form>
}

function dateText(date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 10)
}

function ScheduleProgress({ summary, service, reports }) {
  const [view, setView] = useState('owner')
  const key = view === 'day' ? 'dates' : 'owners'
  const data = summary[key].map(row => ({ ...row, label: row.schedule_date || row.technician || row.team_name,
    completion: (row.completion_rate * 100).toFixed(1) + '%' }))
  return <Panel title="Schedule progress" action={reports.action(key)} subtitle="Completion uses recorded Completed stops in the selected filters.">
    <div className="filterbar" role="group" aria-label="Progress view">
      <Button aria-pressed={view === 'owner'} variant={view === 'owner' ? 'primary' : 'secondary'}
        onClick={() => setView('owner')}>{service === 'bet' ? 'By team' : 'By technician'}</Button>
      <Button aria-pressed={view === 'day'} variant={view === 'day' ? 'primary' : 'secondary'}
        onClick={() => setView('day')}>By date</Button>
    </div>
    <Grid id="label" columns={{ label: view === 'day' ? 'Date' : service === 'bet' ? 'Team' : 'Technician',
      stops: 'Stops', completed: 'Completed', issues: 'Issues', completion: 'Completion' }} rows={data} />
  </Panel>
}

function ServiceProgress({ rows, service, reports }) {
  const bet = service === 'bet'
  const columns = { owner: bet ? 'Team' : 'Technician', stops: 'Stops', completed: 'Completed',
    not_completed: 'Not completed', exceptions: 'Exceptions',
    ...(bet ? { rain_delays: 'Rain delays', needs_rescheduled: 'Needs rescheduling',
      rescheduled: 'Rescheduled', overdue_scheduled: 'Past scheduled without completion' } : {}),
    completion: 'Recorded completion' }
  const totals = rows.reduce((sum, row) => ({
    stops: sum.stops + row.stops, completed: sum.completed + row.completed, exceptions: sum.exceptions + row.exceptions,
  }), { stops: 0, completed: 0, exceptions: 0 })
  return <Panel title="Workspace service progress" action={reports.action("service")} subtitle="Current schedules across all dates. Completion uses recorded results.">
    <div className="stats-grid">
      <Stat label="Scheduled stops" value={totals.stops} icon={CalendarDays} tone="blue" />
      <Stat label="Recorded completions" value={totals.completed} icon={Activity} tone="green" />
      <Stat label="Schedule exceptions" value={totals.exceptions} icon={Activity} tone="orange" />
    </div>
    <Grid id="owner" columns={columns} rows={rows.map(row => ({
      ...row, completion: (row.completed * 100 / row.stops).toFixed(1) + '%',
    }))} />
  </Panel>
}

function PMTRunRegister({ workspace, onExpired }) {
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [term, setTerm] = useState('')
  const base = 'workspaces/' + workspace + '/published-schedules'
  const runs = useResource(base, onExpired)
  const [selection, setSelection] = useState('')
  const run = runs.data?.find(item => String(item.id) === selection) ?? runs.data?.[0]
  const path = run ? base + '/' + run.id + '?variant=run-register' : null
  const preview = useResource(path && path + '&' + new URLSearchParams({ page, search }), onExpired)
  const columns = Object.fromEntries(['Service Month', 'Schedule Date', 'Day', 'Stop Number', 'Technician',
    'Store', 'Address', 'City', 'State', 'ZIP', 'Status', 'Cycle', 'Notes'].map(column => [column, column]))
  const reports = scheduleReports(workspace, 'pmthistory', {run:run?.id, search}, ['register'], !!preview.data)
  return <Panel title="Published PMT runs" action={reports.action('register')} subtitle="Review and export a complete saved run, including historical runs.">
    {!runs.data ? <Pending error={runs.error} /> : !run ? <p>No published runs are available.</p> : <>
      <div className="filterbar">
        <Select label="PMT run" value={String(run.id)}
          options={runs.data.map(item => ({ value: String(item.id), label: '#' + item.id + ' · ' + item.run_name + ' · ' + item.status }))}
          onChange={id => { setSelection(id); setPage(1); setTerm(''); setSearch('') }} />
        <div className="download-row">{[['xlsx', 'Excel'], ['csv', 'CSV']].map(([format, label]) =>
          <a key={format} className="button" href={'/api/' + path + '&format=' + format}>
            <Download size={16} /> Export PMT run {label}
          </a>)}</div>
      </div>
      <p>{run.cycle_start} – {run.cycle_end} · Saved totals · {run.store_count ?? '—'} stores · {run.technician_count ?? '—'} technicians</p>
      <form className="filterbar" onSubmit={e => { e.preventDefault(); setSearch(term.trim()); setPage(1) }}>
        <label className="select-control">Find saved stops<input value={term} maxLength={120} placeholder="Store, PMT, address or notes"
          onChange={e => setTerm(e.target.value)} /></label>
        <Button type="submit">Search run</Button>
        <Button type="button" onClick={() => { setTerm(''); setSearch(''); setPage(1) }}>Reset run preview</Button>
      </form>
      {!preview.data ? <Pending error={preview.error} /> : <>
        <p>{preview.data.rows.length} of {preview.data.total} {search ? 'matching' : 'saved'} stops shown. Downloads include the entire selected run.</p>
        <Grid id="previewId" columns={columns} rows={preview.data.rows.map((row, index) => ({ ...row, previewId: index }))} />
        {preview.data.total > 25 && <Pager page={page} total={preview.data.total} setPage={setPage} allowJump />}
      </>}
    </>}
  </Panel>
}

export default function ViewSchedule({ workspace, role, navigate, onExpired, initial, rememberView, keepView }) {
  const [managed, setManaged] = useState(Boolean(initial?.managed))
  React.useEffect(() => { if(managed) rememberView?.('managed') }, [managed, rememberView])
  return <>
    {['Manager', 'Admin'].includes(role) && <div className="filterbar" role="group" aria-label="Schedule scope">
      <Button aria-pressed={!managed} onClick={() => setManaged(false)}>Workspace schedule</Button>
      <Button aria-pressed={managed} onClick={() => setManaged(true)}>Managed areas</Button>
    </div>}
    {managed ? <ManagedSchedule onExpired={onExpired} preset={initial?.schedule} /> :
      <WorkspaceSchedule rememberView={rememberView} keepView={keepView} workspace={workspace} navigate={navigate} onExpired={onExpired} initial={initial} />}
  </>
}

export function ManagedSchedule({ onExpired, fixedGroup = '', scope = {}, preset }) {
  const start = new Date()
  start.setDate(start.getDate() - (start.getDay() + 6) % 7)
  const end = new Date(start)
  end.setDate(end.getDate() + 6)
  const [filters, setFilters] = useState({ start: dateText(start), end: dateText(end), work_type: fixedGroup, status: '', ...preset })
  const [page, setPage] = useState(1)
  const change = (field, value) => { setFilters(current => ({ ...current, [field]: value })); setPage(1) }
  const path = 'managed-schedules'
  const { data, error } = useResource(path + '?' + new URLSearchParams({ ...scope, ...filters, page }), onExpired)
  const columns = { 'Managed Area': 'Managed area', schedule_date: 'Date', work_type: 'Work group', status: 'Status',
    team: 'Team', technician: 'Technician', store_number: 'Store', city: 'City', state: 'State',
    sequence_number: 'Stop', completion_notes: 'Notes' }
  const summary = data?.totals.brand || data?.totals.calibration
  const reports = scheduleReports(undefined,'managedschedule',{...scope,...filters},
    ['schedule','breakdown',summary && 'progress'], !!data)
  return <Panel action={reports.action('schedule')} title={fixedGroup ? 'Managed ' + fixedGroup + ' schedules' : 'Managed schedule'} subtitle="Review planned work across managed areas.">
    <div className="filterbar">
      <label className="select-control">Start date<input type="date" value={filters.start} onChange={e => change('start', e.target.value)} /></label>
      <label className="select-control">End date<input type="date" value={filters.end} onChange={e => change('end', e.target.value)} /></label>
      {!fixedGroup && <Select label="Work group" value={filters.work_type} onChange={value => change('work_type', value)}
        options={[{ label: 'All work groups', value: '' }, 'Brand Enhancement', 'PMT', 'Calibration']} />}
      <Select label="Status" value={filters.status} onChange={value => change('status', value)}
        options={[{ label: 'All statuses', value: '' }, 'Scheduled or in progress', 'Scheduled', 'In Progress', 'Completed', 'Needs Rescheduled', 'Not Completed', 'Rescheduled', 'Rain Delay', 'Skipped', 'Cancelled']} />
      {data?.total > 0 && ['xlsx', 'csv'].map(format => <a key={format} className="button secondary"
        href={'/api/' + path + '?' + new URLSearchParams({ ...scope, ...filters, format })}>Download {format === 'xlsx' ? 'Excel' : 'CSV'}</a>)}
    </div>
    {!data ? <Pending error={error} /> : <>
      {!!data.totals.unavailable.length && <p role="status">Schedule unavailable for {data.totals.unavailable.join(', ')}.</p>}
      {summary && reports.heading('progress')}
      {summary && <div className="stats-grid" aria-label={filters.work_type + ' progress across managed areas'}>
        {Object.entries({ today: 'Scheduled today', completed: 'Completed this week', remaining: 'Remaining this week', delayed: 'Delayed or needs rescheduling' })
          .map(([key, label]) => <Stat key={key} label={label} value={summary[key] ?? '—'} icon={Activity} tone={key === 'delayed' ? 'orange' : 'blue'} />)}
      </div>}
      <div className="stats-grid">
        <Stat label="Schedule items" value={data.total} icon={CalendarDays} tone="mint" />
        {Object.entries({ completed: 'Completed', reschedule: 'Needs rescheduling', areas: 'Managed areas' })
          .map(([key, label]) => <Stat key={key} label={label} value={data.totals[key]} icon={Activity} tone="blue" />)}
      </div>
      <Grid columns={columns} rows={data.rows.map(row => ({ ...row, schedule_date: row.schedule_date?.slice(0, 10) }))} />
      <div className="pagination"><span>Page {page}</span><div>
        <Button disabled={page === 1} onClick={() => setPage(value => value - 1)}>Previous</Button>
        <Button disabled={page * 25 >= data.total} onClick={() => setPage(value => value + 1)}>Next</Button>
      </div></div>
      {reports.heading('breakdown')}
      <Grid columns={{ 'Managed Area': 'Managed area', work_type: 'Work group', status: 'Status', Count: 'Stops' }} rows={data.totals.breakdown} />
      {reports.center}
    </>}
  </Panel>
}

function PastStops({ base, group, refresh, onExpired, reports }) {
  const [review, setReview] = useState(null)
  const [selected, setSelected] = useState([])
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  async function load(page, save = false) {
    setBusy(true); setError(''); setNotice('')
    try {
      const result = await post(base + '/past', { group, page,
        ...(save ? { selected, confirmed, version: review.version } : {}) })
      if (save) {
        setNotice(result.completed === 1 ? '1 stop marked completed.' : result.completed + ' stops marked completed.')
        setReview(null)
        refresh()
      } else setReview({ ...result, page })
    } catch (failure) {
      setReview(null)
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally {
      setBusy(false); setSelected([]); setConfirmed(false)
    }
  }
  return <details className="panel">
    <summary>Review past {groups[group]} stops</summary>
    {reports.action('past')}
    <p>Across all dates and teams in this workspace. Only published stops before today marked Scheduled or In Progress without rain delays appear. Review deferred orders separately.</p>
    <Button disabled={busy} onClick={() => load(1)}>Check past stops</Button>
    {busy && <p role="status">Checking stops…</p>}
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {review && <>
      <div className="filterbar">
        <Button disabled={busy || review.page === 1} onClick={() => load(review.page - 1)}>Previous stops</Button>
        <span>Page {review.page} · {selected.length} selected</span>
        <Button disabled={busy || !review.more} onClick={() => load(review.page + 1)}>Next stops</Button>
      </div>
      {!review.rows.length ? <p>No past stops on this page.</p> : <>
        <Grid rows={review.rows} id="id" columns={{date:'Date', plan:'Plan', order:'Stop', store:'Store',
          technician:'Technician', team:'Team', status:'Status', notes:'Notes'}}
          action={row => <input type="checkbox" disabled={busy} aria-label={'Complete stop ' + row.order + ' at ' + row.store}
            checked={selected.includes(row.id)} onChange={event => {
              setSelected(event.target.checked ? [...selected,row.id] : selected.filter(id => id !== row.id))
              setConfirmed(false)
            }} />} />
        <label className="checkbox-row"><input type="checkbox" disabled={busy || !selected.length}
          checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />I verified the selected work was completed</label>
        <Button variant="primary" disabled={busy || !confirmed || !selected.length}
          onClick={() => load(review.page,true)}>Complete selected stops</Button>
      </>}
    </>}
  </details>
}

function WorkspaceSchedule({ workspace, navigate, onExpired, initial, rememberView, keepView }) {
  const enabled=useEnabled()
  const today = new Date()
  const monday = new Date(today)
  monday.setDate(today.getDate() - (today.getDay() + 6) % 7)
  const sunday = new Date(monday)
  sunday.setDate(monday.getDate() + 6)
  const weeks = { start: dateText(monday), end: dateText(sunday) }
  const year = { start: today.getFullYear() + '-01-01', end: today.getFullYear() + '-12-31' }
  const [group, setGroup] = useState(initial?.group || 'all')
  const day = {start:dateText(today), end:dateText(today)}
  const [range, setRange] = useState(initial?.range || (initial?.today ? day : year))
  const [keepDates, setKeepDates] = useState(initial?.keepDates ?? Boolean(initial?.range || initial?.today))
  const explicitDates = React.useRef(initial?.explicitDates ?? false)
  const [filters, setFilters] = useState(initial?.agendaFilters || { status: '', employee: initial?.employee || '', team: initial?.team || '', problems: false, active: false })
  const [map, setMap] = useState(initial?.map || false)
  const [page, setPage] = useState(initial?.number || 1)
  const groupIsAll = group === 'all'
  const base = 'workspaces/' + workspace + '/schedule-view'
  const [revision, setRevision] = useState(0)
  const [review, setReview] = useState(initial?.review || {})
  const [draftSearch, setDraftSearch] = useState(initial?.review?.search || '')
  React.useEffect(()=>{
    rememberView(group,undefined,{...range,employee:filters.employee,team:filters.team})
    keepView({workspace,page:'View Schedule',group,range,keepDates,explicitDates:explicitDates.current,agendaFilters:filters,map,number:page,review})
  },[rememberView,keepView,workspace,group,range,keepDates,filters,map,page,review])
  const unapplied = draftSearch !== (review.search || '')
  const query = { group, ...range, ...filters, ...review, revision }
  const { data, error } = useResource(base + '?' + new URLSearchParams(query), onExpired)
  const rows = (data?.rows ?? []).map((row, index) => groupIsAll ? {
    ...row, id: index + 1, store_number: row['Store Number'], latitude: row.Latitude, longitude: row.Longitude,
  } : { ...row, schedule_date: row.schedule_date?.slice(0, 10) })
  const setFilter = (key, value) => { setFilters(previous => ({ ...previous, [key]: value })); setPage(1) }
  function chooseRange(period) {
    if (!explicitDates.current) setKeepDates(true)
    setRange(period)
    setPage(1)
  }
  const setDate = (key, value) => {
    if (value) chooseRange(previous => ({ ...previous, [key]: value }))
  }
  const selectWeek = (offset, anchor = range.start) => {
    const start = new Date(anchor + 'T12:00:00')
    start.setDate(start.getDate() - (start.getDay() + 6) % 7 + offset * 7)
    const end = new Date(start)
    end.setDate(start.getDate() + 6)
    chooseRange({ start: dateText(start), end: dateText(end) })
  }
  const [exceptionReview, setExceptionReview] = useState({})
  const reports = scheduleReports(workspace,'agenda',{...query, exceptions:exceptionReview[group] || {}},
    groupIsAll ? ['list'] : ['list','owners','dates','service',data?.projection && 'projection',
      data?.bet_status && 'outlook','exceptions', group !== 'pmt' && 'past'], !!data && !unapplied)
  const mapStores = rows.filter(row => Number.isFinite(row.latitude) && Number.isFinite(row.longitude))
  return <>
    <h1>All Schedules</h1>
    <Panel className="agenda-options" title="Schedule view" subtitle="Compare all services by store or choose one service to see individual stops.">
      <div className="filterbar form-fields">
        <Select label="Schedule group" value={group} options={Object.entries(groups).map(([value, label]) => ({ value, label }))}
          onChange={value => {
            setGroup(value); setPage(1); setReview({}); setDraftSearch('')
            if (!keepDates) setRange(value === 'all' ? year : weeks)
            setFilters({ status: '', employee: '', team: '', problems: false, active: false })
          }} />
        <label className="select-control">Start date <input type="date" value={range.start} onChange={e => setDate('start', e.target.value)} /></label>
        <label className="select-control">End date <input type="date" value={range.end} onChange={e => setDate('end', e.target.value)} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={keepDates} onChange={e => {
          explicitDates.current=true
          setKeepDates(e.target.checked)
        }} />
          Keep dates across services</label>
      </div>
      <div className="help-actions" role="group" aria-label="Agenda dates">
        {!groupIsAll && <Button onClick={() => selectWeek(-1)}>Previous week</Button>}
        {Object.entries({Today:day, 'This week':weeks, 'This year':year}).map(([title,period])=>
          <Button key={title} aria-pressed={range.start===period.start && range.end===period.end}
            onClick={()=>chooseRange(period)}>{title}</Button>)}
        {!groupIsAll && <Button onClick={() => selectWeek(1)}>Next week</Button>}
      </div>
      <div className="filterbar">
        {groupIsAll ? <label className="checkbox-row"><input type="checkbox" checked={filters.active} onChange={e => setFilter('active', e.target.checked)} />
          Include all active stores</label> : <>
          <Select label="Status" value={filters.status} options={[{ value: '', label: 'All statuses' }, ...(data?.filters.status ?? [])]}
            onChange={value => setFilter('status', value)} />
          <Select label="Technician" value={filters.employee} options={[{ value: '', label: 'All technicians' }, ...(data?.filters.employee ?? [])]}
            onChange={value => setFilter('employee', value)} />
          <Select label="Team" value={filters.team} options={[{ value: '', label: 'All teams' }, ...(data?.filters.team ?? [])]}
            onChange={value => setFilter('team', value)} />
          <label className="checkbox-row"><input type="checkbox" checked={filters.problems}
            onChange={e => setFilter('problems', e.target.checked)} /> Schedule problems only</label>
        </>}
        <Button onClick={() => setMap(!map)}>{map ? 'Hide schedule map' : 'Show schedule map'}</Button>
      </div>
      <AgendaControls key={group} title="agenda" group={group} review={review} onDraft={setDraftSearch}
        onChange={v => { setPage(1); setReview(v) }} />
      {unapplied && <p role="status">Apply or reset the agenda search before downloading this schedule.</p>}
      <div className="filterbar" role="group" aria-label="Related workflows">
        {data && !unapplied && (rows.length
          ? <Button variant="primary" onClick={()=>focusTask(document.getElementById('agenda-list'))}>
            View {rows.length} {groupIsAll ? (rows.length===1?'store':'stores') : (rows.length===1?'stop':'stops')}</Button>
          : <p role="status">No {groupIsAll?'stores':'stops'} match. Try other dates or clear your filters.</p>)}
        {schedulerPages[group] && <Button variant="secondary" destination={schedulerPages[group]} navigate={navigate}>
          Open {label(schedulerPages[group])}
        </Button>}
        <Button variant="secondary" destination="Areas & Maps" navigate={navigate}>Open Areas &amp; Assignments</Button>
      </div>
    </Panel>
    {!data ? <Pending error={error} /> : <>
      <div className="stats-grid">
        <Stat label={groupIsAll ? 'Stores in view' : 'Stops in view'} value={rows.length} icon={CalendarDays} tone="green" />
        {(groupIsAll ? [['PMT stores', 'pmt'], ['BET stores', 'bet'], ['Calibration stores', 'calibration']] :
          [['Completed stops', 'completed'], ['Schedule issues', 'problems']]).map(([label, key], index) =>
          <Stat key={key} label={label} value={data.totals[key]} icon={Activity} tone={['blue', 'orange', 'teal'][index]} />)}
      </div>
      {!groupIsAll && <ScheduleProgress key={group} summary={data.filtered_progress} reports={reports} service={group} />}
      {data.progress && <ServiceProgress reports={reports} rows={data.progress} service={group} />}
      {data.bet_status && <Panel title="BET status outlook" action={reports.action('outlook')} subtitle={'Current stops from ' + data.bet_status.week_start + ' onward.'}>
        <div className="stats-grid">
          {[['scheduled', 'Scheduled', 'blue'], ['completed', 'Completed', 'green'],
            ['not_completed', 'Not completed', 'orange'], ['rain_delays', 'Rain delays', 'teal'],
            ['needs_rescheduled', 'Needs rescheduling', 'orange'], ['rescheduled', 'Rescheduled', 'blue']]
            .map(([key, label, tone]) => <Stat key={key} label={label} value={data.bet_status[key]} icon={CalendarDays} tone={tone} />)}
        </div>
      </Panel>}
      {data.projection && <Panel title="Year-end projection" action={reports.action('projection')} subtitle="Unscheduled counts active assigned stores with no recorded completion on current schedules and no planned stop from today through December. Agenda filters do not change these workspace totals.">
        <div className="stats-grid">
          <Stat label="Active assigned stores" value={data.projection.active_stores} icon={Activity} tone="green" />
          <Stat label="Scheduled by year end" value={data.projection.scheduled_by_year_end} icon={CalendarDays} tone="blue" />
          <Stat label="Unscheduled projection" value={data.projection.unscheduled} icon={Activity} tone="orange" />
          <Stat label="Current finish date" value={data.projection.current_finish_date?.slice(0, 10) ?? 'Unavailable'} icon={CalendarDays} tone="teal" />
        </div>
      </Panel>}
      {map && <Panel title="Store locations"><Suspense fallback={<Pending />}>
        <GeographicMap title="Schedule store locations" stores={mapStores}
          fitKey={group + ':' + range.start + ':' + range.end}
          describe={row => [row.address || row.Address, row.city || row.City, row.schedule_date || row['PMT Service Month'],
            row.technician || row.team_name || row['PMT Technician'], row['Brand Enhancement Team'], row['Calibration Technician'],
            row.status || row['Same-Day Overlap']].filter(Boolean)} />
      </Suspense></Panel>}
      <Panel id="agenda-list" title={groups[group] + ' schedule'} subtitle={range.start+' to '+range.end+(review.search?' · Search · '+review.search:'')}
        action={groupIsAll ? reports.action('list','pdf') : null}>
        {!unapplied && <div className="download-row">{(groupIsAll ? ['csv', 'xlsx'] : ['csv', 'xlsx', 'pdf']).map(format =>
          <a key={format} className="button" href={'/api/' + base + '?' + new URLSearchParams({ ...query, format })}>
            <Download size={16} /> {({ csv: 'CSV', xlsx: 'Excel', pdf: 'PDF' })[format]}
          </a>)}</div>}
        <Grid columns={groupIsAll ? combinedColumns : agendaColumns} id="id" rows={rows.slice((page - 1) * 25, page * 25)}
          action={!groupIsAll && enabled(schedulerPages[group]) ? row=>row.editor_id
            ? <Button onClick={()=>navigate(schedulerPages[group],row.editor_id,{route:{
                employee:row.employee_id?String(row.employee_id):'',month:row.schedule_date.slice(0,7),
              }})}>Manage run #{row.editor_id}</Button> : 'View only' : undefined}/>
        <Pager page={page} total={rows.length} setPage={setPage} allowJump />
      </Panel>
    </>}
    {['bet','calibration'].includes(group) && <PastStops reports={reports} key={base+group} base={base} group={group} onExpired={onExpired}
      refresh={() => { setPage(1); setRevision(n => n + 1) }} />}
    {!groupIsAll && <ScheduleExceptions reports={reports} review={exceptionReview[group] || {}}
      setReview={value=>setExceptionReview({...exceptionReview,[group]:value})} key={group+revision} base={base} group={group} onExpired={onExpired} />}
    {group === 'pmt' && enabled('Published schedules') && <PMTRunRegister key={workspace} workspace={workspace} onExpired={onExpired} />}
    {reports.center}
  </>
}

function ScheduleExceptions({ base, group, onExpired, reports, review, setReview }) {
  const [open, setOpen] = useState(false)
  const [page, setPage] = useState(1)
  const { data, error } = useResource(open ? base + '?' + new URLSearchParams({ group, exceptions: 'true', ...review }) : null, onExpired)
  const rows = data?.rows ?? []
  return <Panel title="Schedule exception register" action={reports.action('exceptions')} subtitle="Review up to 1,000 recent issues for this service across all dates.">
    <Button aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Hide exception register' : 'Show exception register'}</Button>
    <div hidden={!open}><AgendaControls title="exceptions" group={group} review={review}
      onChange={v => { setPage(1); setReview(v) }} /></div>
    {open && (!data ? <Pending error={error} /> : <>
      <Grid id="id" columns={agendaColumns}
        rows={rows.slice((page - 1) * 25, page * 25).map(row => ({ ...row, schedule_date: row.schedule_date?.slice(0, 10) }))} />
      <div className="pagination"><span>Page {page}</span><div>
        <Button disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button>
        <Button disabled={page * 25 >= rows.length} onClick={() => setPage(page + 1)}>Next</Button>
      </div></div>
    </>)}
  </Panel>
}
