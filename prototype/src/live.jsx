import {DirectorySummary} from './DirectorySummary'
import {FieldHome, useFieldMode, DashboardLayout, DayRoute, Attention} from './DailyDashboard'
import {storeTypes} from './storeTypes'
import {SectionHint} from './ContextHelp'
import {ToolPage, ToolAction} from './ToolExports'
import {useDraftGuard} from './draftGuard'
import { useEnabled } from './availability'
import React, { lazy, Suspense, useEffect, useState } from 'react'
import { CalendarCheck, CalendarDays, ChevronLeft, ChevronRight, ClipboardList, MapPin, Store, Users } from 'lucide-react'
import { Button, focusTask, Panel, Progress, SavedNotice, SearchBox, Select, Stat } from './ui'

const StoreTerritory = lazy(() => import('./StoreTerritory'))
const ManagedMap = lazy(() => import('./ManagedMap'))
const DashboardCharts = lazy(() => import('./dashboardCharts'))
const DashboardEquipment = lazy(() => import('./DashboardEquipment'))
const DashboardDetails = lazy(() => import('./DashboardDetails'))
const CardRecords = lazy(() => import('./DashboardDetails').then(module => ({default: module.CardRecords})))
const DashboardWeather = lazy(() => import('./DashboardWeather'))
const DashboardStops = lazy(() => import('./DashboardStops'))
const StoreAddresses = lazy(() => import('./StoreAddresses'))
const StoreTypeImport = lazy(() => import('./StoreTypeImport'))
const StoreImport = lazy(() => import('./StoreImport'))
const SupportContacts = lazy(() => import('./SupportContacts'))
const EmployeeProfile = lazy(() => import('./EmployeeProfile'))
const EmployeeHomes = lazy(() => import('./EmployeeHomes'))
const EmployeeTeams = lazy(() => import('./EmployeeTeams'))

export async function api(path, options) {
  let response, body
  try {
    response = await fetch('/api/' + path, options)
    body = await response.json()
  } catch (cause) {
    if (options?.signal?.aborted) throw cause
    // A lost response can follow a committed write. Never treat it as a receipt.
    if (!response || response.ok) {
      throw new Error(options?.method === 'POST'
        ? 'Field Planner could not confirm the result. Check the saved records before retrying.'
        : 'Field Planner could not read the response. Check your connection and try again.')
    }
  }
  if (!response.ok) {
    const error = new Error(body?.error || 'Field Planner could not load this request.')
    error.status = response.status
    throw error
  }
  return body
}

export function post(path, body = {}) {
  return api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
}

export function useResource(path, onExpired, keepPrevious = false) {
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    api(path, { signal: controller.signal })
      .then(data => {
        if (controller.signal.aborted) return
        setResult({ path, data })
        setError(null)
      })
      .catch(error => {
        if (controller.signal.aborted) return
        if (error.status === 401) onExpired()
        else setError({ path, message: error.message })
      })
    return () => controller.abort()
  }, [path, onExpired])
  return { data: result && (result.path === path || keepPrevious) ? result.data : null, error: error?.path === path ? error.message : null,
    pending: Boolean(path && result?.path !== path && error?.path !== path) }
}

export function Pending({ error }) {
  return error ? <div role="alert" className="panel">{error}</div> : <div role="status" className="panel loading">Loading workspace…</div>
}

function TransferLink({workspace,onExpired,onClick,dashboard=false,revision=0}) {
  const {data,error}=useResource('workspaces/'+workspace+'/stores/territory?view=counts&rev='+revision,onExpired)
  const total=data && data.incoming+data.outgoing
  if (dashboard && !total) return null
  return <div className="filterbar">
    <Button variant={data?.incoming?'primary':'secondary'} aria-label="Pending Transfers" explain="Pending Transfers" onClick={onClick}>
      Pending Transfers{data?' · '+total:''}
    </Button>
    {Boolean(total) && <small>{data.incoming} incoming · {data.outgoing} outgoing</small>}
    {error && <small>Count unavailable</small>}
  </div>
}

export function LiveDashboard(props) {
  const {field,toggle}=useFieldMode()
  const enabled=useEnabled()
  return <>
    {props.ownWorkspace && enabled('Stores') && enabled('Areas & Maps') &&
      <TransferLink dashboard workspace={props.workspace} onExpired={props.onExpired}
        onClick={()=>props.navigate('Stores','',{view:'pending'})}/>}
    {field?<FieldHome {...props} exit={toggle}/>:<OperationsDashboard {...props} toggle={toggle}/>}
  </>
}

function OperationsDashboard({ workspace, role, navigate, onExpired, children, toggle }) {
  const enabled = useEnabled()
  const [revision, setRevision] = useState(0)
  const [card, setCard] = useState('')
  const { data, error } = useResource('workspaces/' + workspace + '/dashboard?rev=' + revision, onExpired, true)
  return <ToolPage group="dashboard" workspace={workspace}>
    {(data && !data.active_stores || error && !data) && children}
    <div className="hero daily-overview" id="daily-overview" tabIndex={-1}>
      <div><p className="hero-label"><CalendarDays size={15} /> FIELD OPERATIONS</p><h1>Operations overview</h1></div>
      <div className="help-actions">
        {enabled('View Schedule') && <Button variant="hero-button" icon={CalendarDays}
          onClick={()=>navigate('View Schedule','',{today:true})}>Today’s schedule</Button>}
        {enabled('Call-Off & PTO') && <Button variant="hero-button"
          onClick={()=>navigate('Call-Off & PTO','',{view:'add'})}>Record absence</Button>}
        {enabled('Stores') && <Button variant="hero-button" icon={Store} onClick={() => navigate('Stores')}>Browse stores</Button>}
      </div>
    </div>
    {enabled('Manager tools') && ['Manager', 'Admin'].includes(role) && <div className="filterbar"><Button destination="Manager tools" navigate={navigate}>Compare managed areas</Button></div>}
    {error && data && <p role="alert">{error} Dashboard totals could be out of date.</p>}
    {data ? <>
      {card && <Suspense fallback={<Pending />}><CardRecords key={workspace + ':' + card + ':' + revision}
        metric={card} workspace={workspace} navigate={navigate} onExpired={onExpired} close={() => setCard('')} /></Suspense>}
      <DashboardLayout toggle={toggle} items={{
        day:enabled('Site Visits') && <DayRoute {...{workspace,onExpired}}/>,
        attention:<Attention {...{data,setCard}}/>,
        setup:data.active_stores ? children : null,
        numbers:<>
      <div className="stats">
        {enabled('Stores') && <Stat icon={Store} tone="blue" label="Active stores" value={data.active_stores} detail="In this workspace" onClick={() => navigate('Stores')} />}
        {enabled('Employees') && <Stat icon={Users} tone="violet" label="Active employees" value={data.active_employees} detail="In this workspace" onClick={() => navigate('Employees', '', {activeOnly:true})} />}
        {enabled('View Schedule') && <Stat icon={CalendarDays} tone="orange" label="Scheduled today" value={data.scheduled_today} detail="Brand Enhancement and Calibration"
          onClick={() => setCard('scheduled_today')} />}
        {enabled('View Schedule') && <Stat icon={CalendarCheck} tone="mint" label="Completed this week" value={data.completed_week} detail="Brand Enhancement and Calibration"
          onClick={() => setCard('completed_week')} />}
      </div>
      <div className="stats">
        {enabled('Follow-Ups') && <Stat icon={ClipboardList} tone="blue" label="Open follow-ups" value={data.open_followups} detail={data.overdue_followups + ' overdue'} onClick={() => setCard('open_followups')} />}
        {enabled('Call-Off & PTO') && <Stat icon={Users} tone="violet" label="Employees off today" value={data.active_off_today}
          detail={data.off_today + ' attendance records · all employees'} onClick={() => setCard('active_off_today')} />}
        {enabled('Deferred Work Orders') && <Stat icon={ClipboardList} tone="orange" label="Available deferred work orders" value={data.deferred_available} onClick={() => setCard('deferred_available')} />}
        {enabled('View Schedule') && <Stat icon={CalendarDays} tone="orange" label="Needs rescheduling" value={data.needs_rescheduled} onClick={() => setCard('needs_rescheduled')} />}
      </div>
        </>,
        coverage:enabled('Areas & Maps') && <Panel action={<ToolAction name="coverage"/>} title="Staffing and assignment coverage" subtitle="Each service opens its own summary in Areas & Assignments.">
        <div className="rankings">{data.coverage?.map(row => <button className="rank-row service-coverage" key={row.layer}
          onClick={() => navigate('Areas & Maps', '', { layer: row.layer })}>
          <b>{row.service}</b>
          {row.stores ? <Progress value={Math.round(100 * row.assigned / row.stores)} tone="mint" /> : <span>Unavailable</span>}
          <span>{row.assigned} / {row.stores} assigned</span>
          <small>{row.stores - row.assigned} unassigned</small>
          <small>{row.technicians} active technicians{enabled('Call-Off & PTO') && <> · {row.off} off today</>}</small>
        </button>)}</div>
        <p className="thresholds">PMT and Calibration count technician assignments across active stores. Brand Enhancement counts team assignments at active Standard stores. Each active employee with qualifying attendance is counted once per day.</p>
      </Panel>,
        details:<>
      <Suspense fallback={<Pending />}><DashboardDetails workspace={workspace} onExpired={onExpired} navigate={navigate}
        onSaved={() => setRevision(value => value + 1)} /></Suspense>
      {Object.keys(data.activity.services).length > 0 && <WeeklyWork activity={data.activity} navigate={navigate} />}
        </>,
        weather:enabled('Weather') && <Suspense fallback={<Pending />}><DashboardWeather workspace={workspace} role={role} navigate={navigate} onExpired={onExpired} /></Suspense>,
        progress:['PMT Monthly Scheduler','Carryover & Backlog','Work Order Analytics','Report generation'].some(enabled) && <>
      {enabled('PMT Monthly Scheduler') && <PmtProgress key={'progress' + revision} workspace={workspace} onExpired={onExpired} navigate={navigate} />}
      {enabled('Carryover & Backlog') && <PriorCycle key={'carryover' + revision} workspace={workspace} onExpired={onExpired} navigate={navigate} />}
      {enabled('Work Order Analytics') && <RecordedTravel key={'travel' + workspace} workspace={workspace} onExpired={onExpired} />}
      {(enabled('PMT Monthly Scheduler') || enabled('Report generation')) && <PmtReadiness key={'readiness' + revision} workspace={workspace} onExpired={onExpired} navigate={navigate} />}
        </>,
        equipment:enabled('equipment') && <Suspense fallback={<Pending />}><DashboardEquipment workspace={workspace} onExpired={onExpired} navigate={navigate} /></Suspense>,
        charts:<Suspense fallback={<Pending />}><DashboardCharts data={data} navigate={navigate} /></Suspense>
      }}/>
    </> : <Pending error={error} />}
  </ToolPage>
}

function WeeklyWork({ activity, navigate }) {
  const enabled = useEnabled()
  const { today, start, end, counts, services } = activity
  return <div id="weekly-work"><Panel action={<ToolAction name="field"/>} title="This week in the field" subtitle={start + ' through ' + end + ' · Weekly counts use each schedule’s saved workdays, defaulting to Monday through Friday.'}>
    <div className="weekly-services">
      {[['bet', 'brand', 'Brand Enhancement'], ['calibration', 'calibration', 'Calibration'], ['deferred', 'deferred', 'Deferred work orders']].filter(([group]) =>
        services[group] && enabled({deferred:'Deferred Work Orders',bet:'BET Scheduler',calibration:'Calibration'}[group])).map(([group, prefix, title]) => {
        const deferred = group === 'deferred'
        const { dates, statuses } = services[group]
        const complete = statuses.Completed || 0
        const remaining = counts[prefix + '_remaining_week']
        const openAgenda = range => navigate('View Schedule', '', { group, range })
        return <section key={group} className={'weekly-service ' + group} aria-label={title + ' this week'}>
          <h3>{title}</h3>
          <div><strong>{deferred ? counts.deferred_wo_week : complete}</strong> {deferred ? 'on schedule' : 'completed'}</div>
          {deferred ? <>
            <p>Excludes cancelled and skipped stops.</p>
            <Button destination="Deferred Work Orders" navigate={navigate}>Open deferred work</Button>
          </> : <>
            <div className="workday-bar" aria-hidden="true">
              <span style={{ flex: complete }} /><span style={{ flex: remaining }} />
            </div>
            <p>{remaining} scheduled or in progress</p>
            {enabled('View Schedule') && <div className="filterbar">
              <Button onClick={() => openAgenda({ start: today, end: today })}>{counts[prefix + '_today']} today</Button>
              <Button onClick={() => openAgenda({ start, end })}>Week agenda</Button>
            </div>}
            <span className="delay-count">{counts[prefix + '_delayed']} delayed or flagged · all dates</span>
          </>}
          <details><summary>Included dates and statuses</summary>
            <p>{dates}</p>
            <div className="import-counts">{Object.entries(statuses).map(([name, total]) => <span key={name}>{name} · {total}</span>)}</div>
          </details>
        </section>
      })}
    </div>
    <p className="thresholds">Today counts scheduled and in-progress stops. Flags include exceptions, rain delays and unfinished work moved from its original date. Each flagged stop counts once.</p>
  </Panel></div>
}

const completion = row => row.scheduled ? row.completed / row.scheduled : -1
const attainment = row => row.profile_target ? row.completed_stores / row.profile_target : -1
const pmtSort = {
  'Highest completion': (a, b) => completion(b) - completion(a),
  'Lowest completion': (a, b) => completion(a) - completion(b),
  'Highest workload': (a, b) => b.scheduled - a.scheduled,
  'Most remaining': (a, b) => (b.scheduled - b.completed) - (a.scheduled - a.completed),
  'Most active stops': (a, b) => b.active - a.active,
  'Monthly goal attainment': (a, b) => attainment(b) - attainment(a),
  'Published goal attainment': (a, b) => publishedAttainment(b) - publishedAttainment(a),
}
const publishedAttainment = row => row.published_target ? row.completed_stores / row.published_target : -1
export function PmtTrend({ month, trend, onMonth, stores = false }) {
  const [year, number] = month.split('-').map(Number)
  const periods = Array.from({ length: 12 }, (_, index) => {
    const first = new Date(Date.UTC(year, number - 12 + index, 1))
    const key = first.toISOString().slice(0, 7)
    const rows = trend.filter(row => row.month === key)
    const sum = field => rows.reduce((total, row) => total + row[field], 0)
    const scheduled = sum('scheduled')
    const completed = sum('completed')
    return { key, scheduled, completed, remaining: scheduled - completed, exceptions: sum('exceptions'),
      rate: scheduled ? Math.round(100 * completed / scheduled) + '%' : '—' }
  })
  const yearRows = periods.filter(row => row.key.startsWith(month.slice(0, 4)))
  const scheduled = yearRows.reduce((total, row) => total + row.scheduled, 0)
  const completed = yearRows.reduce((total, row) => total + row.completed, 0)
  const prior = periods[10]
  const peak = Math.max(...periods.map(row => row.scheduled), 1)
  return <>
    <div className="import-counts">
      <span><b>{scheduled ? Math.round(completed * 100 / scheduled) + '% · ' + completed + ' / ' + scheduled : 'Unavailable'}</b>Year through {month}</span>
      <span><b>{prior.scheduled ? prior.remaining : 'Unavailable'}</b>Without completion in {prior.key}</span>
      <span><b>{prior.scheduled ? prior.exceptions : 'Unavailable'}</b>Carryover statuses in {prior.key}</span>
    </div>
    <div className="pmt-trend" role="group" aria-label="PMT completion by month">
      {periods.map(row => {
        const label = row.key + (row.scheduled ? ' · ' + row.completed + ' of ' + row.scheduled + ' completed · ' + row.rate : ' · No schedule data')
        return <button key={row.key} title={label} aria-label={label} aria-pressed={row.key === month} disabled={!row.scheduled}
          onClick={() => onMonth(row.key)}>
          <b>{row.rate}</b>
          <span className="pmt-trend-track">
            <span style={{ height: 100 * row.remaining / peak + '%' }} />
            <span style={{ height: 100 * row.completed / peak + '%' }} />
          </span>
          <span>{row.key.slice(2).replace('-', '/')}</span>
        </button>
      })}
    </div>
    <p className="thresholds">{stores ? 'Distinct stores per month' : 'Monthly stops'} (YY/MM) · Green shows completion, blue shows the rest. Select a month to inspect it. A dash means no schedule records.</p>
  </>
}

function PmtReadiness({ workspace, onExpired, navigate }) {
  const enabled = useEnabled()
  const [metric, setMetric] = useState('')
  const { data, error } = useResource('workspaces/' + workspace + '/dashboard/readiness', onExpired)
  if (!data) return <Pending error={error} />
  const { readiness, weekly } = data
  const report = () => navigate('Report generation', '', {
    filters: { type: 'PM Completion', report_week: weekly?.week || '' },
  })
  return <>
    {enabled('PMT Monthly Scheduler') && readiness && <Panel title="PMT readiness" subtitle="Workspace-wide assignment and routing checks across all months."
      action={<><ToolAction name="readiness"/><Button destination="PMT Monthly Scheduler" navigate={navigate}>Plan routes</Button></>}>
      <div className="stats">
        <Stat icon={CalendarDays} tone="blue" label="Active PMT runs" value={readiness.active_runs}
          detail="Published schedules" onClick={() => setMetric('active_runs')} />
        <Stat icon={Users} tone="violet" label="Missing home base" value={readiness.pmts_missing_home}
          detail="Active employees with PMT stores" onClick={() => setMetric('pmts_missing_home')} />
        <Stat icon={Store} tone="orange" label="Missing coordinates" value={readiness.pmt_stores_missing_coordinates}
          detail="Active PMT stores" onClick={() => setMetric('pmt_stores_missing_coordinates')} />
        <Stat icon={ClipboardList} tone="blue" label="No qualifying PMT stop" value={readiness.unscheduled_pmt_stores}
          detail="Assigned stores across all dates" onClick={() => setMetric('unscheduled_pmt_stores')} />
      </div>
      {metric && <Suspense fallback={<Pending />}><CardRecords key={metric} metric={metric} workspace={workspace}
        navigate={navigate} onExpired={onExpired} close={() => setMetric('')} /></Suspense>}
      {enabled('Carryover & Backlog') && readiness.backlog != null && <details><summary>Stores not scheduled · {readiness.not_scheduled}</summary>
        <p>The original dashboard uses the higher of two counts. The latest run’s date range has {readiness.latest_gap} assignments without a matching stop, and the backlog has {readiness.backlog} marked Not Scheduled. The latest run can be a draft.</p>
        <p>The all-dates check looks for any PMT stop marked Scheduled, Completed, Needs Rescheduled, Rescheduled or Rain Delay.</p>
      </details>}
    </Panel>}
    {enabled('Report generation') && <Panel title="Weekly PM completion" subtitle={weekly ? 'Work orders from the report dated ' + weekly.week : 'No weekly PM upload available.'}
      action={<><ToolAction name="weekly"/><Button onClick={report}>{weekly ? 'Open weekly PM report' : 'Upload weekly PM data'}</Button></>}>
      {weekly && <>
        <div className="import-counts equipment-counts">
          <span><b>{weekly.assigned}</b>Assigned work orders</span>
          <span><b>{weekly.completed}</b>Completed</span>
          <span><b>{weekly.open_wos}</b>Open</span>
          <span><b>{weekly.avg_days_open ?? 'Unavailable'}</b>Average days open</span>
          <span><b>{weekly.completion == null ? 'Unavailable' : weekly.completion + '%'}</b>Completion</span>
        </div>
        <details><summary>Work orders by technician · Most open first</summary>
          <div className="rankings">{weekly.technicians.map(row =>
            <div className="rank-row" key={row.technician_name}>
              <b>{row.technician_name}</b><Progress value={Math.round(row.completed * 100 / row.assigned)} />
              <span>{row.completed}/{row.assigned}</span><small>{row.open_wos} open</small>
            </div>)}</div>
        </details>
      </>}
    </Panel>}
  </>
}


function PriorCycle({ workspace, onExpired, navigate }) {
  const { data, error } = useResource('workspaces/' + workspace + '/pmt-carryover?summary=dashboard', onExpired)
  if (error || data?.available === false) return <p role="alert">Prior-cycle carryover unavailable. {error}</p>
  if (!data?.totals['Carryover Stores']) return null
  const show = (scope = 'all', technician = '') => navigate('Carryover & Backlog', '', { scope, technician })
  return <Panel title="Prior-cycle carryover" subtitle="Cancelled PM work orders grouped by the store’s current assignment."
    action={<><ToolAction name="carryover"/><Button onClick={() => show()}>Review all carryover</Button></>}>
    <div className="stats">
      {Object.entries(data.totals).map(([label, value], i) =>
        <Stat key={label} label={label} value={value} icon={i === 1 ? Users : Store}
          tone={['blue','violet','orange','mint','orange'][i]}
          onClick={label === 'Unassigned' ? () => show('unassigned') : undefined} />)}
    </div>
    <div className="rankings">{data.summary.map(row => <button key={row.employee_id} className="rank-row service-coverage"
      aria-label={'Review carryover for ' + row['Current PMT']} onClick={() => show('assigned', String(row.employee_id))}>
      <b>{row['Current PMT']}</b><Progress value={Math.round(100 * row['Carryover Scheduled'] / row['Carryover Stores'])} />
      <span>{row['Carryover Scheduled']} / {row['Carryover Stores']} scheduled</span>
      <small>{row['Cancelled WOs']} cancelled work orders · {row['Assigned Stores']} assigned stores</small>
    </button>)}</div>
  </Panel>
}

function RecordedTravel({ workspace, onExpired }) {
  const [open, setOpen] = useState(false)
  const [month, setMonth] = useState('')
  const [name, setName] = useState('')
  const { data, error } = useResource(open ? 'workspaces/' + workspace + '/dashboard/pmt?travel=1&month=' + month : null, onExpired)
  const rows = data?.technicians ?? []
  const filtered = rows.filter(row => (row.technician || 'Unassigned').toLowerCase().includes(name.trim().toLowerCase()))
  const minutes = value => value == null ? 'Unavailable' : value.toLocaleString(undefined, { maximumFractionDigits: 1 }) + ' min'
  const share = value => value == null ? 'Unavailable' : value + '%'
  return <details className="panel" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>Recorded travel by PM technician<SectionHint title="Recorded travel by PM technician"/></summary>
    <ToolAction name="travel" params={{month:month || data?.month,q:name}}/>
    <div className="filterbar">
      <label className="select-control">Work start month<input type="month" value={month || data?.month || ''}
        onChange={e => setMonth(e.target.value)} /></label>
      <SearchBox placeholder="Find uploaded technician…" value={name} onChange={setName} />
    </div>
    <p className="thresholds">Latest Work Order Analytics upload · grouped by PM technician name and actual work start month.
      Travel share divides travel minutes by combined travel and work minutes. Only pairs with a positive total and each duration between 0 and 24 hours count.
      This measures recorded time only. The cards cover the whole workspace.</p>
    {!data ? <Pending error={error} /> : !data.total.orders ? <p>No work orders with a recorded start this month.</p> : <>
      <div className="stats">
        <Stat label="Recorded travel share" tone="blue" icon={CalendarDays} value={share(data.total.share)} />
        <Stat label="Travel" tone="orange" icon={CalendarDays} value={minutes(data.total.travel)} />
        <Stat label="Work" tone="mint" icon={CalendarCheck} value={minutes(data.total.work)} />
        <Stat label="Orders with paired times" tone="violet" icon={ClipboardList} value={data.total.paired + ' / ' + data.total.orders} />
      </div>
      <div className="rankings">{filtered.map(row => <div className="rank-row service-coverage" key={JSON.stringify(row.technician)}>
        <b>{row.technician || 'Unassigned'}</b>
        {row.share == null ? <span /> : <Progress value={row.share} tone="blue" />}
        <span>{share(row.share)}</span>
        <small>{row.paired} / {row.orders} paired · Travel {minutes(row.travel)} · Work {minutes(row.work)}</small>
      </div>)}</div>
      {!filtered.length && <p>No matching technicians.</p>}
    </>}
  </details>
}

function PmtProgress({ workspace, onExpired, navigate }) {
  const enabled = useEnabled()
  const [detail, setDetail] = useState('')
  const [month, setMonth] = useState('')
  const [employee, setEmployee] = useState('')
  const [order, setOrder] = useState('Highest completion')
  const [scope, setScope] = useState('current')
  const { data, error } = useResource('workspaces/' + workspace + '/dashboard/pmt?' + new URLSearchParams({ month, scope }), onExpired)
  const rows = data?.technicians ?? []
  const roster = data?.roster ?? []
  const people = new Map([...roster, ...(data?.trend ?? [])].map(row => [String(row.employee_id), row.technician]))
  const current = new Map(rows.map(row => [row.employee_id, row]))
  const coverage = roster.filter(row => !employee || String(row.employee_id) === employee)
  const gaps = coverage.filter(row => !current.has(row.employee_id))
  const visible = rows.filter(row => !employee || String(row.employee_id) === employee).sort(pmtSort[order])
  const trend = (data?.trend ?? []).filter(row => !employee || String(row.employee_id) === employee)
  const scheduled = visible.reduce((total, row) => total + row.scheduled, 0)
  const completed = visible.reduce((total, row) => total + row.completed, 0)
  const percent = scheduled ? Math.round(completed * 100 / scheduled) : null
  return <Panel title="PMT monthly progress" subtitle="Completion counts stops marked Completed. Backlog totals cover the workspace."
    action={<><ToolAction name="pmt" params={{month:month || data?.month,employee,order,scope}}/>
      <Button destination="Published schedules" navigate={navigate}>Published schedules</Button></>}>
    <div className="filterbar">
      <label className="select-control">Month <input type="month" aria-label="Month" value={month || data?.month || ''}
        onChange={event => { setMonth(event.target.value); setEmployee('') }} /></label>
      <Select label="Technician" value={employee} onChange={setEmployee} options={[
        { label: 'All technicians', value: '' }, ...[...people].map(([value, label]) => ({ value, label })),
        ...(employee && !people.has(employee) ? [{ value: employee, label: 'No records in this period' }] : []),
      ]} />
      <Select label="Schedule scope" value={scope} onChange={value => { setScope(value); setEmployee('') }}
        options={[{ value: 'current', label: 'Current schedules' }, { value: 'original', label: 'Original dashboard · all rows' }]} />
      <Select label="Rank by" value={order} onChange={setOrder} options={Object.keys(pmtSort)} />
    </div>
    {error ? <Pending error={error} /> : !data ? <Pending /> : <>
      <p className="thresholds">{scope === 'current' ? 'Uses All Schedules exclusions for drafts, historical copies and removed stops.'
        : 'Includes draft, archived and snapshot rows for comparison with Streamlit. A stop may appear more than once.'}</p>
      <div className="import-counts pmt-stop-counts">
        {Object.entries({
          scheduled: ['Scheduled stops', scheduled], completed: ['Completed stops', completed],
          remaining: ['Stops without completion', scheduled - completed],
          active: ['Active PMT stops', visible.reduce((n, r) => n + r.active, 0)],
          cancelled: ['Cancelled stops', visible.reduce((n, r) => n + r.cancelled, 0)],
          exceptions: ['Carryover statuses', visible.reduce((n, r) => n + r.exceptions, 0)],
          overdue: ['Past due scheduled stops', visible.reduce((n, r) => n + r.overdue, 0)],
        }).map(([key, [label, count]]) => <button key={key} disabled={!scheduled} aria-pressed={detail === key}
          onClick={() => setDetail(detail === key ? '' : key)}><b>{scheduled ? count : 'Unavailable'}</b>{label}</button>)}
        <span><b>{percent == null ? 'Unavailable' : percent + '%'}</b>Completion</span>
      </div>
      {!!scheduled && detail && <Suspense fallback={<Pending />}>
        <DashboardStops key={[data.month, employee, scope, detail].join('/')} workspace={workspace}
          month={data.month} employee={employee} people={people} scope={scope} stops={detail} onExpired={onExpired}
          close={() => setDetail('')} navigate={navigate} />
      </Suspense>}
      <div className="rankings">{visible.map(row => <button className="rank-row pmt-rank" key={String(row.employee_id)}
        onClick={() => setEmployee(employee ? '' : String(row.employee_id))} aria-pressed={!!employee}>
        <b>{row.technician}</b><Progress value={Math.round(completion(row) * 100)} />
        <span>{Math.round(completion(row) * 100)}%</span><small>{row.completed} / {row.scheduled}</small>
        <small>{row.active} active · {row.cancelled} cancelled · {row.exceptions + row.cancelled} exceptions</small>
        <small>{row.profile_target ? row.completed_stores + ' / ' + row.profile_target + ' stores · ' + Math.round(attainment(row) * 100) + '% of current target' : 'Profile target unavailable'}
          <br />{row.published_target ? row.completed_stores + ' / ' + row.published_target + ' stores · ' + Math.round(publishedAttainment(row) * 100) + '% of published target' : 'Published target unavailable'}</small>
      </button>)}</div>
      {!visible.length && <p className="empty">No recorded PMT stops match the selected month and technician.</p>}
      {!!coverage.length && <details>
        <summary>Current PMT roster · {coverage.length} technicians · {gaps.length} without stops in {data.month}</summary>
        <p className="thresholds">Current assignments include active standard stores. Monthly figures count distinct linked stores per technician in the selected schedule scope. Technicians without stops are excluded from performance rankings.</p>
        <div className="rankings">{coverage.map(person => {
          const row = current.get(person.employee_id)
          return <button key={person.employee_id} className="rank-row pmt-rank" aria-pressed={!!employee}
            onClick={() => setEmployee(employee ? '' : String(person.employee_id))}>
            <b>{person.technician}</b>
            <small>{person.assigned} assigned now</small>
            <small>{row ? row.scheduled_stores + ' scheduled stores' : 'No recorded stops'}</small>
            <small>{row ? row.completed_stores + ' completed stores' : 'Completion unavailable'}</small>
            <small>Current target · {person.profile_target ?? 'Unavailable'}</small>
            <small>Published target · {row?.published_target ?? 'Unavailable'}</small>
          </button>
        })}</div>
      </details>}
      <p className="thresholds">Targets compare distinct completed stores with the current profile and the target recorded at publication.
        Months with multiple plans or no saved target have no single published goal.
        Stops without completion include skipped and cancelled visits. Active stops follow the scheduler and exclude both.
        Carryover statuses include not completed, needs rescheduling, rescheduled, rain delay and skipped. Exceptions also include cancellations.</p>
      {trend.length > 0 && <><ToolAction name="trend" params={{month:data.month,employee,order,scope}}/>
        <PmtTrend month={data.month} trend={trend} onMonth={setMonth} /></>}
      <div className="filterbar"><Button destination="PMT Monthly Scheduler" navigate={navigate}>Monthly scheduler</Button>
        <Button destination="Carryover & Backlog" navigate={navigate}>Workspace backlog</Button>
        {enabled('Carryover & Backlog') && data.backlog && <span>{data.backlog.carryover} carryover · {data.backlog.not_scheduled} marked not scheduled in backlog · {data.backlog.overdue} overdue</span>}
      </div>
    </>}
  </Panel>
}

const employeeColumns = {
  full_name: 'Employee', employee_number: 'Employee number', role: 'Role', home_city: 'Home city',
  home_state: 'Home state', team_name: 'Team', active: 'Status', phone: 'Phone', email: 'Email',
  truck_number: 'Truck', drop_ship_store: 'Drop ship store', home_latitude: 'Home latitude',
  home_longitude: 'Home longitude', inactive_reason: 'Inactive reason', updated_at: 'Updated',
  related_records_count: 'Linked records',
}
const storeColumns = {
  store_number: 'Store', store_name: 'Name', city: 'City', state: 'State', area: 'Area', active: 'Status',
  address: 'Address', zip: 'ZIP', latitude: 'Latitude', longitude: 'Longitude', assigned_pmt: 'PMT technician',
  pmt_team: 'PMT team', assigned_brand: 'BET technician', brand_team: 'BET team',
  assigned_calibration: 'Calibration technician', calibration_team: 'Calibration team',
  service_type: 'Service type', store_status: 'Store status', priority: 'Priority', notes: 'Notes',
}

function DirectoryTable({ rows, employees, inactive, order, onSort, onEdit }) {
  const fields = employees ? employeeColumns : storeColumns
  const [showAll, setShowAll] = useState(false)
  const keys = showAll ? Object.keys(fields) : !employees ? ['store_number', 'store_name', 'city', 'state', 'area', 'active']
    : inactive ? ['full_name', 'role', 'team_name', 'inactive_reason', 'updated_at', 'related_records_count']
      : ['full_name', 'employee_number', 'role', 'home_city', 'home_state', 'team_name', 'active']
  function cell(row, key) {
    if (key === 'active') return <span className={'badge ' + (row.active ? 'mint' : 'gray')}>{row.active ? 'Active' : 'Inactive'}</span>
    if (key === 'updated_at' && row[key]) return new Date(row[key] + 'Z').toLocaleString()
    if (!employees && key==='store_number' && row.store_types?.length)
      return <><b>{row[key]}</b><br/><small>{row.store_types.join(' · ')}</small></>
    if (key === keys[0]) return <b>{row[key]}</b>
    return row[key] === '' ? '—' : row[key] ?? '—'
  }
  return <>
    <div className="filterbar">
      <Button aria-pressed={showAll} onClick={() => setShowAll(value => !value)}>{showAll ? 'Compact columns' : 'Show all columns'}</Button>
      {order.sort && <Button onClick={() => onSort('')}>Reset sort · {fields[order.sort]}</Button>}
    </div>
    <div className="table-wrap"><table><thead><tr>{keys.map(key =>
      <th key={key} scope="col" aria-sort={order.sort === key ? (order.direction === 'desc' ? 'descending' : 'ascending') : undefined}>
        {key === 'related_records_count' ? fields[key] :
          <button onClick={() => onSort(key)}>{fields[key]} <span aria-hidden="true">{order.sort !== key ? '↕' : order.direction === 'asc' ? '↑' : '↓'}</span></button>}
      </th>)}
      <th scope="col">Actions</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.id}>
        {keys.map(key => <td key={key}>{cell(row, key)}</td>)}
        <td><Button onClick={() => onEdit(row)}>Edit</Button></td>
      </tr>)}</tbody></table>{!rows.length && <p className="empty">No matching records.</p>}</div>
  </>
}


const directoryDefaults = { city: '', status: '', service: '', activity: 'active', role: '', team: '' }

export function LiveDirectory({ workspace, ownWorkspace, name, kind, role, onExpired, initial, rememberView, keepDirectory, navigate, guide }) {
  const [ownership,showOwnership]=useState(initial?.view==='ownership')
  const [area,setArea]=useState('')
  const [owners,setOwners]=useState([])
  const [query, setQuery] = useState(initial?.query || '')
  const [revision, setRevision] = useState(0)
  const [notice, setNotice] = useState('')
  const [edit, setEdit] = useState(initial?.view === 'add' ? {id: null} : initial?.record || null)
  const [typeImport,setTypeImport] = useState(false)
  const [showImport, setShowImport] = useState(initial?.view === 'import')
  const [managed, setManaged] = useState(Boolean(initial?.managed))
  const [employeeView, setEmployeeView] = useState(initial?.support ? 'support' : initial?.view)
  const showTeams = employeeView === 'teams'
  const showSupport = employeeView === 'support'
  const [folded, setFolded] = useState(false)
  const [importMounted, setImportMounted] = useState(showImport)
  const dirty = React.useRef(false)
  const panel = React.useRef(null)
  const editing = edit != null && !folded
  function changeEdit(next) {
    if (panel.current?.querySelector('button[type=submit]:disabled[data-saving]')) return
    if (edit && next && edit.id === next.id) { setFolded(!folded); return }
    if (dirty.current && !window.confirm('Discard unsaved changes to this record?')) return
    dirty.current = false
    setNotice('')
    setEdit(next)
    setFolded(false)
  }
  useDraftGuard(()=>dirty.current)
  const [teamsMounted, mountTeams] = useState(showTeams)
  const [supportMounted, mountSupport] = useState(showSupport)
  const [inactiveEmployees, setInactiveEmployees] = useState(initial?.view === 'inactive')
  const enabled = useEnabled()
  const [mapOpen, setMapOpen] = useState(false)
  const directPending = ownWorkspace && enabled('Areas & Maps') && initial?.view==='pending'
  const [territoryView,setTerritoryView] = useState(directPending?'pending':'own')
  const [planning, setPlanning] = useState(directPending)
  function openOwnership(view) {
    setTerritoryView(view); setPlanning(true); setMapOpen(false); setManaged(false); setArea('')
    showOwnership(false); setNotice('')
  }
  const canReviewAddresses = kind === 'stores' && enabled('GPS Activity & Store Visits') && ['Manager','Admin'].includes(role)
  const [addressReview, showAddresses] = useState(false)
  const [showHomes, setShowHomes] = useState(null)
  const [order, setOrder] = useState(initial?.order || { sort: '', direction: 'asc' })
  const [request, setRequest] = useState({ query: initial?.query || '', page: initial?.number || 1 })
  const [filters, setFilters] = useState(() => initial?.filters || (kind === 'employees'
    ? {...directoryDefaults, activity: initial?.activeOnly ? 'active' : 'all'} : directoryDefaults))
  useEffect(() => {
    const timer = setTimeout(() => setRequest(current => current.query === query ? current : { query, page: 1 }), 250)
    return () => clearTimeout(timer)
  }, [query])
  useEffect(()=>{
    keepDirectory({workspace,page:kind==='employees'?'Employees':'Stores',filters,query,order,number:request.page,managed,record:editing && edit.id ? {id:edit.id,store_number:edit.store_number,full_name:edit.full_name} : null})
  },[keepDirectory,workspace,kind,filters,query,order,request.page,managed,editing,edit])
  const employees = kind === 'employees'
  const scope = employees ? { activity: inactiveEmployees ? 'inactive' : filters.activity, team: filters.team, role: filters.role } : filters
  const params = new URLSearchParams({ q: request.query, page: request.page, rev: revision, ...scope, ...order })
  const path = 'workspaces/' + workspace + (employees ? '/employee-register' : '/store-register')
  const browsing = !managed && !showTeams && !showSupport
  const view = managed ? 'managed' : showTeams || showSupport ? employeeView : editing && edit?.id === null && !inactiveEmployees ? 'add'
    : showImport ? 'import' : inactiveEmployees ? 'inactive' : ownership ? 'ownership' : ''
  const [storage, setStorage] = useState(null)
  // Keep the same URL during the first response so the directory is not fetched twice.
  const initialQuery = React.useRef(params.toString())
  if (initialQuery.current === params.toString()) params.set('mapping_status', '1')
  const { data, pending, error } = useResource(browsing ? path + '?' + params : null, onExpired, browsing)
  useEffect(() => {
    if (data?.mapping_storage && !pending) setStorage(data.mapping_storage)
  }, [data, pending])
  useEffect(() => { rememberView(view, storage) }, [view, storage, rememberView])
  const updating = pending || query !== request.query
  const canDownload = data?.total > 0 && !error && !updating
  const resetFilters = () => {
    setQuery(''); setFilters(employees ? {...directoryDefaults, activity:'all'} : directoryDefaults); setOrder({ sort: '', direction: 'asc' })
    setRequest({ query: '', page: 1 })
  }
  const changeFilter = key => value => {
    setFilters(current => ({ ...current, [key]: value }))
    setRequest(current => ({ ...current, page: 1 }))
  }
  const exportUrl = format => '/api/' + path + '?' + new URLSearchParams({ ...scope, ...order, q: query, format })
  const title = employees ? 'Employees' : 'Stores'
  const pageCount = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1
  const switcher = !employees && ['Manager', 'Admin'].includes(role) && <div className="store-scope" role="group" aria-label="Store directory scope">
    <Select label="Store scope" value={managed ? area ? 'area:'+area : 'all' : 'local'}
      options={[{value:'local',label:(ownWorkspace?'My Stores · ':'Workspace · ')+name},{value:'all',label:'Managed areas only · excludes my stores'},
        ...owners.map(owner=>({value:'area:'+owner,label:owner+' (read-only)'}))]}
      onChange={value=>{setPlanning(false);setArea(value.startsWith('area:')?value.slice(5):'');setManaged(value!=='local')}}/>
  </div>
  function switchEmployeeView(next) {
    setEmployeeView(next)
    setManaged(next === 'managed')
    if (next === 'teams') mountTeams(true)
    if (next === 'support') mountSupport(true)
    if (next === 'list' || next === 'inactive') {
      setInactiveEmployees(next === 'inactive')
      setRequest(current => ({ ...current, page: 1 }))
    }
  }
  const employeeViews = employees && <div className="directory-tabs employee-views" role="group" aria-label="Employee views">
    <Button variant={browsing && !inactiveEmployees ? 'primary' : 'secondary'} aria-pressed={browsing && !inactiveEmployees}
      onClick={() => switchEmployeeView('list')}>Employee list</Button>
    <Button variant={showTeams ? 'primary' : 'secondary'} aria-pressed={showTeams}
      onClick={() => switchEmployeeView('teams')}>Teams</Button>
    <Button variant={showSupport ? 'primary' : 'secondary'} aria-pressed={showSupport}
      onClick={() => switchEmployeeView('support')}>Support team</Button>
    <Button variant={browsing && inactiveEmployees ? 'primary' : 'secondary'} aria-pressed={browsing && inactiveEmployees}
      onClick={() => switchEmployeeView('inactive')}>Inactive employees</Button>
    {['Manager', 'Admin'].includes(role) && <>
      <Button variant={managed ? 'primary' : 'secondary'} aria-pressed={managed}
        onClick={() => switchEmployeeView('managed')}>Managed areas</Button>
    </>}
  </div>
  const formVisible = browsing && editing && Boolean(edit?.inactive) === inactiveEmployees
  const workbook = React.useRef(null)
  useEffect(() => {
    if (formVisible) focusTask(panel.current)
  }, [formVisible, edit])
  useEffect(() => {
    if (showImport) focusTask(workbook.current)
  }, [showImport])
  const saved = message => {
    dirty.current = false
    setEdit(null)
    setNotice(message || (employees ? 'Employee saved.' : 'Store saved.'))
    setRevision(value => value + 1)
  }
  return <><div className="page-title"><h1>{title}</h1></div>
    {employeeViews}
    {browsing && !planning && <form className="directory-search" role="search" aria-label={'Search ' + kind}
      onSubmit={event => {
        event.preventDefault()
        const heading = document.querySelector('#directory-results h2')
        if (heading) {
          heading.tabIndex = -1
          heading.focus({preventScroll:true})
          heading.scrollIntoView({block:'center'})
        }
      }}>
      <SearchBox value={query} onChange={setQuery} placeholder={'Search ' + kind + '…'} />
      <Button type="submit">Show results{!updating && data && !error ? ' · ' + data.total.toLocaleString() : ''}</Button>
    </form>}
    {employees ? browsing && <div>
      <p>Add the people who service your stores. Select their role and home location for routing. Website accounts control who can sign in.</p>
      <Button destination="PMT Monthly Scheduler" navigate={navigate}>Review PMT monthly targets</Button>
    </div> : <>
      {browsing && <p>Import your stores, then check missing coordinates before assigning work.</p>}
      <div className="filterbar">
        {enabled('Areas & Maps') && <Button icon={MapPin} aria-expanded={planning} onClick={() => {
          setTerritoryView('own'); setPlanning(!planning); setMapOpen(false); setManaged(false); setArea('')
        }}>{planning ? 'Close territory planner' : ownWorkspace ? 'My stores map' : 'Workspace store map'}</Button>}
        {enabled('Areas & Maps') && (['Manager', 'Admin'].includes(role)
          ? <Button icon={MapPin} aria-expanded={mapOpen} onClick={() => {setPlanning(false); setMapOpen(!mapOpen)}}>{mapOpen ? 'Close store map' : 'Map all stores'}</Button>
          : <Button icon={MapPin} onClick={() => navigate('Areas & Maps', '', { view: 'overview' })}>Map all stores</Button>)}
        {!planning && switcher}
        {ownWorkspace && !planning && enabled('Areas & Maps') && <>
          <Button onClick={()=>openOwnership('send')}>Transfer Stores</Button>
          <TransferLink workspace={workspace} revision={revision} onExpired={onExpired} onClick={()=>openOwnership('pending')}/>
          <Button onClick={()=>openOwnership('history')}>Transfer history</Button>
        </>}
        <Button aria-expanded={ownership} onClick={()=>showOwnership(!ownership)}>ASM Ownership</Button>
        <Button destination="Areas & Maps" navigate={navigate}>Edit service assignments</Button>
      </div>
      {planning && notice && <p role="status">{notice}</p>}
      {planning && enabled('Areas & Maps') && <Suspense fallback={<Pending />}>
        <StoreTerritory view={territoryView} setView={setTerritoryView} key={revision} workspace={workspace} own={ownWorkspace} name={name} onExpired={onExpired}
          canSave={!edit && !showImport} onRefresh={result => {
            setNotice(result?.message || (result ? result.released + (result.released===1?' store':' stores') + ' released · ' + result.remaining + ' active stores remain.' : ''))
            setRequest(r=>({...r,page:1})); setRevision(v => v + 1)
          }} />
      </Suspense>}
      {mapOpen && enabled('Areas & Maps') && <Suspense fallback={<Pending />}>
        <ManagedMap workspace={workspace} onExpired={onExpired} includeOwn />
      </Suspense>}
      {ownership && <section className="panel">
        <h2>ASM Ownership</h2>
        <p>Current inventory · {name}. Store records belong to the selected workspace. Changing service assignments does not transfer records between areas.</p>
        {['Manager','Admin'].includes(role) && <p>Choose Managed areas only to see the areas you oversee. Map all stores also includes your own workspace. Use Workspace above to edit a permitted inventory.</p>}
        <p>Send a direct transfer with Transfer Stores. For stores owned by another ASM, scan a workbook and request them in the ownership review. The current ASM keeps ownership until the other party approves.</p>
        {ownWorkspace && enabled('Areas & Maps') && !planning && <Button onClick={()=>openOwnership('all')}>View all authorized ASM stores</Button>}
      </section>}
    </>}
    {supportMounted && <div hidden={!showSupport}>
      <Suspense fallback={<Pending/>}><SupportContacts key={workspace} workspace={workspace} visible={showSupport} onExpired={onExpired} initial={initial?.support}/></Suspense>
    </div>}
    {!planning && browsing && notice && <SavedNotice key={revision}>{notice}</SavedNotice>}
    {managed && (employees ? <ManagedEmployees onExpired={onExpired} /> : <ManagedStores key={area} owner={area} onOwners={setOwners} onExpired={onExpired} />)}
    {teamsMounted && <div hidden={!showTeams}>
      <Suspense fallback={<Pending />}><EmployeeTeams key={workspace} employeeRevision={revision} initialTeamId={initial?.teamId} initialQuery={initial?.query} workspace={workspace} onExpired={onExpired} /></Suspense>
    </div>}
    {browsing && <div className="filterbar">
      {!inactiveEmployees && <Button variant={employees && !formVisible ? "primary":"secondary"} aria-expanded={formVisible && !edit?.id}
        onClick={() => changeEdit({ id: null })}>
        {formVisible && !edit?.id ? (employees ? '− Collapse Employee Form' : '− Collapse Store Form')
          : (employees ? '+ Add Employee' : '+ Add Store')}</Button>}
      {edit?.id && Boolean(edit.inactive) === inactiveEmployees && <Button aria-expanded={formVisible} onClick={() => setFolded(!folded)}>
        {formVisible ? '− Collapse' : '+ Resume'} edit · {edit.full_name || edit.store_number || '#' + edit.id}</Button>}
      <Button aria-expanded={showImport} variant={!employees && !showImport && !formVisible?'primary':'secondary'} onClick={() => { setMapOpen(false); setImportMounted(true); setShowImport(!showImport) }}>
        {showImport ? '− Collapse workbook review' : employees ? 'Import Employees' : 'Import Stores'}</Button>
      {!employees && <Button aria-expanded={typeImport} onClick={()=>setTypeImport(!typeImport)}>{typeImport?'Close store types import':'Import store types'}</Button>}
      {canReviewAddresses && <Button aria-expanded={addressReview} onClick={()=>showAddresses(!addressReview)}>Find missing store addresses</Button>}
      {employees && !inactiveEmployees && <Button aria-expanded={!!showHomes} onClick={() => setShowHomes(value => !value)}>Fix home coordinates</Button>}
    </div>}
    {employees && showHomes !== null && <div hidden={!browsing || inactiveEmployees || !showHomes}>
      <Suspense fallback={<Pending />}>
      <EmployeeHomes key={workspace} workspace={workspace} revision={revision} onExpired={onExpired}
        onSaved={() => setRevision(value => value + 1)} />
      </Suspense></div>}
    <div hidden={!formVisible} ref={panel} onChangeCapture={() => { dirty.current = true }}>
      {edit && (employees ? <Suspense fallback={<Pending />}><EmployeeProfile navigate={navigate} key={edit.id ?? 'new'} workspace={workspace}
        guide={guide} identifier={edit.id} onExpired={onExpired} onClose={() => changeEdit(null)} onSaved={saved} /></Suspense>
        : <StoreForm area={name} key={edit.id ?? 'new'} workspace={workspace} identifier={edit.id}
          onExpired={onExpired} onClose={() => changeEdit(null)} onSaved={saved} />)}
    </div>
    {browsing && !employees && typeImport && <Suspense fallback={<Pending/>}>
      <StoreTypeImport key={workspace} workspace={workspace} onExpired={onExpired} onSaved={()=>setRevision(v=>v+1)}/>
    </Suspense>}
    {importMounted && <div ref={workbook} hidden={!showImport || !browsing}><Suspense fallback={<Pending />}>
      <StoreImport key={workspace} workspace={workspace} employees={employees} onStorage={setStorage}
        onRequested={()=>setRevision(v=>v+1)}
        onExpired={onExpired} onClose={() => {setShowImport(false);setImportMounted(false)}} onImported={() => {setRevision(value => value + 1);if(canReviewAddresses)showAddresses(true)}} />
    </Suspense></div>}
    {browsing && canReviewAddresses && addressReview && <Suspense fallback={<Pending/>}>
      <StoreAddresses key={workspace+':'+revision} workspace={workspace} onExpired={onExpired} onSaved={()=>setRevision(v=>v+1)}/>
    </Suspense>}
    {browsing && !planning && <Panel id="directory-results"
      title={employees ? (inactiveEmployees ? 'Inactive employees' : 'Employee directory') : 'Store directory'}>
      {employees && data?.options && <div className="filterbar">
        {!inactiveEmployees && <Select label="Directory status" value={filters.activity}
          onChange={value => {
            setFilters(current => ({...current, activity:value, team:'', role:''}))
            setRequest(current => ({...current, page:1}))
          }} options={[{label:'All employees',value:'all'},{label:'Active employees',value:'active'}]} />}
        <Select label="Role" value={filters.role} onChange={changeFilter('role')} options={[
          { label: 'All roles', value: '' }, ...data.options.roles,
        ]} />
        <Select label="Team" value={filters.team} onChange={changeFilter('team')} options={[
          { label: 'All teams', value: '' }, ...data.options.teams,
        ]} />
        <Button onClick={resetFilters}>Reset directory filters</Button>
        {canDownload && <><a className="button secondary" href={exportUrl('xlsx')}>Download Excel</a>
          <a className="button secondary" href={exportUrl('csv')}>Download CSV</a></>}
      </div>}
      {!employees && data?.options && !error && !pending && <p>{name} · {data.options.active_count} active · {data.options.inactive_count} inactive · {data.options.missing_count} active {data.options.missing_count===1?'store':'stores'} missing coordinates</p>}
      {!employees && data?.options && <div className="filterbar">
        <Select label="Active status" value={filters.activity} onChange={changeFilter('activity')} options={[
          { label: 'Active stores', value: 'active' }, { label: 'Inactive stores', value: 'inactive' },
          { label: 'All stores', value: 'all' },
        ]} />
        <details className="extra-tools"><summary>More filters {Object.values({city:filters.city,status:filters.status,service:filters.service}).filter(Boolean).join(' · ')}</summary>
          <div className="filterbar">
        <Select label="City" value={filters.city} onChange={changeFilter('city')} options={[
          { label: 'All cities', value: '' }, { label: 'Missing city', value: '__missing__' }, ...data.options.cities,
        ]} />
        <Select label="Store status" value={filters.status} onChange={changeFilter('status')} options={[
          { label: 'All statuses', value: '' }, ...data.options.statuses,
        ]} />
        <Select label="Service type" value={filters.service} onChange={changeFilter('service')} options={[
          { label: 'All service types', value: '' }, ...data.options.services,
        ]} />
          </div>
        </details>
        <Button onClick={resetFilters}>Reset directory filters</Button>
        {canDownload && <><a className="button secondary" href={exportUrl('xlsx')}>Download Excel</a>
          <a className="button secondary" href={exportUrl('csv')}>Download CSV</a></>}
      </div>}
      {updating && data && <p role="status">Updating directory…</p>}
      {error && data && <p role="alert">{error}</p>}
      {data ? <>
      <DirectoryTable rows={data.rows} employees={employees} inactive={inactiveEmployees} order={order} onEdit={row => changeEdit({...row,inactive:inactiveEmployees})}
        onSort={sort => {
          setOrder({ sort, direction: sort === order.sort && order.direction === 'asc' ? 'desc' : 'asc' })
          setRequest(current => ({ ...current, page: 1 }))
        }} />
      <div className="pagination"><span>{data.total} results</span><div><Button icon={ChevronLeft} disabled={request.page === 1} onClick={() => setRequest({ ...request, page: request.page - 1 })}>Previous</Button><span>{request.page} / {pageCount}</span><Button icon={ChevronRight} disabled={request.page >= pageCount} onClick={() => setRequest({ ...request, page: request.page + 1 })}>Next</Button></div></div>
      </> : <Pending error={error} />}
    </Panel>}
  </>
}

export function ManagedEmployees({ onExpired, scope = {} }) {
  const [role, setRole] = useState('')
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  useEffect(() => {
    const timer = setTimeout(() => { setQuery(search); setPage(1) }, 250)
    return () => clearTimeout(timer)
  }, [search])
  const params = new URLSearchParams({ ...scope, q: query, role, page })
  const { data, error } = useResource('managed-employees?' + params, onExpired, true)
  const fields = { 'Managed Area': 'Managed area', full_name: 'Employee', employee_number: 'Employee number',
    role: 'Role', team_name: 'Team', phone: 'Phone', email: 'Email', truck_number: 'Truck',
    home_city: 'Home city', home_state: 'Home state', active: 'Status' }
  return <Panel title="Employees across managed areas" subtitle="Choose an individual workspace to edit employee records.">
    {data && <div className="stats">
      {Object.entries({ areas: 'Managed areas', active: 'Active employees', pmt: 'Active PMTs', calibration: 'Active Calibration' })
        .map(([key, label], index) => <Stat key={key} icon={Users} tone={['violet', 'mint', 'blue', 'orange'][index]}
          label={label} value={data.totals[key]} />)}
    </div>}
    {data?.totals.unavailable.length > 0 && <p role="status">Employee data unavailable for {data.totals.unavailable.join(', ')}.</p>}
    <div className="filterbar">
      <SearchBox value={search} onChange={setSearch} placeholder="Search managed employees…" />
      <Select label="Role" value={role} onChange={value => { setRole(value); setPage(1) }}
        options={[{ label: 'All roles', value: '' }, ...(data?.choices.roles || [])]} />
      {data?.total > 0 && ['xlsx', 'csv'].map(format => <a key={format} className="button secondary"
        href={'/api/managed-employees?' + new URLSearchParams({ ...scope, q: search, role, format })}>Download {format === 'xlsx' ? 'Excel' : 'CSV'}</a>)}
    </div>
    {error || !data ? <Pending error={error} /> : <>
      {data.rows.length ? <div className="table-wrap"><table><thead><tr>
        {Object.values(fields).map(label => <th key={label} scope="col">{label}</th>)}
      </tr></thead><tbody>{data.rows.map((row, index) => <tr key={index}>
        {Object.keys(fields).map(field => <td key={field}>{field === 'active' ? (row.active ? 'Active' : 'Inactive') : row[field] || '—'}</td>)}
      </tr>)}</tbody></table></div> : <p className="empty">No managed employees match these filters.</p>}
      <div className="pagination"><span>{data.total} records</span><div>
        <Button disabled={page === 1} onClick={() => setPage(value => value - 1)}>Previous</Button>
        <span>Page {page}</span><Button disabled={page * 25 >= data.total} onClick={() => setPage(value => value + 1)}>Next</Button>
      </div></div>
    </>}
  </Panel>
}

const managedStoreFields = { 'Managed Area': 'Managed area', store_number: 'Store', store_name: 'Store name',
  address: 'Street address', city: 'City', state: 'State', assigned_pmt: 'PMT technician',
  assigned_brand: 'BET technician', assigned_calibration: 'Calibration technician',
  pmt_team: 'PMT team', brand_team: 'BET team', calibration_team: 'Calibration team',
  service_type: 'Service type', store_status: 'Status' }

export function ManagedStores({ onExpired, scope = {}, owner='', onOwners }) {
  const [filters, setFilters] = useState({ q: '', number: '', owner, city: '', state: '', setup: '' })
  const [page, setPage] = useState(1)
  const [query, setQuery] = useState(filters)
  useEffect(() => {
    const timer = setTimeout(() => { setQuery(filters); setPage(1) }, 200)
    return () => clearTimeout(timer)
  }, [filters])
  const params = new URLSearchParams({ ...scope, ...query, page })
  const { data, error, pending } = useResource('managed-stores?' + params, onExpired, true)
  useEffect(()=>{ if(data && onOwners) onOwners(data.choices.owner) },[data,onOwners])
  const setFilter = key => value => setFilters(current => ({ ...current, [key]: value }))
  return <Panel title="Stores across managed areas" subtitle={scope.reporting_manager
    ? 'Only areas reporting to this manager. The manager’s own workspace is excluded.'
    : 'This directory excludes your own workspace. Each area counts its own active store records.'}>
    {data && <div className="stats">
      <Stat icon={Users} tone="violet" label="Managed areas with stores" value={data.totals.areas} />
      <Stat icon={Store} tone="mint" label="Managed store records" value={data.totals.stores.toLocaleString()} />
      <Stat icon={Store} tone="orange" label="Missing coordinates" value={data.totals.missing_coordinates} />
    </div>}
    {data?.totals.unavailable.length > 0 && <p role="status">Store data unavailable for {data.totals.unavailable.join(', ')}.</p>}
    <div className="filterbar">
      <SearchBox value={filters.number} onChange={setFilter('number')} placeholder="Search store number" />
      <SearchBox value={filters.q} onChange={setFilter('q')} placeholder="Search all store fields" />
      {Object.entries({ ...(!onOwners && {owner:'Managed area'}), city: 'City', state: 'State' }).map(([key, label]) => <Select key={key}
        label={label} value={filters[key]} onChange={setFilter(key)}
        options={[{ label: 'All', value: '' }, ...(data?.choices[key] || [])]} />)}
      <Select label="Setup" value={filters.setup} onChange={setFilter('setup')} options={[
        { label: 'All', value: '' }, { label: 'Missing coordinates', value: 'missing' },
        { label: 'No assignment', value: 'unassigned' }, { label: 'Assigned', value: 'assigned' },
      ]} />
      {data?.total > 0 && !pending && !error && query===filters && ['xlsx', 'csv'].map(format => <a key={format} className="button secondary"
        href={'/api/managed-stores?' + new URLSearchParams({ ...scope, ...filters, format })}>Download {format === 'xlsx' ? 'Excel' : 'CSV'}</a>)}
    </div>
    {error || !data ? <Pending error={error} /> : <>
      {data.rows.length ? <div className="table-wrap"><table><thead><tr>
        {Object.values(managedStoreFields).map(label => <th key={label} scope="col">{label}</th>)}
      </tr></thead><tbody>{data.rows.map((row, index) => <tr key={index}>
        {Object.keys(managedStoreFields).map(field => <td key={field}>{row[field] || '—'}</td>)}
      </tr>)}</tbody></table></div> : <p className="empty">No managed stores match these filters.</p>}
      <div className="pagination"><span>{data.total} records</span><div>
        <Button disabled={page === 1} onClick={() => setPage(value => value - 1)}>Previous</Button>
        <span>Page {page}</span>
        <Button disabled={page * 25 >= data.total} onClick={() => setPage(value => value + 1)}>Next</Button>
      </div></div>
    </>}
  </Panel>
}

export function StoreForm({ workspace, area, identifier, onExpired, onClose, onSaved }) {
  const base = 'workspaces/' + workspace + '/stores'
  const path = identifier ? base + '/' + identifier : base
  const { data, error } = useResource(identifier ? path : null, onExpired)
  return <Panel title={identifier ? 'Edit store details' : 'Add store'} action={<Button onClick={onClose}>Close form</Button>}>
    {data && <DirectorySummary store row={data} {...{path,identifier,onExpired}}/>}
    {identifier && !data ? <Pending error={error} />
      : <StoreFields key={identifier ?? 'new'} row={data} path={path} lookupPath={base + '/coordinates'} onExpired={onExpired} onSaved={onSaved} />}
    {data && <p>Inventory · {area} · Store {data.store_number} · {data.service_type || 'Standard'} · {data.service_type==='CODO'?'CODO':'Non-CODO'} · {['CODO','COCM'].includes(data.service_type)?'Excluded from field service':'Standard field service'}</p>}
    {data && <StoreRelated path={path} assignments={data.assignments} onExpired={onExpired} />}
  </Panel>
}

const storeRecordTabs = { assignments: 'Assignments', followups: 'Open follow-ups', deferred: 'Deferred work orders',
  schedule: 'Schedule history', files: 'Uploaded files' }
const storeRecordLabel = key => key.replaceAll('_', ' ').replace(/^./, character => character.toUpperCase())

function StoreRelated({ path, assignments, onExpired }) {
  const enabled = useEnabled()
  const [tab, setTab] = useState('assignments')
  const [page, setPage] = useState(1)
  const { data, error } = useResource(tab === 'assignments' ? null : path + '/related/' + tab + '?page=' + page, onExpired)
  const fields = Object.keys(data?.rows[0] || {}).filter(field => !['id', 'available'].includes(field))
  return <section aria-label="Related store records">
    <div className="filterbar" aria-label="Store record views" role="group">
      {Object.entries(storeRecordTabs).filter(([key]) => enabled({followups:'Follow-Ups',deferred:'Deferred Work Orders',visits:'Site Visits',schedule:'View Schedule'}[key])).map(([key, label]) => <Button key={key} variant={tab === key ? 'primary' : 'secondary'}
        aria-pressed={tab === key} onClick={() => { setTab(key); setPage(1) }}>{label}</Button>)}
    </div>
    {tab === 'assignments' ? <div className="table-wrap"><table>
      <thead><tr><th scope="col">Service</th><th scope="col">Technician</th><th scope="col">Team</th></tr></thead>
      <tbody>{[['PMT', 'pmt'], ['Brand Enhancement', 'brand'], ['Calibration', 'calibration']].map(([label, key]) => <tr key={key}>
        <th scope="row">{label}</th><td>{assignments['assigned_' + key] || 'Unassigned'}</td>
        <td>{assignments[key + '_team'] || 'Unassigned'}</td>
      </tr>)}</tbody>
    </table></div> : !data ? <Pending error={error} /> : <>
      {data.rows.length ? <div className="table-wrap"><table><thead><tr>
        {fields.map(field => <th key={field} scope="col">{storeRecordLabel(field)}</th>)}
        {tab === 'files' && <th scope="col">File access</th>}
      </tr></thead><tbody>{data.rows.map(row => <tr key={row.id}>
        {fields.map(field => <td key={field}>{typeof row[field] === 'boolean' ? (row[field] ? 'Yes' : 'No') : row[field] ?? '—'}</td>)}
        {tab === 'files' && <td>{row.available
          ? <a className="button secondary" href={'/api/' + path + '/attachments/' + row.id}>Download {row.file_name}</a>
          : 'Original file unavailable'}</td>}
      </tr>)}</tbody></table></div> : <p className="empty">No records for this store.</p>}
      {(page > 1 || data.has_more) && <div className="pagination">
        <Button disabled={page === 1} onClick={() => setPage(value => value - 1)}>Previous</Button>
        <span>Page {page}</span>
        <Button disabled={!data.has_more} onClick={() => setPage(value => value + 1)}>Next</Button>
      </div>}
    </>}
  </section>
}

function StoreFields({ row, path, lookupPath, onExpired, onSaved }) {
  const [match, setMatch] = useState(null)
  const [attempts, setAttempts] = useState([])
  const [types,setTypes] = useState(row?.store_types || [])
  const [service, setService] = useState(row?.service_type || 'Standard')
  const [lat, setLat] = useState(row?.latitude ?? '')
  const [lon, setLon] = useState(row?.longitude ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const reclassifying = service !== 'Standard' && service !== (row?.service_type || 'Standard')
  const fields = { store_name: 'Store name', address: 'Street address', city: 'City', state: 'State', zip: 'ZIP',
    market: 'Market', district: 'District', area: 'Area', store_status: 'Store status', priority: 'Priority' }
  const save = async event => {
    event.preventDefault()
    const values = Object.fromEntries(new FormData(event.currentTarget))
    const locate = event.nativeEvent.submitter?.value === 'locate'
    let lookup = match
    setAttempts([])
    setBusy(true)
    setError('')
    try {
      if (locate || (!row && lat === '' && lon === '')) {
        const found = await post(lookupPath, { include_match: true, address: values.address,
          city: values.city, state: values.state, zip: values.zip })
        if (found.attempts) {
          setAttempts(found.attempts)
          throw new Error('No matching coordinates. Correct the address or enter latitude and longitude.')
        }
        lookup = found
        setMatch(found)
        setLat(found.latitude); setLon(found.longitude)
        values.latitude = found.latitude
        values.longitude = found.longitude
      }
      if (locate) return
      const payload = { ...values, store_types: types, service_type: service, active: row ? values.active === 'on' : true,
        confirm_service_change: values.confirm_service_change === 'on', version: row?.updated_at }
      const result = await api(path, { method: row ? 'PATCH' : 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
      onSaved(['Store ' + result.number + ' ' + result.action, result.assigned ? 'Assignments retained' : 'Unassigned',
        result.latitude != null && result.longitude != null && [result.latitude, result.longitude].join(', '),
        lookup && lookup.match + ' (' + lookup.quality + ')',
        reclassifying && result.removed_stops + ' open stops and ' + result.removed_backlog + ' backlog rows removed',
      ].filter(Boolean).join(' · '))
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally { setBusy(false) }
  }
  return <form onSubmit={save} onChange={event => {
    const field = event.target.name
    if (['address', 'city', 'state', 'zip'].includes(field)) {
      if (match) { setLat(''); setLon('') }
      setMatch(null); setAttempts([])
    } else if (['latitude', 'longitude'].includes(field)) setMatch(null)
  }}>
    <div className="filterbar">
      <label className="select-control">Store number<input name="store_number" defaultValue={row?.store_number ?? ''}
        readOnly={!!row} required maxLength={80} /></label>
      {Object.entries(fields).map(([key, label]) => <label className="select-control" key={key}>{label}
        <input name={key} defaultValue={row?.[key] ?? ''} placeholder={key === 'priority' ? 'Medium' : key === 'store_status' ? 'Not Started' : ''} />
      </label>)}
      <label className="select-control">Latitude<input name="latitude" type="number" step="any" min="-90" max="90" value={lat} onChange={event => setLat(event.target.value)} /></label>
      <label className="select-control">Longitude<input name="longitude" type="number" step="any" min="-180" max="180" value={lon} onChange={event => setLon(event.target.value)} /></label>
      <Button type="submit" value="locate" formNoValidate disabled={busy}>Find coordinates</Button>
      {match && <p role="status">{match.match} · {match.quality}</p>}
      {!!attempts.length && <details><summary>Lookup attempts</summary><ul>{attempts.map((attempt, index) =>
        <li key={index}>{attempt.source} · {attempt.result}</li>)}</ul></details>}
      <Select label="Service type" value={service} options={['Standard', 'COCM', 'CODO']} onChange={setService} />
      {row && <label><input name="active" type="checkbox" defaultChecked={row.active} /> Active store</label>}
    </div>
    <div className="filterbar">
      <fieldset><legend>Store types · Select any combination</legend>
        <div className="filterbar">{storeTypes.map(type=><label className="checkbox-row" key={type}>
          <input type="checkbox" checked={types.includes(type)}
            onChange={e=>setTypes(e.target.checked?[...types,type]:types.filter(v=>v!==type))}/> {type}
        </label>)}</div>
        <small>These labels leave service eligibility unchanged.</small>
      </fieldset>
      <label className="select-control">Store notes<textarea name="notes" maxLength={8000} defaultValue={row?.notes ?? ''} /></label>
      {reclassifying && <label><input type="checkbox" name="confirm_service_change" required />
        Confirm removal of field-service assignments, open schedule stops and backlog
      </label>}
      <Button type="submit" variant="primary" disabled={busy}>{busy ? 'Working…' : 'Save store'}</Button>
    </div>
    {error && <p role="alert">{error}</p>}
  </form>
}
