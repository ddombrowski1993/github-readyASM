import {ToolAction} from './ToolExports'
import React, { useState } from 'react'
import { Button, Panel, Select } from './ui'
import { Pending, useResource } from './live'

const fields = { director: 'Director', rsm: 'RSM', asm: 'ASM', equipment: 'Equipment' }
const percent = value => value == null ? 'Unavailable' : Math.round(value * 1000) / 10 + '%'

function Ranking({ rows, field, choose, title, settings }) {
  const [expanded, setExpanded] = useState(false)
  const peak = Math.max(rows[0]?.open || 0, 1)
  return <section>
    <h3>{title}</h3><ToolAction name={field==='equipment'?'categories':'workload'} params={settings}/>
    <div className="rankings">
      {rows.slice(0, expanded ? rows.length : 6).map(row =>
        <button key={row[field]} className="rank-row equipment-rank" disabled={!row[field]}
          onClick={() => choose(row)} title={row.closed + ' closed of ' + row.eligible + ' eligible'}>
          <b>{row[field] || 'Unspecified'}</b>
          <span className="progress" aria-hidden="true"><span className="orange" style={{ width: row.open * 100 / peak + '%' }} /></span>
          <strong>{row.open} open</strong><small>{row.completion == null ? 'Completion unavailable' : percent(row.completion) + ' complete'}</small>
        </button>)}
    </div>
    {rows.length > 6 && <Button onClick={() => setExpanded(!expanded)}>{expanded ? 'Show top six' : 'Show all ' + rows.length}</Button>}
  </section>
}

export default function DashboardEquipment({ workspace, navigate, onExpired }) {
  const [snapshot, setSnapshot] = useState('')
  const [detail, setDetail] = useState(false)
  const [filters, setFilters] = useState({})
  const [level, setLevel] = useState('technician')
  const params = new URLSearchParams({ snapshot, detail: detail ? '1' : '0', ...filters })
  const { data, error } = useResource('workspaces/' + workspace + '/dashboard/equipment?' + params, onExpired, true)
  const active = data?.snapshot
  const totals = data?.totals
  const pending = data && (String(active?.id) !== snapshot && snapshot !== '' ||
    Boolean(data.rankings) !== detail || Object.keys(fields).some(key => data.scope?.[key] !== filters[key]))
  function select(field, value) {
    const names = Object.keys(fields)
    const next = Object.fromEntries(Object.entries(filters).filter(([key]) => names.indexOf(key) < names.indexOf(field)))
    if (value) next[field] = value
    setFilters(next)
  }
  function report(technician = '', openOnly = false, dispatchMonth = '') {
    navigate('equipment', '', { snapshot: String(active.id), filters, technician, openOnly, dispatchMonth })
  }
  const settings = {...filters, snapshot:active?.id, level}
  return <Panel title="Equipment work orders"
    subtitle={active ? active.scope + ' · ' + active.label + ' · ' + active.date : 'Uploaded reporting snapshots'}
    action={<><ToolAction name="equipment" params={settings} disabled={!active||pending}/><Button onClick={() => active ? report() : navigate('equipment')} disabled={!!pending}>Equipment Reporting</Button></>}>
    {error && <div role="alert">{error} <Button onClick={() => { setSnapshot(''); setFilters({}); setDetail(false) }}>Reset summary</Button></div>}
    {!data && !error && <Pending />}
    {data && !active && <p>No reporting snapshot is available in this workspace.</p>}
    {active && <>
      <div className="filterbar">
        <Select label="Equipment snapshot" value={String(active.id)} onChange={id => { setSnapshot(id); setFilters({}) }}
          options={data.snapshots.map(row => ({value: String(row.id), label: row.cycle + ' · ' + row.date + ' · ' + row.label}))} />
        <Button aria-expanded={detail} onClick={() => { setSnapshot(String(active.id)); setDetail(!detail); setFilters({}) }}>
          {detail ? 'Close breakdown' : 'Explore equipment workload'}
        </Button>
      </div>
      {pending && !error && <Pending />}
      {!pending && !error && <>
        {detail && <div className="filterbar">
          {Object.entries(fields).map(([key, name]) => <Select key={key} label={'Equipment scope · ' + name}
            value={filters[key] || ''} onChange={value => select(key, value)}
            options={[{value: '', label: 'All'}, ...data.filters[key].filter(Boolean)]} />)}
          <Button onClick={() => setFilters({})}>Reset reporting filters</Button>
        </div>}
        <div className="import-counts equipment-counts">
          <span><b>{totals.total}</b>Total work orders</span><span><b>{totals.closed}</b>Closed complete</span>
          <span><b>{totals.open}</b>Outstanding</span><span><b>{percent(totals.completion)}</b>Eligible completion</span>
        </div>
        <p className="thresholds">Completion uses closed complete, accepted and in-progress work orders. Open counts show workload. They don’t measure labor time.</p>
        {detail && <>
          <div className="filterbar">
            <Select label="Compare workload by" value={level} onChange={setLevel} options={[
              { value: 'technician', label: 'Technician or assignee' }, ...['asm','rsm','director'].map(value => ({ value, label: fields[value] })),
            ]} />
            <Button onClick={() => report()}>Open filtered report</Button>
          </div>
          <div className="dashboard-grid">
            <Ranking settings={settings} field="equipment" title="Outstanding by category" rows={data.rankings.equipment}
              choose={row => select('equipment', filters.equipment === row.equipment ? '' : row.equipment)} />
            <Ranking settings={settings} key={level} field={level} title={filters.equipment || 'All equipment'} rows={data.rankings[level]}
              choose={row => level === 'technician' ? report(row.technician, row.open > 0) : select(level, row[level])} />
          </div>
          <p className="thresholds">Choose a category to see its contributors. Choose an assignee to open their work orders.</p>
          {data.released.length > 0 && <>
            <h3>Completion by dispatch month</h3><ToolAction name="dispatch" params={settings}/>
            <p className="thresholds">Select a dispatch month to review its outstanding orders, or all orders if none remain open. Dispatch dates can differ from scheduled visits.</p>
            <div className="import-counts pmt-stop-counts">{data.released.map(row => <button key={row.month}
              aria-label={`Review ${row.open ? row.open + ' open' : 'all'} ${row.open === 1 ? 'order' : 'orders'} dispatched ${row.month}`}
              onClick={() => report('', row.open > 0, row.month + '-01')}>
              {row.month}<b>{percent(row.eligible ? row.closed / row.eligible : null)}</b>
              {row.open} open {row.month < active.date.slice(0, 7) && row.open > 0 && <em>Earlier month</em>}
            </button>)}</div>
          </>}
          {totals.total > data.released.reduce((n, row) => n + row.total, 0) &&
            <p className="thresholds">Some orders have no dispatch month in this cycle. They remain in the totals.</p>}
        </>}
      </>}
    </>}
  </Panel>
}
