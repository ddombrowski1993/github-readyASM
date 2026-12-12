import React, { useState } from 'react'
import { Building2, CalendarDays, ClipboardList, Store, Users } from 'lucide-react'
import { Button, Panel, Progress, SearchBox, Select, Stat } from './ui'
import { Pending, useResource } from './live'
import { Grid, Pager } from './workflows'

const sections = {
  Operations: ['Active Stores', 'Active Employees', 'Employees Off Today', 'Deferred WOs Available',
    'Open Follow-Ups', 'Overdue Follow-Ups', 'Schedule Problems', 'Needs Rescheduled'],
  'PMT progress': ['PMT Scheduled This Month', 'PMT Completed This Month', 'PMT Remaining This Month',
    'PMT Carryover Stores', 'PMT Stores Not Scheduled', 'PMT Overdue Stores', 'PMT Expected By Today', 'PMT Technicians Behind Pace'],
  'Field teams': ['Brand Scheduled Today', 'Brand Completed This Week', 'Brand Delayed',
    'Calibration Scheduled Today', 'Calibration Completed This Week', 'Calibration Delayed'],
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

function Comparison({ data, openArea }) {
  const [section, setSection] = useState('Operations')
  const [order, setOrder] = useState(sorts[0])
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  const matches = data.rows.filter(row => [row['Managed Area'], row['Roll-Up Manager']].some(
    name => name.toLowerCase().includes(query.trim().toLowerCase()))).sort((a,b) => rank(a,b,order))
  const rows = matches.slice((page - 1) * 25, page * 25)
  const columns = ['Managed Area', 'Roll-Up Manager', ...sections[section]]
  return <Panel title="Managed area comparison" subtitle="PMT completion uses recorded completed stops divided by monthly scheduled stops. Search filters the rankings and table.">
    <div className="filterbar">
      <SearchBox value={query} onChange={value => { setQuery(value); setPage(1) }} placeholder="Find area or manager…" />
      <Select label="Area ranking" value={order} options={sorts} onChange={value => { setOrder(value); setPage(1) }} />
      <Select label="Comparison columns" value={section} options={Object.keys(sections)} onChange={setSection} />
    </div>
    <div className="rankings">{rows.map(row =>
      <button className="rank-row pmt-rank" key={row.id} onClick={() => openArea(row.id)}>
        <b>{row['Managed Area']}</b><Progress value={scheduled(row) ? Math.round(completion(row) * 100) : null} />
        <span>{scheduled(row) ? row['PMT Month Progress'] + '%' : '—'}</span>
        <small>{scheduled(row) ? done(row) + ' / ' + scheduled(row) : 'No stops'}</small>
        <small>{scheduled(row) - done(row)} without completion</small><small>Open workspace</small>
      </button>)}</div>
    <Grid rows={rows} id="id" columns={Object.fromEntries(columns.map(name => [name, name]))}
      action={row => <Button onClick={() => openArea(row.id)}>Open area</Button>} />
    <Pager page={page} setPage={setPage} total={matches.length} />
  </Panel>
}

function Overview({ data, navigate, openArea, nested }) {
  const { distinct, unnumbered, totals: t } = data
  const managed = page => nested ? undefined : () => navigate(page, '', { managed: true })
  const detail = key => unnumbered[key] ? 'Plus ' + unnumbered[key] + ' unnumbered records' : 'Distinct numbers'
  return <>
    {data.unavailable.length > 0 && <p className="panel" role="alert">Excluded unavailable workspaces · {data.unavailable.join(', ')}</p>}
    {!t ? <Panel title="No managed data available"><p>Review the account assignments and workspace availability.</p></Panel> : <>
      <div className="stats">
        <Stat label="Active stores" icon={Store} tone="blue" value={distinct.stores} detail={detail('stores')} onClick={managed('Stores')} />
        <Stat label="Active employee records" icon={Users} tone="mint" value={distinct.employees + (unnumbered.employees || 0)}
          detail={distinct.employees + ' distinct numbers · ' + (unnumbered.employees || 0) + ' unnumbered'} onClick={managed('Employees')} />
        <Stat label="Deferred WOs available" icon={ClipboardList} tone="orange" value={distinct.deferred + (unnumbered.deferred || 0)}
          detail={distinct.deferred + ' distinct numbers · ' + (unnumbered.deferred || 0) + ' unnumbered'} onClick={managed('Deferred Work Orders')} />
        <Stat label="Open follow-ups" icon={ClipboardList} tone="violet" value={t['Open Follow-Ups']}
          detail={t['Overdue Follow-Ups'] + ' overdue'} onClick={managed('Follow-Ups')} />
      </div>
      <Panel title="Field operations" subtitle={data.rows.length + ' available workspaces · Counts follow the original manager report. Overlapping store, employee and available work order numbers count once in the cards above.'}>
        <div className="filterbar">
          <Button onClick={managed('Call-Off & PTO')} disabled={nested}>Off today · {t['Employees Off Today']}</Button>
          <Button icon={CalendarDays} onClick={managed('View Schedule')} disabled={nested}>Schedule problems · {t['Schedule Problems']}</Button>
        </div>
        <div className="weekly-services">
          {['Brand', 'Calibration'].map(service =>
            <section className={'weekly-service ' + service.toLowerCase()} key={service}>
              <h3>{service === 'Brand' ? 'Brand Enhancement' : service}</h3>
              <div><strong>{t[service + ' Scheduled Today']}</strong> scheduled today</div>
              <p>{t[service + ' Completed This Week']} completed this week · {t[service + ' Delayed']} delayed</p>
              <p>{t[service + ' Scheduled']} open scheduled stops</p>
            </section>)}
          <section className="weekly-service deferred"><h3>PMT this month</h3>
            <div><strong>{scheduled(t) ? t['PMT Month Progress'] + '%' : '—'}</strong> completion</div>
            <p>{done(t)} completed of {scheduled(t)} scheduled · {t['PMT Scheduled']} open across all dates</p>
            <p>{t['PMT Carryover Stores']} carryover · {t['PMT Stores Not Scheduled']} not scheduled · {t['PMT Overdue Stores']} overdue</p>
          </section>
        </div>
        <details><summary>Assignment and schedule readiness</summary>
          <div className="import-counts">
            <span><b>{distinct.missing}</b>Stores missing coordinates</span>
            <span><b>{distinct.unassigned}</b>Unassigned stores</span>
            {sections['Schedule health'].map(key => <span key={key}><b>{t[key]}</b>{key}</span>)}
          </div>
          <p>Schedule problems count inactive scheduled stores, duplicate open stops and stops needing rescheduling. Unnumbered records remain separate because names alone cannot establish identity.</p>
        </details>
      </Panel>
      <Comparison data={data} openArea={openArea} />
    </>}
  </>
}

export default function ManagerTools({ navigate, onExpired, openArea }) {
  const [manager, setManager] = useState('')
  const [revision, setRevision] = useState(0)
  const { data, error } = useResource('managed-dashboard?' + new URLSearchParams({ manager, revision }), onExpired)
  return <>
    <div className="hero"><div><p className="hero-label"><Building2 size={15} /> MANAGEMENT</p>
      <h1>Managed operations</h1><p>Compare the areas reporting to you. Choose an area to work in its dashboard.</p>
      <Button variant="hero-button" onClick={() => navigate('Employees', '', { claims: true })}>Manage account claims</Button>
    </div></div>
    <Panel title="Management scope" subtitle="Combined figures exclude the selected manager’s own workspace.">
      <div className="filterbar">
        {data && <Select label="Reporting manager" value={manager} onChange={setManager}
          options={[{ value: '', label: 'All managed areas' }, ...Object.entries(data.managers).map(([value,label]) => ({value,label}))]} />}
        <Button onClick={() => setRevision(revision + 1)}>Refresh totals</Button>
        {manager ? <Button onClick={() => setManager('')}>All managed areas</Button> : <>
          <Button onClick={() => navigate('Report generation', '', { filters: { scope: 'managed', type: 'Manager Roll-Up' } })}>Manager roll-up report</Button>
          <Button onClick={() => navigate('Weather', '', { filters: { scope: 'managed' } })}>Managed weather</Button>
        </>}
      </div>
      {manager && <p>Choose an individual area below for details. Return to all managed areas for organization-wide reports.</p>}
    </Panel>
    {data ? <Overview key={manager} data={data} navigate={navigate} openArea={openArea} nested={!!manager} /> : <Pending error={error} />}
  </>
}
