import {Impact} from './DirectorySummary'
import {useEnabled} from './availability'
import {usePageState} from './everyday'
import {SectionActions, SectionCenter, catalogSections} from './SectionExports'
import React, { useEffect, useState } from 'react'
import { CalendarDays, Download, Plus } from 'lucide-react'
import { Button, Panel, SavedNotice, Stat } from './ui'
import { Pending, post, useResource } from './live'
import { useDraftGuard } from './draftGuard'
import { Grid } from './RecordTable'

const isoDay = value => value.slice(0, 10)
function localDay() {
  const today = new Date()
  return isoDay(new Date(today.getTime() - today.getTimezoneOffset() * 60_000).toISOString())
}
function initialFilters() {
  const end = localDay()
  return { start: end.slice(0, 7) + '-01', end, employee: '', category: '', status: '' }
}
function blank() {
  const day = localDay()
  return { employee_id: '', event_type: '', status: '', event_date: day, end_date: day, approved_by: '', notes: '' }
}
const tabs = ['Calendar & List', 'Add Event', 'Employee Summary', 'Monthly Report', 'Import / Export']
const columns = { employee: 'Employee', team_name: 'Team', event_type: 'Type', event_date: 'Starts', end_date: 'Ends', days: 'Days in range', status: 'Status', approved_by: 'Approved by', notes: 'Notes' }

function Field({ label, children }) {
  return <label>{label}{children}</label>
}

function Choices({ label, value, onChange, items, empty, required=false, invalid=false }) {
  return <Field label={label}><select aria-label={label} value={value} onChange={e => onChange(e.target.value)}
    aria-required={required || undefined} aria-invalid={invalid || undefined} required={!empty}>
    {empty && <option value="">{empty}</option>}
    {items.map(item => <option key={item.id ?? item} value={item.id ?? item}>{item.full_name ?? item}</option>)}
  </select></Field>
}

function Calendar({ rows, start, end }) {
  const from = new Date(start + 'T00:00:00Z')
  const to = new Date(end + 'T00:00:00Z')
  const days = []
  for (const date = new Date(from); date <= to; date.setUTCDate(date.getUTCDate() + 1)) {
    const key = isoDay(date.toISOString())
    days.push({ key, weekday: date.getUTCDay() })
  }
  return <div className="attendance-calendar" aria-label="Employee availability">
    {days.map(({ key, weekday }, index) => <article key={key} style={index === 0 ? { gridColumnStart: weekday + 1 } : undefined}>
      <strong>{new Date(key + 'T00:00:00Z').toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC' })}</strong>
      {rows.filter(row => isoDay(row.event_date) <= key && isoDay(row.end_date || row.event_date) >= key)
        .map(row => <span key={row.id}>{row.employee} · {row.event_type}</span>)}
    </article>)}
  </div>
}

const views = ['calendar','add','summary','monthly','exports']
export default function Attendance({ workspace, role, onExpired, initial, rememberView, navigate }) {
  const [tab, setTab] = useState(initial?.managed && ['Manager', 'Admin'].includes(role)
    ? 'Managed areas' : tabs[views.indexOf(initial?.view)] || tabs[0])
  const [calendar, setCalendar] = useState(false)
  const [filters, setFilters] = usePageState('attendance',() => !initial?.managed && initial?.start && initial?.end
    ? {...initialFilters(),start:initial.start,end:initial.end} : initialFilters())
  const [managedRange, setManagedRange] = useState(() => initial?.managed && initial?.start && initial?.end
    ? {start:initial.start,end:initial.end} : undefined)
  const [month, setMonth] = useState(() => initial?.month || localDay().slice(0, 7))
  const reporting = tab === tabs[2] || tab === tabs[3]
  useEffect(() => {
    if (tab === 'Managed areas') {
      rememberView?.('managed', undefined, managedRange)
      return
    }
    rememberView?.(views[tabs.indexOf(tab)], undefined, reporting ? {month} :
      tab === tabs[0] && filters.start <= filters.end ? {start:filters.start,end:filters.end} : undefined)
  }, [tab, reporting, month, filters.start, filters.end, rememberView, managedRange])
  const enabled=useEnabled()
  const [form, setForm] = useState(()=>({...blank(),employee_id:initial?.employee || ''}))
  const [original, setOriginal] = useState(form)
  const dirty = Object.keys(original).some(key => String(original[key] ?? '') !== String(form[key] ?? ''))
  useDraftGuard(() => dirty)
  const [revision, refresh] = useState(0)
  const [feedback, setFeedback] = useState(null)
  const [checked, setChecked] = useState(false)
  const [endEdited, setEndEdited] = useState(false)
  const missing = [!form.employee_id && 'employee', !form.event_type && 'event type', !form.status && 'status'].filter(Boolean)
  const [busy, setBusy] = useState(false)
  const [removing, setRemoving] = useState(false)
  const base = 'workspaces/' + workspace + '/attendance'
  const needsEvents = tab === tabs[0] || tab === tabs[1]
  const { data, error, pending } = useResource(needsEvents ? base + '?' + new URLSearchParams({ ...filters, revision }) : null, onExpired, true)
  const report = useResource(reporting ? base + '/report?' + new URLSearchParams({ month, revision }) : null, onExpired)
  const field = key => value => {
    setFeedback(null)
    if (key==='end_date') setEndEdited(true)
    setForm(previous => ({ ...previous, [key]: value,
      ...(key==='event_date' && value && !previous.id && !endEdited ? {end_date:value} : {}) }))
  }
  const filter = key => value => setFilters(previous => ({ ...previous, [key]: value }))

  function resetForm(row) {
    const next = row ? { ...row, approved_by: row.approved_by || '', notes: row.notes || '',
      event_date: isoDay(row.event_date), end_date: isoDay(row.end_date || row.event_date) } : blank()
    setOriginal(next)
    setForm(next)
    setEndEdited(false)
    setChecked(false)
    setFeedback(null)
    setRemoving(false)
  }

  function switchTab(name) {
    setRemoving(false)
    setTab(name)
  }

  function openForm(row) {
    if (dirty && form.id !== row?.id && !window.confirm('Discard unsaved attendance changes and open a different entry?')) return
    if (!dirty || form.id !== row?.id) resetForm(row)
    switchTab(tabs[1])
  }

  function cancel() {
    if (dirty && !window.confirm('Discard unsaved attendance changes?')) return
    resetForm()
    switchTab(tabs[0])
  }

  async function persist(remove = false) {
    setBusy(true)
    setFeedback(null)
    try {
      await post(base + (form.id ? '/' + form.id : ''), remove
        ? { version: form.version, remove: true, confirm: true } : { ...form, employee_id: Number(form.employee_id) })
      // A valid long leave can exceed the attendance register's 370-day query limit.
      const longLeave = Date.parse(form.end_date)-Date.parse(form.event_date)>370*86400000
      const range = {start:form.event_date,end:longLeave ? form.event_date : form.end_date}
      if (!remove) setFilters({ ...initialFilters(), ...range })
      const employee = data.employees.find(item=>String(item.id)===String(form.employee_id))
      resetForm()
      refresh(value => value + 1)
      setFeedback({ message: remove ? 'Attendance entry removed.' : 'Attendance entry saved.',
        detail:[employee?.full_name,form.event_type,form.status,form.event_date===form.end_date ? form.event_date : form.event_date+' to '+form.end_date].filter(Boolean).join(' · '),
        employee:form.employee_id, check:!['cancelled','canceled','denied'].includes(form.status.toLowerCase()),
        range:remove ? null : range, longLeave:!remove && longLeave })
      setTab(tabs[0])
    } catch (err) {
      if (err.status === 401) onExpired()
      else setFeedback({ message: err.message, error: true })
    } finally {
      setBusy(false)
    }
  }

  const sections = ['Manager', 'Admin'].includes(role) ? [...tabs, 'Managed areas'] : tabs
  return <>
    <h1>Call-Off &amp; PTO</h1>
    <p>Record an attendance event to update availability. Review any required schedule adjustments separately in the scheduler.</p>
    <nav className="attendance-tabs" aria-label="Attendance sections">
      {sections.map(name => <Button key={name} aria-pressed={tab === name} variant={tab === name ? 'primary' : 'secondary'}
        disabled={busy} onClick={() => name === tabs[1] && !dirty ? openForm() : switchTab(name)}>
        {name === tabs[1] && dirty && form.id ? 'Resume edit' : name}</Button>)}
    </nav>
    {dirty && tab !== tabs[1] && <p className="panel" role="status">
      {form.id ? 'Unsaved changes for ' + original.employee + ' · ' + original.event_date + '. Select Resume edit to continue.'
        : 'Unsaved attendance entry. Select Add Event to continue.'}
    </p>}
    {feedback && !feedback.error && tab===tabs[0] && <SavedNotice>
      <strong>{feedback.message}</strong> {feedback.detail}
      {feedback.longLeave && <p>This leave exceeds the register limit. Only the first day is shown below.</p>}
      {feedback.range && feedback.check && enabled('View Schedule') &&
        <Impact range={feedback.range} employee={feedback.employee} {...{base,navigate,onExpired}}/>}
      {feedback.range && <div className="attendance-next">Published stops are unchanged.
        <Button destination="View Schedule" onClick={()=>navigate('View Schedule','',{range:feedback.range})}>
          {feedback.longLeave?'Review first day':'Review schedules for these dates'}</Button></div>}
    </SavedNotice>}
    {tab === 'Managed areas' ? <ManagedAttendance onExpired={onExpired} initialRange={managedRange} rememberRange={setManagedRange} /> : needsEvents && !data ? <Pending error={error} /> : <>
    {tab === tabs[0] && <>
      {!pending && !error && <div className="stats-grid compact-summary">{['Call Off', 'PTO', 'Left Early', 'No Call No Show'].map((kind, index) =>
        <Stat key={kind} label={kind === 'Call Off' ? 'Call-Off' : kind} value={data.totals[kind]} detail="Days in the selected range" icon={CalendarDays} tone={['red', 'blue', 'orange', 'purple'][index]} />)}</div>}
      <Panel title="Employee availability" action={<><SectionActions workspace={workspace} filters={filters} id="attendance.events" title="Employee availability" disabled={pending || !!error}/><Button icon={Plus} variant="primary" onClick={() => openForm()}>Add event</Button></>}>
        <div className="attendance-fields">
          <Field label="From"><input type="date" value={filters.start} onChange={e => e.target.value && filter('start')(e.target.value)} /></Field>
          <Field label="Through"><input type="date" value={filters.end} onChange={e => e.target.value && filter('end')(e.target.value)} /></Field>
          <Choices label="Employee" value={filters.employee} onChange={filter('employee')} items={data.employees} empty="All employees" />
          <Choices label="Event type" value={filters.category} onChange={filter('category')} items={data.types} empty="All types" />
          <Choices label="Status" value={filters.status} onChange={filter('status')} items={[...data.statuses, 'Cancelled']} empty="All statuses" />
          <Button onClick={() => setFilters(initialFilters())}>Reset filters</Button>
          <Button onClick={() => setCalendar(!calendar)}>{calendar ? 'Show list' : 'Show calendar'}</Button>
        </div>
        {pending || error ? <Pending error={error} /> : calendar
          ? <Calendar rows={data.calendar} start={filters.start} end={filters.end} />
          : <Grid columns={columns} rows={data.rows.map(row => ({ ...row, event_date: isoDay(row.event_date), end_date: isoDay(row.end_date || row.event_date) }))}
            id="id" action={row => <Button onClick={() => openForm(row)}>Edit</Button>} />}
      </Panel>
    </>}
    {tab === tabs[1] && <Panel title={form.id ? 'Edit attendance entry' : 'Record attendance'}
      subtitle="Choose an employee, event type, status and dates. Approver and notes are optional.">
      {form.id && <p>Editing {original.event_type} for {original.employee} · {original.event_date}</p>}
      <form onSubmit={e => {
        e.preventDefault()
        if (removing || busy) return
        setChecked(true)
        if (missing.length) {
          Array.from(e.currentTarget.elements).find(item=>item.tagName==='SELECT' && !item.value)?.focus()
          return
        }
        persist()
      }}>
        {checked && !!missing.length && <p className="field-error" role="alert">Still needed · {missing.join(', ')}</p>}
        {feedback?.error && <p className="field-error" role="alert">{feedback.message}</p>}
        <fieldset disabled={busy || removing} style={{border:0, margin:0, padding:0, minWidth:0}}>
        <div className="attendance-fields">
          <Choices label="Employee" required invalid={checked && !form.employee_id} value={form.employee_id} onChange={field('employee_id')}
            items={data.employees.filter(employee => employee.active || employee.id === Number(form.employee_id))} empty="Select an employee" />
          <Choices label="Event type" required invalid={checked && !form.event_type} value={form.event_type} onChange={field('event_type')} items={data.types} empty="Select a type" />
          <Choices label="Status" required invalid={checked && !form.status} value={form.status ?? ''} onChange={field('status')}
            items={form.id && /^cancell?ed$/i.test(form.status?.trim()) ? [...data.statuses, form.status] : data.statuses} empty="Select a status" />
          <Field label="Start date"><input required type="date" value={form.event_date} onChange={e => field('event_date')(e.target.value)} /></Field>
          <Field label="End date"><input required type="date" min={form.event_date} value={form.end_date} onChange={e => field('end_date')(e.target.value)} /></Field>
          <Field label="Approved by"><input maxLength={160} value={form.approved_by || ''} onChange={e => field('approved_by')(e.target.value)} /></Field>
        </div>
        <div className="attendance-fields"><Field label="Notes"><textarea aria-label="Notes" maxLength={3000} value={form.notes || ''} onChange={e => field('notes')(e.target.value)} /></Field></div>
        </fieldset>
        {removing && original && <div role="alert">
          <strong>Remove the saved {original.event_type} entry for {original.employee}?</strong>
          <p>{isoDay(original.event_date)} through {isoDay(original.end_date || original.event_date)} · {original.status}</p>
          <p>Any unsaved edits will be discarded.</p>
        </div>}
        <div className="attendance-tabs">
          <Button variant="primary" type="submit" disabled={busy || removing}>{busy ? 'Saving…' : 'Save entry'}</Button>
          <Button type="button" disabled={busy} onClick={cancel}>Cancel</Button>
          <Button type="button" disabled={busy} onClick={() => switchTab(tabs[0])}>Collapse entry</Button>
          {form.id && !removing && <Button type="button" onClick={() => setRemoving(true)}>Remove entry</Button>}
          {removing && <><Button type="button" disabled={busy} onClick={() => persist(true)}>Confirm removal</Button>
            <Button type="button" onClick={() => setRemoving(false)}>Keep entry</Button></>}
        </div>
      </form>
    </Panel>}
    {([tabs[2], tabs[3]].includes(tab)) && <Panel title={tab} action={<SectionActions workspace={workspace} filters={{month}} id={tab === tabs[2] ? "attendance.summary" : "attendance.monthly"} title={tab}/>}>
      <div className="attendance-fields"><Field label="Report month"><input type="month" value={month} onChange={e => e.target.value && setMonth(e.target.value)} /></Field></div>
      {!report.data ? <Pending error={report.error} /> : tab === tabs[2]
        ? <Grid id="id" rows={report.data.summary} columns={{ employee: 'Employee', call_off_month: 'Call off (month)', call_off_year: 'Call off (year)',
          pto_month: 'PTO (month)', pto_year: 'PTO (year)', no_call_no_show_month: 'No call/no show (month)',
          no_call_no_show_year: 'No call/no show (year)', late_left_early_count: 'Late / left early (all time)' }} />
        : <Grid rows={report.data.monthly} columns={{ employee: 'Employee', event_type: 'Event type', days: 'Days' }} />}
    </Panel>}
    {tab === tabs[4] && <Panel title="Attendance exports" subtitle="Download the workspace attendance report. Denied and cancelled entries are excluded.">
      <div className="attendance-tabs">{[['csv', 'CSV'], ['xlsx', 'Excel'], ['pdf', 'PDF']].map(([format, label]) =>
        <a className="button secondary" key={format} href={'/api/' + base + '/' + format} download><Download size={16} /> {label}</a>)}</div>
    </Panel>}
    {tab !== tabs[1] && <SectionCenter workspace={workspace} context="attendance" filters={{...filters,month}} sections={catalogSections('attendance')}/>}
    </>}
  </>
}


export function ManagedAttendance({ onExpired, scope = {}, initialRange, rememberRange }) {
  const [start, setStart] = useState(() => initialRange?.start || initialFilters().start)
  const [end, setEnd] = useState(() => initialRange?.end || localDay())
  const params = { ...scope, start, end }
  const path = 'managed-attendance?' + new URLSearchParams(params)
  const invalid = start > end ? 'End date cannot be before the start date.' :
    Date.parse(end) - Date.parse(start) > 370 * 86400000 ? 'Select a date range up to one year.' : ''
  const { data, error } = useResource(invalid ? null : path, onExpired)
  useEffect(() => {
    if (!invalid) rememberRange?.({start,end})
  }, [start, end, invalid, rememberRange])
  const totals = data?.totals
  return <Panel title="Managed attendance" action={<SectionActions filters={params} title="Managed attendance" id="managed_attendance.records"/>} subtitle="Review attendance across managed workspaces. Choose an individual workspace to make changes.">
    <div className="attendance-fields">
      <Field label="Managed attendance start"><input type="date" value={start} onChange={e => e.target.value && setStart(e.target.value)} /></Field>
      <Field label="Managed attendance through"><input type="date" value={end} onChange={e => e.target.value && setEnd(e.target.value)} /></Field>
      <Button onClick={() => { const range = initialFilters(); setStart(range.start); setEnd(range.end) }}>Month to date</Button>
    </div>
    {!data ? <Pending error={invalid || error} /> : <>
      {!!totals.unavailable.length && <p role="status">Attendance unavailable for {totals.unavailable.join(', ')}.</p>}
      <div className="stats-grid">{[
        ['Managed areas with records', totals.areas, 'teal'], ['Active employees off today', totals.active_off_today ?? '—', 'orange'],
        ['Call-off days', totals.call_off, 'blue'], ['PTO days', totals.pto, 'green'],
      ].map(([label, value, tone]) => <Stat key={label} label={label} value={value} icon={CalendarDays} tone={tone} />)}</div>
      <p>{totals.active_off_today == null ? 'Today is outside the selected dates.' :
        'Active staff count once per employee number. Unnumbered employees count separately. The legacy report counts ' +
        totals.off_today + ' distinct names off today, including inactive staff.'}</p>
      <div className="attendance-tabs">{[['csv', 'CSV'], ['xlsx', 'Excel']].map(([format, label]) => (
        <a key={format} className="button secondary" href={'/api/managed-attendance?' + new URLSearchParams({ ...params, format })} download>
          <Download size={16} /> {label}
        </a>
      ))}</div>
      <Grid columns={{ 'Roll-Up Manager': 'Roll-up manager', 'Managed Area': 'Managed area', employee: 'Employee', team_name: 'Team',
        event_type: 'Event type', event_date: 'Starts', end_date: 'Ends', days_in_range: 'Days in range',
        status: 'Status', approved_by: 'Approved by', notes: 'Notes' }} rows={data.rows.map(row => ({
        ...row, event_date: isoDay(row.event_date), end_date: isoDay(row.end_date || row.event_date),
      }))} />
    </>}
  </Panel>
}
