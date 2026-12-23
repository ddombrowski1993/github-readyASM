import {ToolAction} from './ToolExports'
import { useEnabled } from './availability'
import React, { useState } from 'react'
import { Button, Panel, SearchBox, Select } from './ui'
import { Pending, post, useResource } from './live'
import { Grid, Pager } from './RecordTable'

const sections = {
  health: ['Schedule health', {
    weekend: ['Holiday or weekend work', 'BET Scheduler', 'Review upcoming open stops on weekends or company holidays.'],
    duplicates: ['Duplicate open stops', 'View Schedule', 'Same owner, service, store and date. Deferred work orders are excluded.'],
    inactive: ['Inactive stores scheduled', 'View Schedule', 'Inactive stores still have open stops.'],
    coordinates: ['Missing coordinates', 'Stores', 'Review active stores missing latitude or longitude.'],
    unassigned: ['No assignment', 'Areas & Maps', 'Active stores without a team or technician assignment.'],
    balance: ['Brand team balance', 'Areas & Maps', 'Compare active stores by assigned Brand team.'],
  }],
  today: ['Today', {
    stops: ['Today’s schedule', 'View Schedule'], week: ['This week', 'View Schedule', 'Includes dates matching each schedule’s saved workdays.'],
    deferred_week: ['Deferred this week', 'Deferred Work Orders'], off: ['Employees off', 'Call-Off & PTO'],
  }],
  followups: ['Follow-Ups', {
    open: ['Next 25 open items', 'Follow-Ups'], overdue: ['Overdue items', 'Follow-Ups'],
    reschedule: ['Needs rescheduling', 'View Schedule'],
  }],
  progress: ['Progress', { deferred: ['Available deferred orders', 'Deferred Work Orders', 'First 25 available, assigned and in-progress orders by priority and due date. Section exports include all matching orders.'] }],
  bet: ['BET service progress', {}],
}
const labels = { store_number: 'Store', full_name: 'Technician', day_of_week: 'Day', work_order_number: 'Work order', open_schedule_count: 'Open stops' }
const title = key => labels[key] || key.replaceAll('_', ' ').replace(/^./, first => first.toUpperCase())
const colors = ['#00b86b', '#2563eb', '#ff7a00', '#06b6d4', '#8255eb', '#ef4444', '#64748b']

function TeamProgress({ rows }) {
  const [selected, setSelected] = useState('')
  const teams = new Map()
  const statuses = new Set()
  for (const row of rows) {
    const status = row.status || 'Unspecified'
    statuses.add(status)
    if (!teams.has(row.team)) teams.set(row.team, new Map())
    teams.get(row.team).set(status, row.count)
  }
  const names = [...statuses].sort()
  const bars = [...teams].map(([team, counts]) => ({ team, counts, total: selected ? counts.get(selected) || 0 :
    [...counts.values()].reduce((sum, n) => sum + n, 0) })).sort((a,b) => b.total - a.total)
  const max = bars[0]?.total || 1
  return <section className="dashboard-bars">
    <h3>Schedule items across all dates and statuses</h3><ToolAction name="progress" params={{status:selected}}/>
    <div className="filterbar">{names.map((name, i) =>
      <Button key={name} aria-pressed={name === selected} onClick={() => setSelected(selected === name ? '' : name)}>
        <i style={{background: colors[i % colors.length]}} />{name}</Button>)}</div>
    {bars.map(({team, counts, total}) => <div key={team}>
      <b>{team}</b> · {total}
      <div className="status-stack">{names.map((name,i) => (!selected || selected === name) && !!counts.get(name) &&
        <button key={name} title={name + ' · ' + counts.get(name)} aria-label={team + ' · ' + name + ' · ' + counts.get(name)}
          style={{width: (counts.get(name) * 100 / max) + '%', background: colors[i % colors.length]}}
          onClick={() => setSelected(selected ? '' : name)} />)}</div>
    </div>)}
  </section>
}

function BetSummary({ workspace, navigate, onExpired }) {
  const [period, setPeriod] = useState('Today')
  const [dates, setDates] = useState({})
  const params = new URLSearchParams({ view: 'dashboard', period, ...dates })
  const { data, error } = useResource('workspaces/' + workspace + '/bet-services?' + params, onExpired)
  return <>
    <div className="filterbar">
      <Select label="BET completion report" value={period} disabled={!data && !error}
        options={data?.periods || ['Today', 'This Week', 'This Month', 'Current BET Cycle', 'Custom Date Range']}
        onChange={value => {
          if (value === 'Custom Date Range' && data) setDates({ start: data.year + '-01-01', end: data.today })
          setPeriod(value)
        }} />
      {period === 'Custom Date Range' && ['start','end'].map(key => <label className="select-control" key={key}>
        {key === 'start' ? 'BET from' : 'BET through'}
        <input type="date" value={dates[key] || ''} onChange={e => setDates({ ...dates, [key]: e.target.value })} />
      </label>)}
      <ToolAction name="bet" params={{period,...dates}}/><Button onClick={() => navigate('Brand Enhancement')}>Open BET Service Tracker</Button>
    </div>
    {!data ? <Pending error={error} /> : <>
      <h3>{data.year} service cycle · Recorded completions only</h3>
      <div className="import-counts">
        <span><b>{data.totals.power_washing_applicable_completed} / {data.totals.power_washing_expected}</b>Power washing</span>
        <span><b>{data.totals.lot_striping_applicable_completed} / {data.totals.lot_striping_expected}</b>Lot striping</span>
        <span><b>{data.totals.both_complete}</b>Both complete</span>
        <span><b>{data.totals.total_services_completed}</b>Completed services</span>
        <span><b>{data.totals.remaining_services}</b>Remaining services</span>
      </div>
      <Grid rows={data.teams} columns={{owner_label: 'Team', assigned_stores: 'Assigned stores', power_washing: 'Power washed',
        lot_striping: 'Striped', both_complete: 'Both complete', total_services_completed: 'Total services', remaining_services: 'Remaining'}} />
      <h3>{data.start} through {data.end} · {data.services} services across {data.stores} stores</h3>
      <p>Credit stays with the technician or team recorded at completion.</p>
      <Grid rows={data.credit} columns={Object.fromEntries(Object.keys(data.credit[0] || {}).map(key => [key,key]))} />
    </>}
  </>
}

function DashboardTable({ section, workspace, navigate, onExpired, onSaved }) {
  const enabled = useEnabled()
  const tables = Object.fromEntries(Object.entries(sections[section][1]).filter(([, [,target]]) => enabled(target)))
  const [table, setTable] = useState(Object.keys(tables)[0])
  const [input, setInput] = useState('')
  const [params, setParams] = useState({ page: 1 })
  const path = 'workspaces/' + workspace + '/dashboard/details/' + section
  const [revision, setRevision] = useState(0)
  const [review, setReview] = useState(null)
  const [notice, setNotice] = useState(null)
  const [busy, setBusy] = useState(false)
  const [confirmation, setConfirmation] = useState('')
  const { data, error, pending } = useResource(path + '?' + new URLSearchParams({ table, revision, ...params }), onExpired, true)
  async function removal(id, save) {
    setBusy(true)
    setNotice(null)
    try {
      const result = await post('workspaces/' + workspace + '/dashboard/stop-removal', save
        ? { action: 'remove', id, confirmation, signature: review.signature } : { action: 'review', id })
      setConfirmation('')
      setReview(save ? null : { ...result, id })
      if (save) {
        setNotice({ message: result.message })
        change({ page: 1 })
        setRevision(value => value + 1)
        onSaved()
      }
    } catch (failure) {
      if (failure.status === 401) onExpired()
      setReview(null)
      setNotice({ message: failure.message, error: true })
      setRevision(value => value + 1)
    } finally { setBusy(false) }
  }
  const [, target, subtitle] = tables[table]
  const change = updates => {
    setReview(null)
    setConfirmation('')
    setParams({ ...params, page: 1, ...updates })
  }
  return <>
    {data && section === 'health' && <p role="status"><b>{data.issues} items to review</b> {data.gap != null && <>· Brand team gap of {data.gap} stores.</>}
      {data.gap > 40 && <span className="badge orange">Review the gap above 40 stores</span>}</p>}
    {data && section === 'progress' && <TeamProgress rows={data.progress} />}
    <div className="filterbar">
      <Select label="Dashboard list" disabled={busy} value={table} options={Object.entries(tables).map(([key,[label]]) =>
        ({ value: key, label: label + (data ? ' · ' + data.counts[key] : '') }))} onChange={key => {
          setTable(key); setInput(''); setParams({page: 1}); setReview(null); setNotice(null)
        }} />
      <ToolAction name={table} params={{q:params.q,sort:params.sort,direction:params.direction}} disabled={!data||pending}/>
      <Button onClick={() => navigate(target)}>Open {target}</Button>
    </div>
    {subtitle && <p>{subtitle}</p>}
    <form className="filterbar" onSubmit={e => { e.preventDefault(); change({ q: input }) }}>
      <SearchBox value={input} placeholder="Search dashboard list…" onChange={value => { setInput(value); if (!value) change({ q: '' }) }} />
      <Button type="submit">Search list</Button>
      {data && <Select label="List order" disabled={busy || pending} value={params.sort || ''} onChange={sort => change({sort})}
        options={[{ value: '', label: 'Original order' }, ...data.columns.map(value => ({ value, label: title(value) }))]} />}
      {params.sort && <Button type="button" onClick={() => change({ direction: params.direction === 'desc' ? 'asc' : 'desc' })}>
        {params.direction === 'desc' ? 'Descending' : 'Ascending'}</Button>}
    </form>
    {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.message}</p>}
    {table === 'stops' && review && <section className="weekly-service" aria-label="Confirm stop removal">
      <h3>Remove stop {review.stop} from {review.schedule}?</h3>
      <p>{review.date} · {review.service} · Store {review.store_number || 'unspecified'} · {review.full_name || review.team_name || 'Unassigned'} · {review.status}</p>
      {review.release && <p>Deferred order {review.work_order} will return to Available.</p>}
      {review.service === 'PMT' && <p>The published plan will keep a historical snapshot before removal.</p>}
      <label>Type DELETE to confirm <input value={confirmation} onChange={e => setConfirmation(e.target.value)} /></label>
      <div className="filterbar"><Button disabled={busy} onClick={() => setReview(null)}>Cancel removal</Button>
        <Button disabled={busy || confirmation !== 'DELETE'} onClick={() => removal(review.id, true)}>Remove reviewed stop</Button></div>
    </section>}
    {error || pending || !data ? <Pending error={error} /> : <>
      <Grid rows={data.rows.map(row => Object.fromEntries(Object.entries(row).map(([key, value]) =>
        [key, typeof value === 'string' && /^\d{4}-\d\d-\d\dT00:00:00/.test(value) ? value.slice(0,10) : value])))}
        columns={Object.fromEntries(data.columns.map(key => [key,title(key)]))}
        action={table === 'stops' && (row => <Button disabled={busy} onClick={() => removal(row.id, false)}>Review removal</Button>)} />
      <Pager page={params.page} setPage={page => change({page})} total={data.total} />
      {section === 'progress' && <div className="download-row">{['xlsx','csv'].map(format =>
        <a key={format} className="button secondary" href={'/api/' + path + '?format=' + format}>
          Deferred list {format === 'xlsx' ? 'Excel' : 'CSV'}</a>)}</div>}
    </>}
  </>
}

export function CardRecords({ metric, workspace, navigate, onExpired, close }) {
  const [input, setInput] = useState('')
  const [params, setParams] = useState({page:1})
  const { data, error } = useResource('workspaces/' + workspace + '/dashboard/cards/' + metric + '?' + new URLSearchParams(params), onExpired)
  const [name, target] = {
    scheduled_today: ['Scheduled today','View Schedule'], completed_week: ['Completed this week','View Schedule'],
    needs_rescheduled: ['Needs rescheduling','View Schedule'], active_off_today: ['Employees off today','Call-Off & PTO'],
    deferred_available: ['Available deferred work orders','Deferred Work Orders'], open_followups: ['Open follow-ups','Follow-Ups'],
    active_runs: ['Active PMT runs','Published schedules'], pmts_missing_home: ['Missing home base','Employees'],
    pmt_stores_missing_coordinates: ['Missing coordinates','Stores'], unscheduled_pmt_stores: ['No qualifying PMT stop','Areas & Maps'],
  }[metric]
  return <section aria-label="Dashboard records" ref={React.useCallback(node => node?.scrollIntoView({block:'nearest'}),[])}>
    <Panel title={name} action={<><ToolAction name={metric} params={{q:params.q}}/><Button onClick={close}>Close records</Button></>}>
      <form className="filterbar" onSubmit={e => {e.preventDefault();setParams({q:input.trim(),page:1})}}>
        <SearchBox placeholder="Find dashboard records…" value={input} onChange={value => {
          setInput(value); if (!value) setParams({page:1})
        }} />
        <Button type="submit">Search records</Button>
        <Button type="button" onClick={() => navigate(target,'',target === 'Areas & Maps' ? {layer:'pmt'} : null)}>Open {target}</Button>
      </form>
      {!data ? <Pending error={error} /> : <>
        <p role="status">{data.total} matching {data.total === 1 ? 'record' : 'records'}</p>
        <Grid rows={data.rows} columns={Object.fromEntries(Object.keys(data.rows[0] || {}).map(key => [key,title(key)]))} />
        <Pager page={params.page} setPage={page => setParams({...params,page})} total={data.total} allowJump />
      </>}
    </Panel>
  </section>
}

export default function DashboardDetails(props) {
  const enabled = useEnabled()
  const [section, setSection] = useState('')
  return <Panel title="Operational details" subtitle="Open a list to review schedules, staffing and exceptions.">
    <div className="filterbar">{Object.entries(sections).filter(([key,[,tables]]) =>
      key === 'bet' ? enabled('Brand Enhancement') : (key !== 'followups' || enabled('Follow-Ups')) &&
      Object.values(tables).some(([,target])=>enabled(target))).map(([key,[name]]) =>
      <Button key={key} aria-pressed={key === section} variant={key === section ? 'primary' : 'secondary'}
        onClick={() => setSection(key === section ? '' : key)}>{name}</Button>)}</div>
    {section === 'bet' ? <BetSummary {...props} /> : section && <DashboardTable key={section} {...props} section={section} />}
  </Panel>
}
