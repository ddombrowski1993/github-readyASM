import {SectionHint} from './ContextHelp'
import {ToolPage, ToolAction} from './ToolExports'
import { useEnabled } from './availability'
import EmployeeClaims from './EmployeeClaims'
import React, { useState } from 'react'
import { Building2, CalendarDays, ClipboardList, MapPin, Store, Users } from 'lucide-react'
import { Button, Panel, Progress, SearchBox, Select, Stat } from './ui'
import { ManagedStores, ManagedEmployees, Pending, PmtTrend, useResource } from './live'
import { Grid, ManagedFollowups, ManagedDeferred, Pager } from './workflows'
import ManagedAccountSummary from './ManagedAccountSummary'

const ManagedMap = React.lazy(() => import('./ManagedMap'))

const comparisonLabels = {
  'Employees Off Today': 'Attendance events today',
  'PMT Carryover Stores': 'PMT carryover in schedule backlog',
  'PMT Overdue Stores': 'PMT overdue in schedule backlog',
}

const sections = {
  'Managed area breakdown': ['Active Stores', 'Brand Scheduled Today', 'Brand Completed This Week',
    'Calibration Scheduled Today', 'Calibration Completed This Week', 'Brand Delayed', 'Calibration Delayed',
    'PMT Scheduled This Month', 'PMT Carryover Stores', 'PMT Stores Not Scheduled', 'PMT Overdue Stores',
    'Open Follow-Ups', 'Overdue Follow-Ups', 'Employees Off Today', 'Needs Rescheduled', 'Unassigned Stores',
    'Schedule Problems', 'Duplicate Open Schedule Items', 'Paused Schedules', 'PMTs Missing Home',
    'PMTs With Zero Stores', 'Calibration Techs With Zero Stores', 'Database Status'],
  Operations: ['Active Stores', 'Active Employees', 'Active employees off', 'Employees Off Today', 'Deferred WOs Available',
    'Deferred WOs Completed', 'Open Follow-Ups', 'Overdue Follow-Ups', 'Completed Follow-Ups', 'Schedule Problems', 'Needs Rescheduled'],
  'PMT progress': ['PMT Scheduled This Month', 'PMT Completed This Month', 'PMT Remaining This Month',
    'PMT Not Completed This Month', 'PMT Carryover Stores', 'PMT Stores Not Scheduled', 'PMT Overdue Stores', 'PMT Expected By Today', 'PMT Technicians Behind Pace'],
  'Field teams': ['Brand Scheduled Today', 'Brand Completed This Week', 'Brand Remaining This Week', 'Brand Delayed',
    'Calibration Scheduled Today', 'Calibration Completed This Week', 'Calibration Remaining This Week', 'Calibration Delayed'],
  'Schedule health': ['Duplicate Open Schedule Items', 'Inactive Stores Scheduled', 'Paused Schedules',
    'PMTs Missing Home', 'PMTs With Zero Stores', 'Calibration Techs With Zero Stores', 'Calibration Missing Start'],
  'Store coverage': ['Brand Scheduled', 'PMT Scheduled', 'Calibration Scheduled', 'Missing Coordinates', 'Unassigned Stores', 'Database Status'],
}
const sorts = ['Highest completion', 'Lowest completion', 'Most scheduled', 'Most unfinished', 'Most active stores']
const scheduled = row => row['PMT Scheduled This Month']
const done = row => row['PMT Completed This Month']
const completion = row => scheduled(row) ? done(row) / scheduled(row) : null
function rank(a, b, order) {
  if (order === 'Most active stores') return b['Active Stores'] - a['Active Stores']
  if (order === 'Most scheduled') return scheduled(b) - scheduled(a)
  if (order === 'Most unfinished') return scheduled(b) - done(b) - (scheduled(a) - done(a))
  if (!scheduled(a) || !scheduled(b)) return scheduled(b) - scheduled(a)
  return (completion(b) - completion(a)) * (order === 'Lowest completion' ? -1 : 1)
}

function Comparison({ data, openArea, filters, update }) {
  const enabled = useEnabled()
  const dashboard = enabled('dashboard')
  const RankRow = dashboard ? 'button' : 'div'
  const available = Object.keys(sections).filter(group=>sections[group].some(key=>key in data.rows[0]))
  const sortChoices = sorts.filter(item=>item==='Most active stores' ? enabled('Stores') : enabled('PMT Monthly Scheduler'))
  const { section, order, query, page } = filters
  const activeSection = available.includes(section) ? section : available[0]
  const activeOrder = sortChoices.includes(order) ? order : sortChoices[0]
  const matches = data.rows.filter(row => [row['Managed Area'], row['Roll-Up Manager']].some(
    name => name.toLowerCase().includes(query.trim().toLowerCase()))).sort((a,b) => activeOrder ? rank(a,b,activeOrder) : 0)
  const rows = matches.slice((page - 1) * 25, page * 25)
  const columns = ['Managed Area', 'Roll-Up Manager', ...(sections[activeSection] || []).filter(key => key in data.rows[0])]
  return <Panel id="managed-comparison" action={<ToolAction name="comparison" params={{q:query,order:activeOrder,columns}}/>} title="Managed area comparison" subtitle={enabled('PMT Monthly Scheduler') ? "PMT completion uses recorded completed stops divided by monthly scheduled stops. Search filters the rankings and table." : "Search filters the area table."}>
    <div className="filterbar">
      <SearchBox value={query} onChange={value => update({ ...filters, query:value, page:1 })} placeholder="Find area or manager…" />
      {activeOrder && <Select label="Area ranking" value={activeOrder} options={sortChoices} onChange={value => update({ ...filters, order:value, page:1 })} />}
      {activeSection && <Select label="Comparison columns" value={activeSection} options={available} onChange={value => update({ ...filters, section:value })} />}
    </div>
    {'PMT Scheduled This Month' in data.rows[0] && <div className="rankings">{rows.map(row =>
      <RankRow className="rank-row pmt-rank" key={row.id} onClick={dashboard ? () => openArea(row.id) : undefined}>
        <b>{row['Managed Area']}</b><Progress value={scheduled(row) ? Math.round(completion(row) * 100) : null} />
        <span>{scheduled(row) ? row['PMT Month Progress'] + '%' : '—'}</span>
        <small>{scheduled(row) ? done(row) + ' / ' + scheduled(row) : 'No stops'}</small>
        <small>{scheduled(row) - done(row)} without completion</small>{dashboard && <small>Open workspace</small>}
      </RankRow>)}</div>}
    <Grid rows={rows} id="id" columns={Object.fromEntries(columns.map(name => [name, comparisonLabels[name] ?? name]))}
      action={dashboard && (row => <Button onClick={() => openArea(row.id)}>Open area</Button>)} />
    <Pager page={page} setPage={value => update({ ...filters, page:value })} total={matches.length} />
  </Panel>
}

const registers = {
  'Manager roll-up report': React.lazy(() => import('./Reports')),
  'Managed weather': React.lazy(() => import('./Weather')),
  Stores: ManagedStores, Employees: ManagedEmployees, 'Deferred Work Orders': ManagedDeferred,
  'Follow-Ups': ManagedFollowups,
  'Call-Off & PTO': React.lazy(() => import('./Attendance').then(m => ({default: m.ManagedAttendance}))),
  'View Schedule': React.lazy(() => import('./ViewSchedule').then(m => ({default: m.ManagedSchedule}))),
}

function StoreTrend({ manager, onExpired }) {
  const [open, setOpen] = useState(false)
  const [month, setMonth] = useState('')
  const params = new URLSearchParams({ month, ...(manager ? { reporting_manager: manager } : {}) })
  const { data, error } = useResource(open ? 'managed-dashboard/pmt?' + params : null, onExpired)
  const selected = data?.trend.find(row => row.month === data.month)
  return <details className="panel" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Monthly PMT store coverage<SectionHint title="Monthly PMT store coverage"/></summary>
    <ToolAction name="trend" params={{month:month || data?.month}}/>
    <label className="select-control">Coverage through<input type="month" value={month || data?.month || ''}
      onChange={event => setMonth(event.target.value)} /></label>
    {!data ? <Pending error={error} /> : <>
      {!!data.unavailable.length && <p role="alert">Excluded unavailable areas · {data.unavailable.join(', ')}</p>}
      <p>{data.areas} areas · Earlier months use the current reporting structure and current schedules. Each store number counts once per month. One recorded completion covers that store for the month. Unnumbered stores remain separate.</p>
      {selected ? <div className="import-counts">
        <span><b>{selected.completed} / {selected.scheduled}</b>Stores with completion</span>
        <span><b>{selected.visits}</b>Scheduled visits</span>
        <span><b>{selected.mixed}</b>Stores with both completed and unfinished visits</span>
      </div> : <p>No current PMT stores scheduled for {data.month} in the available areas.</p>}
      {!!data.trend.length && <PmtTrend stores month={data.month} trend={data.trend} onMonth={setMonth} />}
    </>}
  </details>
}

function Overview({ data, navigate, openArea, manager, onExpired, workspace }) {
  const enabled = useEnabled()
  const { distinct, unnumbered, totals: t } = data
  // This scope survives an in-page drill-down and resets for a new manager or workspace.
  const [comparison, setComparison] = useState({ section:'Operations', order:sorts[0], query:'', page:1 })
  const [registerName, setDetail] = useState('')
  const [schedule, setSchedule] = useState(null)
  const [showMap, setShowMap] = useState(true)
  const canMap = enabled('Areas & Maps') && enabled('Stores')
  const [allStores, setAllStores] = useState(false)
  const mapAll = () => {
    setAllStores(true)
    setShowMap(true)
    setDetail('Stores')
  }
  const Register = registers[registerName]
  const managed = (page, schedule = null) => () => {
    if (!manager && !(page === 'Stores' && canMap)) return navigate(page, '', { managed: true, schedule })
    setAllStores(false)
    setShowMap(true)
    setSchedule(schedule)
    setDetail(page)
  }
  const routes = (service, period, status = '') => {
    const [start,end] = data.periods[period]
    return managed('View Schedule', { start, end, status, work_type: service === 'Brand' ? 'Brand Enhancement' : service })
  }
  const scope = manager ? { reporting_manager: manager } : {}
  const storeViews = registerName === 'Stores' && canMap
  if (Register && (manager || storeViews)) return <>
    <div className="filterbar"><Button onClick={() => setDetail('')}>Back to comparison</Button>
      <strong>{manager ? data.managers[manager] : allStores && showMap ? 'All authorized workspaces' : 'All managed areas'} · {registerName}</strong>
      {storeViews && !manager && !(allStores && showMap) && <Button variant="primary" icon={MapPin} onClick={mapAll}>Map all stores</Button>}
      {storeViews && <Button onClick={() => { setAllStores(false); setShowMap(!showMap) }}>{showMap ? allStores ? 'Directory excluding my stores' : 'View store directory' : 'View store map'}</Button>}</div>
    <React.Suspense fallback={<p role="status">Loading managed records…</p>}>
      {storeViews && showMap
        ? <ManagedMap key={String(allStores)} workspace={workspace} onExpired={onExpired} scope={scope} fromManager includeOwn={allStores && !manager} />
        : <Register scope={scope} onExpired={onExpired} workspace={workspace}
        navigate={navigate} manager={manager} preset={registerName === 'View Schedule' ? schedule :
          { scope: 'managed', type: 'Manager Roll-Up' }} initial={{ scope: 'managed' }} />}
    </React.Suspense>
  </>
  const total = key => distinct[key] + (unnumbered[key] || 0)
  const detail = key => unnumbered[key] ? distinct[key] + ' distinct numbers · ' + unnumbered[key] + ' unnumbered' : 'Distinct numbers'
  return <>
    {(t || canMap) && <div className="filterbar manager-shortcuts">
      {t && <Button variant="primary" onClick={() => {
        const search = document.querySelector('#managed-comparison input')
        search?.focus({preventScroll:true})
        search?.scrollIntoView({block:'center'})
      }}>Find an area</Button>}
      {canMap && <Button icon={MapPin} onClick={manager ? managed('Stores') : mapAll}>{manager ? 'Map managed stores' : 'Map all stores'}</Button>}
      {canMap && !manager && <span>The map includes your own workspace and all areas you can access.</span>}
    </div>}
    {data.unavailable.length > 0 && <p className="panel" role="alert">Excluded unavailable workspaces · {data.unavailable.join(', ')}</p>}
    {!t ? <Panel title="No managed data available"><p>Review the account assignments and workspace availability.</p></Panel> : <>
      <div className="stats">
        {enabled('Stores') && <Stat label="Active stores · managed areas only" icon={Store} tone="blue" value={total('stores')} detail={detail('stores') + ' across areas'} onClick={managed('Stores')} />}
        {enabled('Employees') && <Stat label="Active employee records" icon={Users} tone="mint" value={distinct.employees + (unnumbered.employees || 0)}
          detail={distinct.employees + ' distinct numbers · ' + (unnumbered.employees || 0) + ' unnumbered'} onClick={managed('Employees')} />}
        {enabled('Deferred Work Orders') && <Stat label="Deferred WOs available" icon={ClipboardList} tone="orange" value={distinct.deferred + (unnumbered.deferred || 0)}
          detail={distinct.deferred + ' distinct numbers · ' + (unnumbered.deferred || 0) + ' unnumbered'} onClick={managed('Deferred Work Orders')} />}
        {enabled('Follow-Ups') && <Stat label="Open follow-ups" icon={ClipboardList} tone="violet" value={t['Open Follow-Ups']}
          detail={t['Overdue Follow-Ups'] + ' overdue'} onClick={managed('Follow-Ups')} />}
      </div>
      <Panel action={<ToolAction name="operations"/>} title="Field operations" subtitle={data.rows.length + ' available workspaces · Each area counts its own records. The cards above count shared store, employee and work order numbers once. Draft and archived schedules are excluded.'}>
        <div className="filterbar">
          {manager && ['Manager roll-up report','Managed weather'].filter(name => enabled(name==='Managed weather'?'Weather':'Report generation')).map(name =>
            <Button key={name} onClick={managed(name)}>{name}</Button>)}
          {enabled('Call-Off & PTO') && <Button onClick={managed('Call-Off & PTO')}>Off today · {total('off')} active · {t['Employees Off Today']} attendance events</Button>}
          {enabled('View Schedule') && <Button icon={CalendarDays} onClick={managed('View Schedule')}>Schedule problems · {t['Schedule Problems']}</Button>}
        </div>
        <div className="weekly-services">
          {['Brand', 'Calibration'].filter(service => enabled(service === 'Brand' ? 'BET Scheduler' : service)).map(service =>
            <section className={service === 'Brand' ? 'weekly-service' : 'weekly-service calibration'} key={service}>
              <h3>{service === 'Brand' ? 'Brand Enhancement' : service}</h3>
              <div><strong>{t[service + ' Scheduled Today']}</strong> scheduled today</div>
              <p>{t[service + ' Completed This Week']} completed this week · {t[service + ' Remaining This Week']} remaining this week</p>
              <p>{t[service + ' Delayed']} delayed or rescheduled across all dates</p>
              <p>{t[service + ' Scheduled']} open scheduled stops</p>
              <div className="filterbar">
                {enabled('View Schedule') && <Button onClick={routes(service, 'today', 'Scheduled or in progress')}>View {service} today</Button>}
                {enabled('View Schedule') && <Button onClick={routes(service, 'week', 'Completed')}>View {service} completed</Button>}
              </div>
            </section>)}
          {enabled('PMT Monthly Scheduler') && <section className="weekly-service deferred"><h3>PMT this month</h3>
            <div><strong>{scheduled(t) ? t['PMT Month Progress'] + '%' : '—'}</strong> of scheduled stops completed</div>
            <p>{done(t)} completed of {scheduled(t)} scheduled · {t['PMT Scheduled']} open across all dates</p>
            <p>{t['PMT Remaining This Month']} remaining this month · {t['PMT Not Completed This Month']} missed or delayed</p>
            {enabled('Carryover & Backlog') && <p>Carryover in schedule backlog · {t['PMT Carryover Stores']}<br />
              {t['PMT Stores Not Scheduled']} not scheduled · {t['PMT Overdue Stores']} overdue in backlog</p>}
            {enabled('View Schedule') && <Button onClick={routes('PMT', 'month')}>View monthly PMT stops</Button>}
            <details>
              <summary>How to read PMT counts</summary>
              <p>Completion counts stops marked Completed out of all stops scheduled this month. Unscheduled releases are excluded.</p>
              {enabled('Carryover & Backlog') && <p>Carryover counts backlog entries marked Carryover, Not Completed or Skipped across all cycles.
                Review cancelled PM orders separately in the area's Carryover &amp; Backlog.</p>}
            </details>
          </section>}
        </div>
        <details><summary>Assignment and schedule readiness</summary>
          <div className="import-counts">
            {enabled('Areas & Maps') && <span><b>{total('missing')}</b>Stores missing coordinates</span>}
            {enabled('Areas & Maps') && <span><b>{total('unassigned')}</b>Unassigned stores</span>}
            {sections['Schedule health'].filter(key => key in t).map(key => <span key={key}><b>{t[key]}</b>{key}</span>)}
          </div>
          <p>Schedule problems count inactive scheduled stores, duplicate open stops and stops needing rescheduling. Unnumbered records remain separate because names alone cannot establish identity.</p>
        </details>
      </Panel>
      {enabled('PMT Monthly Scheduler') && <StoreTrend manager={manager} onExpired={onExpired} />}
      <Comparison data={data} openArea={openArea} filters={comparison} update={setComparison} />
    </>}
  </>
}

const levels = { director: 'Director', rsm: 'RSM', asm: 'ASM', technician: 'Assignee', equipment: 'Equipment category' }
const rate = value => value == null ? 'Unavailable' : Math.round(value * 1000) / 10 + '%'

function ManagedEquipment({ manager, onExpired, openEquipment }) {
  const [period, setPeriod] = useState('')
  const [filters, setFilters] = useState({})
  const [level, setLevel] = useState('director')
  const [order, setOrder] = useState('Most outstanding')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  const [loaded, setLoaded] = useState(false)
  const params = new URLSearchParams({ manager, period, ...filters })
  const { data, error } = useResource(loaded ? 'managed-dashboard/equipment?' + params : null, onExpired)
  const totals = data?.totals
  function changeLevel(value) {
    setLevel(value)
    setQuery('')
    setPage(1)
  }
  function select(values, next = level) {
    setPeriod(data?.period || '')
    setFilters(values)
    changeLevel(next)
  }
  const results = (data?.rankings?.[level] || []).filter(row => row.label.toLowerCase().includes(query.trim().toLowerCase()))
    .sort((a, b) => {
      if (order === 'Most outstanding') return b.outstanding - a.outstanding || a.label.localeCompare(b.label)
      if (order === 'Most work orders') return b.total - a.total
      if (a.completion == null || b.completion == null) return Number(a.completion == null) - Number(b.completion == null)
      return (order === 'Highest completion' ? -1 : 1) * (a.completion - b.completion)
    })
  return <Panel action={totals && <ToolAction name="equipment" params={{...filters,period:data.period,level,order,q:query}}/>} className="managed-equipment" title="Managed equipment performance" subtitle="Compare the latest upload per reporting scope for one date and cycle. Work orders count once across workspaces.">
    {!loaded ? <Button onClick={() => setLoaded(true)}>Compare equipment snapshots</Button> : error ?
      <p role="alert">{error} <Button onClick={() => { setFilters({}); setPeriod(''); setLoaded(false) }}>Reset comparison</Button></p> :
      !data ? <Pending /> : !totals ? <p>No equipment snapshots are available in these areas.</p> : <>
        <div className="filterbar">
          <Select label="Snapshot date and cycle" value={data.period} options={data.periods}
            onChange={value => { setPeriod(value); setFilters({}); changeLevel('director') }} />
          <Button onClick={() => select({}, 'director')}>Clear equipment scope</Button>
          {Object.entries(filters).map(([key, value]) => <Button key={key} onClick={() =>
            select(Object.fromEntries(Object.entries(filters).filter(([name]) => name !== key)), key)}>
            {levels[key]} · {value || 'Unspecified'} ×</Button>)}
        </div>
        {data.missing.length > 0 && <p role="status">No snapshot for this period · {data.missing.join(', ')}</p>}
        <p className="thresholds">Across this period, {data.duplicates} matching copies were removed from the comparison. Completion counts closed complete orders over all eligible orders.</p>
        {data.conflicts > 0 && <p role="alert">Conflicting work order numbers excluded from totals · {data.conflicts}. Check the original snapshots below for differences in stores, status, assignments or categories.</p>}
        <div className="import-counts equipment-counts">
          <span><b>{totals.total}</b>Work orders</span><span><b>{totals.closed}</b>Closed complete</span>
          <span><b>{totals.outstanding}</b>Outstanding</span><span><b>{rate(totals.completion)}</b>Eligible completion</span>
        </div>
        <div className="filterbar">
          <Select label="Compare equipment by" value={level} options={Object.entries(levels).map(([value, label]) => ({value,label}))} onChange={changeLevel} />
          <Select label="Equipment ranking" value={order} options={['Most outstanding','Most work orders','Highest completion','Lowest completion']}
            onChange={value => { setOrder(value); setPage(1) }} />
          <SearchBox value={query} onChange={value => { setQuery(value); setPage(1) }} placeholder="Search equipment groups…" />
        </div>
        <div className="rankings">{results.slice((page - 1) * 25, page * 25).map(row =>
          <button key={row.label} className="rank-row equipment-rank" onClick={() =>
            select({ ...filters, [level]: row.label }, ({ director: 'rsm', rsm: 'asm', asm: 'technician', technician: 'equipment', equipment: 'technician' })[level])}>
            <b>{row.label || 'Unspecified'}</b>
            <Progress value={row.completion == null ? null : Math.round(row.completion * 100)} tone="blue" />
            <strong>{row.outstanding} open</strong>
            <small>{row.closed} of {row.eligible} eligible closed · {rate(row.completion)}</small>
          </button>)}</div>
        <Pager page={page} setPage={setPage} total={results.length} />
        <details><summary>Source snapshots · {data.sources.length}</summary>
          <p>Open the original snapshot in its workspace. Each source includes its full reporting scope.</p>
          <div className="filterbar">{data.sources.map(row => <Button key={row.workspace + ':' + row.snapshot}
            onClick={() => openEquipment(row)}>{row.name} · {row.label} · #{row.snapshot}</Button>)}</div>
        </details>
      </>}
  </Panel>
}


export default function ManagerTools({ actor, initialClaims, onClaimsChanged, navigate, onExpired, openArea, openEquipment, workspace, manager, setManager }) {
  const enabled = useEnabled()
  const [claims, setClaims] = useState(Boolean(initialClaims))
  const [accounts, setAccounts] = useState(false)
  const [revision, setRevision] = useState(0)
  const { data, error } = useResource('managed-dashboard?' + new URLSearchParams({ manager, revision }), onExpired)
  return <>
    <div className="hero daily-overview"><div><p className="hero-label"><Building2 size={15} /> MANAGEMENT</p>
      <h1>Managed operations</h1><p>Compare the areas reporting to you. {enabled('dashboard') && 'Choose an area to work in its dashboard.'}</p>
    </div>
      <Button variant="hero-button" aria-expanded={claims} onClick={() => setClaims(!claims)}>Manage account claims</Button>
    </div>
    {claims && <EmployeeClaims actor={actor.id} admin={actor.role === 'Admin'} onExpired={onExpired}
      onChanged={async () => { await onClaimsChanged(); setRevision(value => value + 1) }} />}
    <Panel className="manager-scope" title="Management scope" subtitle={manager ? 'The comparison excludes the selected manager’s own workspace.' : 'The comparison excludes your own workspace. Map all stores includes it.'}>
      <div className="filterbar">
        {data && <Select label="Reporting manager" value={manager} onChange={value => { setManager(value); setAccounts(false) }}
          options={[{ value: '', label: 'All managed areas' }, ...Object.entries(data.managers).map(([value,label]) => ({value,label}))]} />}
        <Button onClick={() => setRevision(revision + 1)}>Refresh totals</Button>
        {enabled('Forms & Assessments') && <Button icon={ClipboardList} onClick={()=>navigate('Forms & Assessments','',{forms:'Results'})}>Forms &amp; Assessments</Button>}
        {enabled('New Site Turnover Survey') && <Button icon={ClipboardList}
          onClick={() => navigate('New Site Turnover Survey','',{managed:true,manager})}>New Site Turnover Surveys</Button>}
        {manager ? <Button onClick={() => setManager('')}>All managed areas</Button> : <>
          {enabled('Report generation') && <Button onClick={() => navigate('Report generation', '', { filters: { scope: 'managed', type: 'Manager Roll-Up' } })}>Manager roll-up report</Button>}
          {enabled('Weather') && <Button onClick={() => navigate('Weather', '', { filters: { scope: 'managed' } })}>Managed weather</Button>}
          <Button aria-expanded={accounts} onClick={() => setAccounts(!accounts)}>Managed accounts</Button>
        </>}
      </div>
      {manager && <p>Records, forecasts and reports cover only the areas under this manager.</p>}
    </Panel>
    {accounts && !manager && <ManagedAccountSummary key={revision} onExpired={onExpired} openWorkspace={openArea} />}
    <ToolPage group="manager" workspace={workspace} filters={{manager}}>
    {data ? <Overview key={manager + ':' + workspace} data={data} navigate={navigate} openArea={openArea} manager={manager} workspace={workspace} onExpired={onExpired} /> : <Pending error={error} />}
    {enabled('equipment') && data && <ManagedEquipment key={manager + ':' + revision} manager={manager} onExpired={onExpired} openEquipment={openEquipment} />}
    </ToolPage>
  </>
}
