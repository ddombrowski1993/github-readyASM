import React, { lazy, Suspense, useEffect, useMemo, useState } from 'react'
import { ArrowDown, ArrowUp, CalendarDays, Download, MapPin, Store, X } from 'lucide-react'
import { Button, Panel, Stat } from './ui'
import { api, Pending, useResource } from './live'
import { Grid, Pager } from './RecordTable'

const GeographicMap = lazy(() => import('./GeographicMap'))

function usePlanningReview(path, payload, onExpired, revision = 0) {
  const [review, setReview] = useState(null)
  const body = JSON.stringify(payload)
  useEffect(() => {
    if (!body) return
    const controller = new AbortController()
    const timer = setTimeout(() => {
      api(path, { method: 'POST', body, signal: controller.signal, headers: { 'Content-Type': 'application/json' } })
        .then(data => setReview({ path, body, revision, data }))
        .catch(error => {
          if (controller.signal.aborted) return
          if (error.status === 401) onExpired()
          else setReview({ path, body, revision, error: error.message })
        })
    }, 250)
    return () => { clearTimeout(timer); controller.abort() }
  }, [path, body, revision, onExpired])
  return review?.path === path && review.body === body && review.revision === revision ? review : {}
}

export function BetCapacity({ path, settings, team, revision, onExpired }) {
  const area = useResource(team ? path + '/area/' + team : null, onExpired)
  const { data, error } = usePlanningReview(path + '/check',
    team ? { ...settings, capacity: Number(settings.capacity), team: Number(team) } : undefined, onExpired, revision)
  if (!team) return <p>No active Brand Enhancement team available.</p>
  if (!data) return <Pending error={error} />
  return <>
    <div className="stats-grid" aria-label="BET capacity">
      <Stat icon={Store} tone="blue" label="Eligible for automatic routing" value={data.eligible}
        detail={data.assigned + ' assigned to this team'} />
      <Stat icon={CalendarDays} tone="teal" label="Workdays in range" value={data.workdays}
        detail={data.default_days + ' with a Monday–Friday week'} />
      <Stat icon={Store} tone="orange" label="Stores left" value={data.remaining} detail={data.weekly_capacity + ' stores per full week'} />
      <Stat icon={CalendarDays} tone="green" label="Estimated area finish" value={data.finish || '—'}
        detail={data.days_needed + ' working days needed'} />
    </div>
    <p>Company holidays are skipped. The estimate includes unfinished scheduled stores. {data.deferred} available or assigned deferred orders.</p>
    <p>Weather area · <strong>{area.pending ? 'Locating city…' : area.data?.label || 'Unavailable'}</strong>
      {area.data?.label ? ' · Deferred work within ' + area.data.radius + ' miles is shown first during adjustments.' : ' · Set the team city to enable nearby deferred work.'}</p>
    {!data.workdays ? <p role="alert">No workdays in range. Change your dates or allowed weekdays.</p>
      : data.finish > settings.end && <p role="status">The projected finish is after the last work day.</p>}
    {!data.eligible && <p>No stores available for automatic routing. Review the exclusions or select eligible stores manually.</p>}
    {!!data.missing.length && <details><summary>{data.missing.length} stores missing coordinates</summary>
      <Grid rows={data.missing} columns={{ store_number: 'Store', address: 'Address', city: 'City', state: 'State' }} /></details>}
    {!!data.existing.length && <details><summary>{data.existing.length} scheduled or completed stops</summary>
      <Grid rows={data.existing.map(row => ({ ...row, schedule_date: row.schedule_date?.slice(0, 10) }))}
        columns={{ store_number: 'Store', city: 'City', schedule_date: 'Date', status: 'Status' }} /></details>}
  </>
}

function boundary(points, name, color) {
  return { area_name: name, color, geometry: { type: 'Polygon', coordinates: [[...points, points[0]]] } }
}

export function BetRoute({ stores, excluded = [], team, order, changeOrder, path, settings, download, busy, onExpired, onEditing }) {
  const [tolerance, setTolerance] = useState(2)
  const [notice, setNotice] = useState('')
  const mapStores = useMemo(() => [...stores, ...excluded], [stores, excluded])
  const [points, setPoints] = useState(null)
  const [radius, setRadius] = useState(null)
  const [target, setTarget] = useState(Number(settings.capacity) || 1)
  const [replace, setReplace] = useState(true)
  const [stretch, setStretch] = useState([0, 0, 0, 0])
  const [page, setPage] = useState(1)
  const [positions, setPositions] = useState({})
  const indexed = useMemo(() => new Map(stores.map(store => [store.id, store])), [stores])
  const { data, error } = usePlanningReview(path + '/area-route', points ? {
    points, radius, stretch, target, direction: settings.direction, exclude_completed: settings.exclude_completed,
  } : undefined, onExpired)
  const areas = points ? [radius ? { center: [points[0][1], points[0][0]], radius, area_name: 'Drawn circle', color: '#2563eb' }
    : boundary(points, 'Drawn area', '#2563eb')] : []
  if (data?.bounds) {
    const [s, n, w, e] = data.bounds
    areas.push(boundary([[w, s], [e, s], [e, n], [w, n]], 'Extended area', '#ff7a00'))
  }
  const size = 25
  const current = Math.min(page, Math.max(1, Math.ceil(order.length / size)))
  const selected = order.map(id => indexed.get(id)).filter(Boolean)
  const rows = selected.map((row, index) => ({ ...row, position: index + 1 }))
  const proposed = data ? [...new Set([...(replace ? [] : order), ...data.ids])] : []
  const overLimit = proposed.length > 1000 || proposed.some(id => !indexed.has(id))
  function update(ids, applying = false, replacing = false) {
    if (busy || (!applying && (editing || (replacing && order.length)) &&
      !window.confirm('Discard the affected manual route or pending stop changes?'))) return
    setNotice('')
    setPositions({})
    changeOrder(ids)
  }
  function choose(id) {
    const store = mapStores.find(row => row.id === id)
    if (!store) return setNotice('No store within the current click tolerance.')
    if (!indexed.has(id)) return setNotice('Store ' + store.store_number + ' is visible only. Check the service type, schedule and completion filters.')
    update(order.includes(id) ? order.filter(value => value !== id) : [...order, id])
  }
  function move(index, delta) {
    const next = order.slice()
    ;[next[index], next[index + delta]] = [next[index + delta], next[index]]
    update(next)
  }
  function applyPositions() {
    update(rows.filter(row => !positions[row.id]?.remove)
      .sort((a, b) => (positions[a.id]?.value ?? a.position) - (positions[b.id]?.value ?? b.position)
        || String(a.store_number).localeCompare(String(b.store_number))).map(row => row.id), true)
  }
  function edit(id, patch) {
    setPositions(prev => ({ ...prev, [id]: { ...prev[id], ...patch } }))
  }
  const editing = !!Object.keys(positions).length
  useEffect(() => {
    onEditing(editing)
    return () => onEditing(false)
  }, [editing, onEditing])
  return <Panel title="Manual stop order" subtitle="Click markers to add or remove stores. Draw an area to build a route using the selected direction.">
    <p>{stores.length} eligible · {order.length} stops selected. Dashed lines show stop order only. Manual routing can include other teams’ Standard stores.</p>
    <div className="filterbar">
      <Button disabled={!stores.length || stores.length > 1000} onClick={() => update(stores.map(row => row.id), false, true)}>Load eligible stores</Button>
      <Button disabled={!order.length} onClick={() => update([], false, true)}>Clear manual route</Button>
      <Button disabled={!order.length || busy || editing} icon={Download} onClick={download}>Export manual route CSV</Button>
    </div>
    {stores.length > 1000 && <p>Choose up to 1,000 stores per route.</p>}
    <div className="filterbar">
      <label className="select-control">Store click tolerance · {tolerance} miles
        <input aria-label="Store click tolerance miles" type="range" min="0.25" max="10" step="0.25" value={tolerance}
          onChange={event => setTolerance(Number(event.target.value))} /></label>
      <span>{mapStores.length} active stores · {excluded.length} ineligible</span>
    </div>
    <p className="thresholds">Green · selected team. Blue · other eligible stores. Gray · visible only. Orange · route stops.</p>
    {notice && <p role="status">{notice}</p>}
    <Suspense fallback={<Pending />}><GeographicMap title="BET route builder map" stores={mapStores} selectOnMarker
      areas={areas} routes={[selected.map(row => [row.longitude, row.latitude])]}
      selected={order} onSelection={(_, vertices, meters) => { setPoints(vertices); setRadius(meters ?? null) }}
      onStore={choose} clickTolerance={tolerance}
      colorFor={row => !indexed.has(row.id) ? '#64748b' : team === row.assigned_brand_team_id ? '#16a34a' : '#2563eb'}
      numberFor={row => order.indexOf(row.id) + 1}
      describe={row => [row.address, row.city, row.brand_area, row.service_type,
        indexed.has(row.id) ? 'Eligible' : 'Visible only']} /></Suspense>
    {points && <section>
      <div className="filterbar">
        <label className="select-control">Stores to build<input type="number" min="1" max="1000" value={target}
          onChange={e => setTarget(Number(e.target.value))} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={replace} onChange={e => setReplace(e.target.checked)} /> Replace manual route</label>
        <Button onClick={() => { setPoints(null); setStretch([0, 0, 0, 0]) }}>Clear area</Button>
      </div>
      <details><summary>Stretch boundary by miles</summary><div className="filterbar">
        {['North', 'South', 'East', 'West'].map((name, index) => <label key={name} className="select-control">{name} miles
          <input type="number" min="0" max="250" step="5" value={stretch[index]}
            onChange={e => setStretch(stretch.map((v, i) => i === index ? Number(e.target.value) : v))} /></label>)}
      </div></details>
      {!data ? <Pending error={error} /> : <>
        <p>{data.eligible} eligible in area · {data.added} added by stretch · {data.eligible - data.ids.length} left out by target</p>
        {overLimit && <p role="alert">Review store availability and the 1,000 stop limit.</p>}
        <Button variant="primary" icon={MapPin} disabled={overLimit || !data.ids.length}
          onClick={() => update(proposed, false, replace)}>Build route from drawn area ({proposed.length} stops)</Button>
      </>}
    </section>}
    {!!rows.length && <form onSubmit={event => { event.preventDefault(); applyPositions() }}>
      <Grid id="id" columns={{ position: 'Stop', store_number: 'Store', city: 'City', state: 'State', service_type: 'Service', brand_area: 'Brand area' }}
        rows={rows.slice((current - 1) * size, current * size)}
        action={row => <div className="filterbar">
          <input type="number" min="1" max="9999" required aria-label={'Position for store ' + row.store_number}
            style={{width: '5rem'}} value={positions[row.id]?.value ?? row.position}
            onChange={e => edit(row.id, { value: e.target.value })} />
          <Button type="button" icon={ArrowUp} aria-label={'Move store ' + row.store_number + ' earlier'} disabled={editing || row.position === 1}
            onClick={() => move(row.position - 1, -1)} />
          <Button type="button" icon={ArrowDown} aria-label={'Move store ' + row.store_number + ' later'} disabled={editing || row.position === order.length}
            onClick={() => move(row.position - 1, 1)} />
          <label className="checkbox-row"><input type="checkbox" checked={Boolean(positions[row.id]?.remove)}
            aria-label={'Remove store ' + row.store_number} onChange={e => edit(row.id, { remove: e.target.checked })} />Remove</label>
        </div>} />
      <Button type="submit" variant="primary" disabled={!editing || Object.values(positions).some(row => row.value !== undefined
        && (!Number.isInteger(+row.value) || +row.value < 1 || +row.value > 9999))}>Update route order</Button>
      {editing && <Button type="button" icon={X} onClick={() => {
        if (window.confirm('Discard pending BET stop changes?')) setPositions({})
      }}>Discard edits</Button>}
    </form>}
    {rows.length > size && <Pager page={current} setPage={setPage} total={rows.length} size={size} />}
  </Panel>
}
