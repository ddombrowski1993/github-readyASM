import { visitDate } from './pmtVisitDate'
import React, { useState } from 'react'
import { ArrowDown, ArrowUp, MapPin, Route, Store, Trash2 } from 'lucide-react'
import { Button, Panel, Select, Stat } from './ui'
import { Pending, post, useResource } from './live'
import { Grid } from './workflows'
import GeographicMap, { located } from './GeographicMap'

const month = value => value.slice(0, 7)
const monthIndex = value => Number(value.slice(0, 4)) * 12 + Number(value.slice(5, 7))
const pathOf = rows => rows.filter(located).map(row => [row.longitude, row.latitude])
const describe = row => [row.technician, row.address, row.city, row.reason]
const numberFor = row => row.position
const marker = row => row.color
const palette = ['#9333ea', '#db2777', '#0891b2', '#b45309']

export default function PmtMapRoute({ plan, layers, initial, initialMonth, routeGuard, path, onExpired, onSaved }) {
  const [employee, setEmployee] = useState(plan.people.some(row => String(row.employee_id) === initial)
    ? initial : String(plan.people[0].employee_id))
  const [busy, setBusy] = useState(false)
  return <Panel title="Map Route Builder" help="Select stops in visit order, then choose Review route replacement. Apply map route revises the published schedule and saves a snapshot." subtitle="Replace unfinished visits from the chosen month through June or December. Later cycles keep their visits unless a proposed stop explicitly replaces one."
    action={<Select label="Route technician" value={employee} disabled={busy}
      onChange={value => { if (!routeGuard.current || routeGuard.current()) setEmployee(value) }}
      options={plan.people.map(row => ({ value: String(row.employee_id), label: row.technician_name }))} />}>
    <RouteEditor key={employee} employee={Number(employee)} plan={plan} layers={layers} initialMonth={initialMonth}
      routeGuard={routeGuard} path={path} onExpired={onExpired} onSaved={onSaved} busy={busy} setBusy={setBusy} />
  </Panel>
}

function RouteEditor({ employee, plan, layers, initialMonth, routeGuard, path, onExpired, onSaved, busy, setBusy }) {
  const first = month(plan.start), last = month(plan.end)
  const today = month(new Date().toISOString())
  const selected = initialMonth >= first && initialMonth <= last ? initialMonth : ''
  const [from, setFrom] = useState(selected || first)
  const [to, setTo] = useState(selected || last)
  const floor = from > today ? from : today
  const [start, setStart] = useState(floor)
  const [capacity, setCapacity] = useState(Math.min(plan.published_targets?.[employee] || plan.target || 10, 60))
  const [extra, setExtra] = useState([])
  const [assigned, setAssigned] = useState(true)
  const [existing, setExisting] = useState(true)
  const [vertices, setVertices] = useState(true)
  const [tolerance, setTolerance] = useState(2)
  const [transfer, setTransfer] = useState(false)
  const [order, setOrder] = useState([])
  const [notes, setNotes] = useState('')
  const [review, setReview] = useState(null)
  const [confirmed, setConfirmed] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [drag, setDrag] = useState(null)
  const dirty = Boolean(order.length || notes.trim())
  React.useEffect(() => {
    if (!dirty && !busy) return
    routeGuard.current = () => !busy && window.confirm('Discard the unsaved map route and notes?')
    function warn(event) { event.preventDefault(); event.returnValue = true }
    window.addEventListener('beforeunload', warn)
    return () => {
      routeGuard.current = null
      window.removeEventListener('beforeunload', warn)
    }
  }, [busy, dirty, routeGuard])
  const releaseEnd = start.slice(0, 4) + (start.slice(5) <= '06' ? '-06' : '-12')
  const months = Math.max(0, Math.min(monthIndex(last), monthIndex(releaseEnd)) - monthIndex(start) + 1)
  const { data: stores, error: loadError } = useResource(path + '?' + new URLSearchParams({
    employee, direction: 'Store number', start: releaseEnd,
  }), onExpired)
  if (!stores) return <Pending error={loadError} />
  const eligible = new Map()
  const storeRows = stores.map(row => {
    const reason = row.completed ? 'Completed this cycle' :
      row.scheduled_date && month(row.scheduled_date) < start ? 'Earlier stop preserved' :
      row.conflict && !transfer ? 'Transfer approval needed' : ''
    if (!reason) eligible.set(row.store_id, row)
    return { ...row, id: row.store_id, reason, color: reason ? '#94a3b8' : '#00a669' }
  })
  const stops = order.map(id => eligible.get(id)).filter(Boolean)
  const visible = new Map()
  const positions = new Map(order.map((id, index) => [id, index + 1]))
  const active = plan.rows.filter(row => row.editable && month(row.schedule_date) >= from && month(row.schedule_date) <= to)
  const current = active.filter(row => row.employee_id === employee && month(row.schedule_date) <= releaseEnd && month(row.schedule_date) >= start)
  const previous = []
  if (assigned) {
    layers.filter(layer => extra.includes(layer.id)).forEach((layer, i) => {
      for (const store of layer.stores) visible.set(store.store_id, { ...store, technician: layer.name, id: store.store_id,
        city: store.store_city, reason: 'Reference layer', color: palette[i % palette.length] })
    })
    for (const row of storeRows) visible.set(row.id, row)
  }
  if (existing) {
    for (const id of [employee, ...extra]) {
      const rows = active.filter(row => row.employee_id === id)
      previous.push(pathOf(rows))
      for (const row of rows) visible.set(row.store_id, { ...row, id: row.store_id, color: '#2563eb', reason: visitDate(row) })
    }
  }
  for (const row of stops) visible.set(row.store_id, { ...row, id: row.store_id, position: positions.get(row.store_id) })
  const valid = start >= floor && from >= first && to <= last && from <= to && Number.isInteger(capacity) &&
    capacity >= 1 && capacity <= 60 && tolerance >= 1 && tolerance <= 30

  function change(next, notice = '') {
    setOrder(next); setReview(null); setConfirmed(false); setMessage(notice); setError('')
  }
  function toggle(id) {
    if (busy) return
    if (!eligible.has(id)) { setError('Choose an eligible assigned store for this PMT. Other layers are for reference.'); return }
    change(order.includes(id) ? order.filter(value => value !== id) : [...order, id])
  }
  function move(index, dest) {
    if (index === null || dest < 0 || dest >= order.length || busy) return
    const next = order.slice()
    next.splice(dest, 0, ...next.splice(index, 1))
    change(next)
  }
  function load() {
    const ids = [...new Set(current.map(row => row.store_id).filter(id => eligible.has(id)))]
    change(ids, ids.length + ' eligible stops loaded · ' + (current.length - ids.length) + ' earlier or protected stops skipped')
  }
  async function send(action, points) {
    if (busy) return
    if (!valid) { setError('Check the map period, replacement month, monthly target and tolerance.'); return }
    setBusy(true); setError(''); setMessage('')
    try {
      const result = await post(path + '/' + action, {
        employee, start, capacity, transfer, manual: order, direction: 'Store number', notes, version: plan.version,
        ...(points ? { points, tolerance, vertices } : {}),
        ...(action === 'apply-route' ? { confirm: confirmed, signature: review.signature } : {}),
      })
      if (points) {
        if (!result.rows.length) { setError('No eligible stores matched. Adjust the tolerance or draw closer to the stores.'); return }
        if (result.rows.some(row => !eligible.has(row.store_id))) { setError('The assignments changed. Reload the plan.'); return }
        change(result.rows.map(row => row.store_id), result.rows.length + ' stops matched · ' + result.skipped +
          (vertices ? ' points skipped' : ' stores outside corridor'))
      } else if (action === 'preview-route') {
        setReview(result); setConfirmed(false)
      } else onSaved({ ...result, action: 'map', technician: plan.people.find(row => row.employee_id === employee)?.technician_name })
    } catch (failure) {
      setReview(null); setConfirmed(false)
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally { setBusy(false) }
  }
  return <>
    <div className="filterbar">
      <label className="select-control">Map start<input type="month" value={from} min={first} max={to} disabled={busy}
        onChange={e => { setFrom(e.target.value); if (e.target.value > start) { setStart(e.target.value); change([]) } }} /></label>
      <label className="select-control">Map end<input type="month" value={to} min={from} max={last} disabled={busy}
        onChange={e => setTo(e.target.value)} /></label>
      <label className="select-control">New schedule starts<input type="month" min={floor} value={start} disabled={busy}
        onChange={e => { setStart(e.target.value); change([], 'Start changed. Load or select the stops for this period.') }} /></label>
      <label className="select-control">Route stores per month<input type="number" min={1} max={60} disabled={busy} value={capacity}
        onChange={e => { setCapacity(Number(e.target.value)); change(order) }} /></label>
    </div>
    <div className="stats-grid">
      <Stat label="Mapped stores" value={[...visible.values()].filter(located).length} icon={MapPin} tone="blue" />
      <Stat label="Proposed stops" value={stops.length} icon={Route} tone="green" />
      <Stat label="Cycle capacity" value={valid ? months * capacity : '—'} detail="From replacement month" icon={Store} tone="orange" />
    </div>
    <details><summary>Reference technicians · {extra.length}</summary>
      {layers.filter(row => row.id !== employee).map(row => <label key={row.id} className="checkbox-row"><input type="checkbox"
        checked={extra.includes(row.id)} onChange={e => setExtra(e.target.checked ? [...extra, row.id] : extra.filter(id => id !== row.id))} />{row.name}</label>)}
    </details>
    <div className="filterbar">
      <label className="checkbox-row"><input type="checkbox" checked={assigned} onChange={e => setAssigned(e.target.checked)} />Assigned layer</label>
      <label className="checkbox-row"><input type="checkbox" checked={existing} onChange={e => setExisting(e.target.checked)} />Existing route layer</label>
      <label className="checkbox-row"><input type="checkbox" checked={transfer} disabled={busy}
        onChange={e => { setTransfer(e.target.checked); change([]) }} />Include assigned stores scheduled under another PMT</label>
    </div>
    <div className="filterbar">
      <Button disabled={busy} onClick={load}>Load existing route</Button>
      <Button disabled={busy || !order.length} onClick={() => change([])}>Clear proposed route</Button>
      <Select label="Line matching" disabled={busy} value={vertices ? 'Clicked stores only' : 'Entire line corridor'}
        options={['Clicked stores only', 'Entire line corridor']} onChange={mode => setVertices(mode === 'Clicked stores only')} />
      <label className="select-control">Tolerance in miles<input type="number" min={1} max={30} value={tolerance} disabled={busy}
        onChange={e => setTolerance(Number(e.target.value))} /></label>
    </div>
    <p>Tap stores in order or draw a line to replace the proposed list. Green marks assigned stores, blue marks saved stops and gray marks protected stores. Lines show stop order only.</p>
    <GeographicMap title="Manual PMT route map" stores={[...visible.values()]} colorFor={marker} numberFor={numberFor}
      describe={describe} fitKey={[from, to, ...extra].join(':')} selectOnMarker onStore={toggle}
      routes={[...previous, pathOf(stops)]} onLine={points => send('match-line', points)} />
    {message && <p role="status">{message}</p>}
    {busy && <p role="status">Checking route…</p>}
    {error && <p role="alert">{error}</p>}
    {!!stops.length && <>
      <h3>Proposed route · drag to reorder or enter a position</h3>
      {stops.map((row, index) => <div key={row.store_id} className="filterbar" draggable={!busy}
        onDragStart={() => setDrag(index)} onDragEnd={() => setDrag(null)} onDragOver={e => e.preventDefault()}
        onDrop={e => { e.preventDefault(); move(drag, index); setDrag(null) }}>
        <input key={index} type="number" aria-label={'Route order for ' + row.store_number} min={1} max={order.length}
          defaultValue={index + 1} disabled={busy} onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur() }}
          onBlur={e => { const place = Number(e.target.value); e.target.value = index + 1; if (Number.isInteger(place) && place !== index + 1) move(index, place - 1) }} />
        <strong>Store {row.store_number}</strong> {row.city}
        <Button icon={ArrowUp} aria-label={'Move earlier ' + row.store_number} disabled={busy || index === 0} onClick={() => move(index, index - 1)} />
        <Button icon={ArrowDown} aria-label={'Move later ' + row.store_number} disabled={busy || index === stops.length - 1} onClick={() => move(index, index + 1)} />
        <Button icon={Trash2} aria-label={'Remove stop ' + row.store_number} disabled={busy} onClick={() => toggle(row.store_id)} />
      </div>)}
      <label className="select-control">Route note<textarea aria-label="Route note" maxLength={8000} value={notes} disabled={busy}
        onChange={e => { setNotes(e.target.value); change(order) }} /></label>
      <Button variant="primary" disabled={busy || !valid} onClick={() => send('preview-route')}>Review route replacement</Button>
    </>}
    {review && <>
      <h3>Proposed dates · {review.rows.length} stops</h3>
      <RouteComparison comparison={review.comparison} />
      {review.end > plan.end && <p role="alert">Saving extends the plan through {review.end}.</p>}
      <Grid id="store_id" rows={review.rows.map(row => ({ ...row, date: visitDate(row, 'Proposed Date') }))}
        columns={{ 'Route Order': 'Route order', store_number: 'Store', date: 'Date', 'Proposed Stop': 'Monthly stop',
          'Distance From Previous Stop': 'Straight-line miles' }} />
      <h3>Existing stops to supersede · {review.current.length}</h3>
      <p>Check every listed stop, including those outside the visible map period. Unlisted visits and store assignments stay unchanged.</p>
      {!!review.current.length && <Grid id="id" rows={review.current.map(row => ({ ...row, schedule_date: visitDate(row) }))}
        columns={{ technician: 'PMT', store_number: 'Store', schedule_date: 'Current date', status: 'Status', action: 'Change' }} />}
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} disabled={busy}
        onChange={e => setConfirmed(e.target.checked)} />Replace the listed unfinished stops with this route</label>
      <Button variant="primary" disabled={busy || !confirmed} onClick={() => send('apply-route')}>Apply map route</Button>
    </>}
  </>
}

function RouteComparison({ comparison }) {
  const { proposed, saved, exported, missing } = comparison
  const months = [...new Set([...Object.keys(proposed), ...Object.keys(saved), ...Object.keys(exported)])]
    .sort((a, b) => Date.parse(a) - Date.parse(b))
  return <details>
    <summary>Preview vs saved route and export · {missing.length} stores to check</summary>
    <p>Saved stops include active records outside this cycle. The current export uses the selected cycle only. New stops will be missing until you apply the route.</p>
    <Grid id="month" columns={{ month: 'Month', preview: 'Proposed', saved: 'Saved', exported: 'Current export' }}
      rows={months.map(month => ({ month, preview: proposed[month] || 0, saved: saved[month] || 0, exported: exported[month] || 0 }))} />
    {!!missing.length && <Grid id="store_id" rows={missing.map(row => ({ ...row,
      saved: row.saved ? 'Yes' : 'No', exported: row.exported ? 'Yes' : 'No',
      reason: row.saved ? 'Saved but missing from export' : 'Missing from saved route',
    }))} columns={{ store_number: 'Store', 'Proposed Month': 'Proposed month', 'Route Order': 'Order',
      'Proposed Stop': 'Monthly stop', saved: 'Saved', exported: 'In export', reason: 'Difference' }} />}
  </details>
}
