import React, { useEffect, useRef, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { ArrowDownUp, ChevronLeft, ChevronRight, CircleCheck, ClipboardList, Layers3, ListFilter, SearchX, Users, X } from 'lucide-react'
import { Button, IconButton, Panel, Progress, SearchBox, Select, Stat } from './ui'
import { colors, equipment, months, pct, people, rollup, status, total, workOrders } from './data'

const sortOptions = ['Best completion', 'Lowest completion', 'Highest workload', 'Most outstanding']
const sorters = [(a,b) => b.rate - a.rate, (a,b) => a.rate - b.rate, (a,b) => b.done + b.open - a.done - a.open, (a,b) => b.open - a.open]
const tip = { background: 'var(--surface)', borderColor: 'var(--track)', borderRadius: 12 }
const PAGE_SIZE = 5
const all = 'All'
const options = (rows, key) => [all, ...new Set(rows.map(row => row[key]))]

function Detail({ row, onClose }) {
  const ref = useRef(null)
  useEffect(() => { ref.current.showModal() }, [])
  return <dialog ref={ref} className="detail" onCancel={onClose}><header><div><p className="eyebrow">TECHNICIAN DETAIL</p><h2>{row.name}</h2></div><IconButton icon={X} label="Close technician details" onClick={onClose} /></header><p>{row.territory} · {row.asm}</p><div className="detail-rate"><b>{row.rate}%</b><Progress value={row.rate} tone={status(row.rate).tone} /><span>{row.done} completed · {row.open} outstanding</span></div><h3>Equipment breakdown</h3>{equipment.map(type => <div className="detail-row" key={type}><b>{type}</b><span>{row.doneByType[type]} complete · {row.openByType[type]} open</span></div>)}</dialog>
}

export function Equipment({ workspace, tab, setTab }) {
  const [director, setDirector] = useState(all)
  const [rsm, setRsm] = useState(all)
  const [asm, setAsm] = useState(all)
  const [type, setType] = useState(all)
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState(sortOptions[0])
  const [page, setPage] = useState(0)
  const [detail, setDetail] = useState(null)
  const base = workspace === 'All workspaces' ? people : people.filter(row => row.asm === workspace)
  const directorOptions = options(base, 'director')
  const activeDirector = directorOptions.includes(director) ? director : all
  const directors = base.filter(row => activeDirector === all || row.director === activeDirector)
  const rsmOptions = options(directors, 'rsm')
  const activeRsm = rsmOptions.includes(rsm) ? rsm : all
  const regions = directors.filter(row => activeRsm === all || row.rsm === activeRsm)
  const asmOptions = options(regions, 'asm')
  const activeAsm = asmOptions.includes(asm) ? asm : all
  const selected = regions.filter(row => activeAsm === all || row.asm === activeAsm)
  const rows = selected.map(row => {
    const done = type === all ? row.done : row.doneByType[type]
    const open = type === all ? row.open : row.openByType[type]
    return { ...row, done, open, rate: pct(done, open) }
  }).sort(sorters[sortOptions.indexOf(sort)])
  const done = total(rows, 'done')
  const open = total(rows, 'open')
  const find = query.trim().toLowerCase()
  const technicians = rows.filter(row => [row.name, row.employee, row.territory, row.asm].some(value => value.toLowerCase().includes(find)))
  const orders = workOrders.filter(row => selected.some(person => person.name === row.technician) && (type === all || row.type === type) && [row.id, row.store, row.type, row.technician, row.territory].some(value => value.toLowerCase().includes(find)))
  const tableRows = tab === 'Work orders' ? orders : technicians
  const lastPage = Math.max(0, Math.ceil(tableRows.length / PAGE_SIZE) - 1)
  const activePage = Math.min(page, lastPage)
  const visible = tableRows.slice(activePage * PAGE_SIZE, (activePage + 1) * PAGE_SIZE)
  const clear = () => { setDirector(all); setRsm(all); setAsm(all); setType(all); setQuery(''); setPage(0) }
  const changeTab = value => { setQuery(''); setPage(0); setTab(value) }
  return <>
    <div className="page-title"><div><p className="eyebrow">REPORTING & ANALYTICS</p><h1>Equipment Reporting</h1><p>Track completion and outstanding work orders across your organization.</p></div><span className="badge blue">Sample reporting snapshot</span></div>
    <div className="tabs" aria-label="Equipment views">{['Overview', 'Technicians', 'Work orders'].map(value => <button key={value} aria-pressed={value === tab} className={value === tab ? 'selected' : ''} onClick={() => changeTab(value)}>{value}</button>)}</div>
    <div className="filterbar"><ListFilter size={19} /><Select label="Director" value={activeDirector} options={directorOptions} onChange={value => { setDirector(value); setRsm(all); setAsm(all); setPage(0) }} /><Select label="RSM" value={activeRsm} options={rsmOptions} onChange={value => { setRsm(value); setAsm(all); setPage(0) }} /><Select label="ASM" value={activeAsm} options={asmOptions} onChange={value => { setAsm(value); setPage(0) }} /><Select label="Equipment" value={type} options={[all, ...equipment]} onChange={value => { setType(value); setPage(0) }} /><Button onClick={clear}>Clear filters</Button></div>
    <div className="stats">
      <Stat icon={CircleCheck} tone="mint" label="Completion rate" value={(pct(done, open) ?? 0) + '%'} detail="Completed ÷ total work orders" />
      <Stat icon={Layers3} tone="blue" label="Completed work orders" value={done} detail="Within the selected filters" />
      <Stat icon={ClipboardList} tone="orange" label="Outstanding work orders" value={open} detail="Within the selected filters" onClick={() => changeTab('Work orders')} />
      <Stat icon={Users} tone="violet" label="Technicians" value={rows.length} detail="In the reporting hierarchy" onClick={() => changeTab('Technicians')} />
    </div>
    {tab === 'Overview' && <>
      <div className="dashboard-grid"><Panel title="Organization performance" subtitle="Rollups use completed and total work orders">
        {['director', 'rsm', 'asm'].map((key, i) => <div className="org-group" key={key}><h3>{['Directors', 'Regional service managers', 'Area service managers'][i]}</h3>{rollup(rows, key).map(row => <button className="org-row" key={row.name} onClick={() => {
          if (key === 'director') { setDirector(row.name); setRsm(all); setAsm(all) }
          if (key === 'rsm') { setRsm(row.name); setAsm(all) }
          if (key === 'asm') setAsm(row.name)
          setPage(0)
        }}><span>{row.name}</span><Progress value={row.rate} tone={status(row.rate).tone} /><strong>{row.rate}%</strong></button>)}</div>)}
      </Panel><Panel title="Team equipment completion" subtitle="Completion rate and remaining orders by equipment type"><div className="equipment-counts">{equipment.filter(item => type === all || item === type).map(item => {
        const completed = rows.reduce((sum, row) => sum + row.doneByType[item], 0)
        const remaining = rows.reduce((sum, row) => sum + row.openByType[item], 0)
        const rate = pct(completed, remaining)
        return <button key={item} className="equipment-count" onClick={() => { setType(item); changeTab('Work orders') }}><span><b>{item}</b><strong>{rate}%</strong></span><Progress value={rate} tone={status(rate).tone} /><small>{completed} complete · {remaining} open</small></button>
      })}</div></Panel></div>
    </>}
    {tab !== 'Work orders' && <><Panel title="Technician performance" subtitle="Ranked completion rates for the selected work" action={<Select label="Rank by" value={sort} options={sortOptions} onChange={value => { setSort(value); setPage(0) }} />}>
      <div className="chart"><ResponsiveContainer width="100%" height={Math.max(155, rows.length * 34 + 25)}><BarChart data={rows} layout="vertical" margin={{ right: 45, left: 8 }}><CartesianGrid horizontal={false} stroke="var(--track)" strokeDasharray="3 5" /><XAxis type="number" domain={[0,100]} tickFormatter={n => n + '%'} axisLine={false} tickLine={false} /><YAxis type="category" width={115} dataKey="name" axisLine={false} tickLine={false} /><Tooltip formatter={value => [value + '%', 'Completion']} contentStyle={tip} /><Bar dataKey="rate" radius={[0, 8, 8, 0]} barSize={15} label={{ position: 'right', formatter: value => value + '%', fill: 'var(--ink)' }} onClick={({ payload }) => setDetail(payload)} cursor="pointer">{rows.map(row => <Cell key={row.employee} fill={colors[status(row.rate).tone]} />)}</Bar></BarChart></ResponsiveContainer></div>
      <p className="thresholds">Demo thresholds · Strong ≥90% · Needs attention 80–89% · Behind 70–79% · Critical &lt;70% · Gray: no applicable data</p>
    </Panel><div className="dashboard-grid"><Panel title="Outstanding work by technician" subtitle="Counts by equipment type. Work order counts do not indicate labor hours.">
      <div className="chart"><ResponsiveContainer width="100%" height={245}><BarChart data={rows} margin={{ left: -15, right: 8 }}><CartesianGrid vertical={false} stroke="var(--track)" strokeDasharray="3 5" /><XAxis dataKey="initials" axisLine={false} tickLine={false} /><YAxis axisLine={false} tickLine={false} allowDecimals={false} /><Tooltip labelFormatter={(_, items) => items?.[0]?.payload?.name ?? ''} contentStyle={tip} />{equipment.map((item, i) => (type === all || type === item) && <Bar key={item} stackId="work" dataKey={row => row.openByType[item]} name={item} fill={[colors.mint, colors.blue, colors.violet][i]} />)}</BarChart></ResponsiveContainer></div>
      <div className="legend workload-legend">{equipment.filter(item => type === all || type === item).map(item => <span key={item}><i style={{ background: [colors.mint, colors.blue, colors.violet][equipment.indexOf(item)] }} />{item}</span>)}</div>
    </Panel><Panel title="Scheduled-store completion" subtitle="Earlier unfinished months are highlighted"><div className="heatmap"><span />{months.map(month => <b key={month}>{month}</b>)}{rows.map(row => <React.Fragment key={row.employee}><span title={row.name}>{row.initials}</span>{months.map((month, j) => {
      const planned = 6 + ((Number(row.employee.slice(2)) + j) % 3)
      const completed = planned - ((row.open + j * 7) % 4)
      const rate = pct(completed, planned - completed)
      return <button key={month} className={'heat ' + (completed === planned ? 'mint' : j < months.length - 1 ? 'orange' : 'blue')} title={row.name + ' · ' + month + ' · ' + completed + ' of ' + planned + ' complete'} onClick={() => setDetail(row)}>{rate}%</button>
    })}</React.Fragment>)}</div></Panel></div></>}
    <Panel title={tab === 'Work orders' ? 'Store and work order search' : 'Technician comparison'} subtitle={tab === 'Work orders' ? 'Sample work orders for the selected scope' : 'Completion, outstanding orders, and assigned stores'} action={<SearchBox value={query} onChange={value => { setQuery(value); setPage(0) }} placeholder={tab === 'Work orders' ? 'Search stores or work orders…' : 'Search technicians…'} />}>
      <div className="table-wrap"><table><thead><tr>{(tab === 'Work orders' ? ['Work order', 'Store', 'Equipment', 'Technician'] : ['Technician', 'Territory', 'Stores', 'Completion', 'Outstanding', 'Status']).map(label => <th key={label} scope="col">{['Completion','Outstanding'].includes(label) ? <button onClick={() => { setSort(label === 'Outstanding' ? sortOptions[3] : sort === sortOptions[0] ? sortOptions[1] : sortOptions[0]); setPage(0) }}>{label}<ArrowDownUp size={13} /></button> : label}</th>)}</tr></thead><tbody>
        {tab === 'Work orders' ? visible.map(row => <tr key={row.id}><td><b>{row.id}</b></td><td>{row.store}</td><td>{row.type}</td><td>{row.technician}</td></tr>) : visible.map(row => <tr key={row.employee}><td><button className="person" onClick={() => setDetail(row)}><span className={'avatar ' + row.color}>{row.initials}</span><span><b>{row.name}</b><small>{row.employee}</small></span></button></td><td>{row.territory}</td><td>{row.stores}</td><td><div className="table-progress"><Progress value={row.rate} tone={status(row.rate).tone} /><b>{row.rate}%</b></div></td><td><b>{row.open}</b></td><td><span className={'badge ' + status(row.rate).tone}>{status(row.rate).label}</span></td></tr>)}
      </tbody></table>{!visible.length && <div className="empty"><SearchX size={24} /><b>No matches</b><span>Try a different search or clear the filters.</span></div>}</div>
      <div className="pagination"><span>{visible.length ? (activePage * PAGE_SIZE + 1) + '–' + (activePage * PAGE_SIZE + visible.length) : '0'} of {tableRows.length} results</span><div><IconButton icon={ChevronLeft} label="Previous page" disabled={activePage === 0} onClick={() => setPage(activePage - 1)} /><strong>{activePage + 1} / {lastPage + 1}</strong><IconButton icon={ChevronRight} label="Next page" disabled={activePage === lastPage} onClick={() => setPage(activePage + 1)} /></div></div>
    </Panel>
    {detail && <Detail row={detail} onClose={() => setDetail(null)} />}
  </>
}
