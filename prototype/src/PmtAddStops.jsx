import { visitDate } from './pmtVisitDate'
import React, { lazy, Suspense, useState } from 'react'
import { ArrowDown, ArrowUp, MapPin } from 'lucide-react'
import { Button, Panel, SearchBox, Select } from './ui'
import { Pending, post, useResource } from './live'
import { Grid, Pager } from './workflows'

const GeographicMap = lazy(() => import('./GeographicMap'))
const describe = row => [row.address, row.city, row.scheduled_technician || 'No active stop']
const storeKey = number => String(number).trim().toLowerCase()

function AdditionMap({ rows, title, proposal = false }) {
  const [period, setPeriod] = useState('')
  const [page, setPage] = useState(1)
  const [show, setShow] = useState(false)
  const months = [...new Set(rows.map(row => row.date.slice(0, 7)))].sort()
  const selected = rows.filter(row => !period || row.date.startsWith(period))
  const segments = [[]]
  const stores = []
  let previous
  const color = row => !proposal ? '#2563eb' : row.source.startsWith('Manual') ? '#00a86b' : '#f97316'
  for (const row of selected) {
    const month = row.date.slice(0, 7)
    if (previous && month !== previous) segments.push([])
    previous = month
    if (Number.isFinite(row.latitude) && Number.isFinite(row.longitude)) {
      segments.at(-1).push([row.longitude, row.latitude])
      stores.push(row)
    } else segments.push([])
  }
  return <>
    <div className="filterbar">
      <Select label={title + ' month'} value={period} onChange={value => { setPeriod(value); setPage(1) }}
        options={[{ value: '', label: 'All months' }, ...months]} />
      <Button icon={MapPin} onClick={() => setShow(!show)}>{show ? 'Hide' : 'Show'} {title}</Button>
    </div>
    <Grid id="id" rows={selected.slice((page - 1) * 25, page * 25)} columns={{ store_number: 'Store', city: 'City', state: 'State',
      date: proposal ? 'Proposed date' : 'Date', stop: 'Stop', ...(proposal ? { technician: 'PMT',
        scheduled_technician: 'Current PMT', source: 'Source', distance_from_home: 'Home miles',
        'Distance From Previous Stop': 'Miles from previous' } : { status: 'Status' }) }} />
    {selected.length > 25 && <Pager page={page} setPage={setPage} total={selected.length} allowJump />}
    {show && <>
      <p>Lines show stop order within each month. {proposal && 'Green marks manual choices and orange marks auto-fill.'}</p>
      {stores.length !== selected.length && <p role="status">{selected.length - stores.length} stops lack coordinates.</p>}
      {!!stores.length && <Suspense fallback={<Pending />}><GeographicMap title={title} stores={stores}
        fitKey={period} colorFor={color} numberFor={row => row.stop} routes={segments.filter(segment => segment.length > 1)}
        describe={row => [row.date, 'Stop ' + row.stop, row.source || row.status, row.city]} /></Suspense>}
    </>}
  </>
}

function AdditionImpact({ review, plan, employee }) {
  const transferred = new Map(review.current.filter(row => row.employee_id && row.employee_id !== employee)
    .map(row => [row.employee_id, row.technician]))
  const moving = new Set(review.rows.map(row => row.store_id))
  return <>
    <AdditionMap proposal title="proposed addition map" rows={review.rows.map(row => ({ ...row, id: row.store_id,
      date: visitDate(row, 'Proposed Date'), stop: row['Proposed Stop'], source: row['Manual or Auto-Filled'] }))} />
    {[...transferred].map(([id, name]) => {
      const remaining = plan.rows.filter(row => row.editable && row.employee_id === id && !moving.has(row.store_id))
        .map(row => ({ ...row, id: row.schedule_item_id, date: visitDate(row), stop: row.sequence_number }))
      return <details key={id} className="help-section">
        <summary>Remaining route for {name} · {remaining.length} {remaining.length === 1 ? 'stop' : 'stops'}</summary>
        {remaining.length ? <AdditionMap rows={remaining} title={'remaining route for ' + name} /> :
          <p>No active assigned stops remain for this technician in the plan.</p>}
      </details>
    })}
  </>
}

function TransferReview({ pool }) {
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const rows = pool.flatMap(store => (store.conflicting_stops || []).map(stop => ({
    ...stop, technician: stop.technician || 'Unassigned', date: visitDate(stop),
    store: store.store_number, city: store.city, state: store.state, miles: store.distance_from_home,
    eligibility: store.completed ? 'Completed · excluded' : 'Review transfer',
  })))
  if (!rows.length) return null
  const matches = rows.filter(row => [row.store,row.technician,row.city,row.state,row.date].join(' ')
    .toLowerCase().includes(search.trim().toLowerCase()))
  return <details>
    <summary>Review stops with another PMT · {rows.length}</summary>
    <p>Each active stop is shown separately. Checking this list does not select stores or change ownership.</p>
    <SearchBox placeholder="Find conflicting stops…" value={search} onChange={value => { setSearch(value); setPage(1) }} />
    <Grid id="id" rows={matches.slice((page-1)*25,page*25)} columns={{store:'Store', city:'City', state:'State',
      technician:'Scheduled PMT', date:'Active date', sequence_number:'Stop', status:'Status', miles:'Home miles',
      eligibility:'Transfer review'}} />
    <Pager page={page} setPage={setPage} total={matches.length} allowJump />
  </details>
}

function monthIndex(value) {
  const [year, month] = value.split('-').map(Number)
  return year * 12 + month - 1
}

export default function PmtAddStops({ plan, path, onSaved, onExpired, review, setReview, active, initialTechnician, initialMonth }) {
  const initial = plan.people.find(row => String(row.employee_id) === initialTechnician)
  const employee = initial?.employee_id ?? plan.people[0].employee_id
  const capacityFor = id => Math.min(plan.published_targets?.[id] || plan.target || 10, 100)
  const [form, setForm] = useState({
    employee, direction: plan.directions[0], start: initialMonth || plan.start.slice(0, 7),
    end: plan.end.slice(0, 7), manual: [], auto: false, transfer: false, include_active: false,
    capacity: capacityFor(employee), notes: '',
  })
  const [showMap, setShowMap] = useState(false)
  const [search, setSearch] = useState('')
  const [paste, setPaste] = useState('')
  const [page, setPage] = useState(1)
  const [limit, setLimit] = useState('50')
  const size = Number.isInteger(+limit) && +limit >= 1 && +limit <= 250 ? +limit : 50
  const months = form.auto ? monthIndex(form.end) - monthIndex(form.start) + 1 : 1
  const validPeriod = form.start && months >= 1 && months <= 13 && Number.isInteger(form.capacity) && form.capacity >= 1 && form.capacity <= 100
  React.useEffect(() => {
    if (!active) { setConfirmed(false); setShowMap(false) }
  }, [active])
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const mounted = React.useRef(false)
  React.useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  const [error, setError] = useState('')
  const stores = useResource(path + '?' + new URLSearchParams({ employee: form.employee, direction: form.direction, start: form.start }), onExpired)
  const pool = (stores.data || []).map(row => !row.conflicting_stops?.length ? row : {
    ...row,
    scheduled_technician: row.conflicting_stops.map(stop => stop.technician || 'Unassigned').join(', '),
    scheduled_date: row.conflicting_stops.map(stop => visitDate(stop)).join(', '),
  })
  const available = pool.filter(row => !row.completed && (!row.already_scheduled || (row.conflict ? form.transfer : form.include_active)))
  const indexed = new Map(available.map(row => [row.store_id, row]))
  const selected = form.manual.map(id => indexed.get(id)).filter(Boolean)
  const filtered = available.filter(row => [row.store_number, row.address, row.city, row.state, row.scheduled_technician]
    .some(value => value && String(value).toLowerCase().includes(search.trim().toLowerCase())))
  const shown = filtered.slice((page - 1) * size, page * size)
  const marked = new Set(form.manual)
  function change(values) {
    if (busy) return
    setForm(previous => ({ ...previous, ...values }))
    setReview(null); setConfirmed(false); setError('')
  }
  function scope(values) {
    setPage(1); setPaste(''); setSearch('')
    change({ ...values, manual: [] })
  }
  function toggle(id) {
    change({ manual: form.manual.includes(id) ? form.manual.filter(num => num !== id) : [...form.manual, id] })
  }
  function move(index, delta) {
    const manual = form.manual.slice()
    ;[manual[index], manual[index + delta]] = [manual[index + delta], manual[index]]
    change({ manual })
  }
  function bulk() {
    const byNumber = new Map(available.map(row => [storeKey(row.store_number), row.store_id]))
    const numbers = paste.split(/[\s,;|]+/).filter(Boolean)
    const unmatched = numbers.filter(num => !byNumber.has(storeKey(num)))
    if (unmatched.length) {
      setError('Unavailable store numbers · ' + unmatched.join(', '))
      return
    }
    change({ manual: [...new Set([...form.manual, ...numbers.map(number => byNumber.get(storeKey(number)))])] })
    setPaste('')
  }
  async function request(save) {
    setError(''); setBusy(true)
    try {
      const result = await post(path + (save ? '/apply-add' : '/preview-add'), {
        ...form, version: plan.version, ...(save ? { confirm: confirmed, signature: review.signature } : {}),
      })
      if (save) onSaved({ ...result, action: 'add' })
      else if (mounted.current) { setReview(result); setConfirmed(false) }
    } catch (failure) {
      setReview(null); setConfirmed(false)
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally { setBusy(false) }
  }
  return <Panel title="Add assigned stores" subtitle="Start with your selected stores in click order. Auto-fill adds eligible stores in the suggested order up to the monthly limit.">
    <div className="filterbar">
      <Select label="Add stops to" value={String(form.employee)} disabled={busy} options={plan.people.map(row =>
        ({ value: String(row.employee_id), label: row.technician_name }))} onChange={value => scope({
          employee: Number(value), capacity: capacityFor(value), transfer: false, include_active: false })} />
      <Select label="Suggested order" value={form.direction} disabled={busy} options={plan.directions}
        onChange={direction => { setPage(1); change({ direction }) }} />
      <label className="select-control">First scheduled month<input type="month" value={form.start}
        onChange={e => change({ start: e.target.value, end: e.target.value > form.end ? e.target.value : form.end })} /></label>
      <label className="select-control">Stores per month<input type="number" min={1} max={100} value={form.capacity}
        onChange={e => change({ capacity: Number(e.target.value) })} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={form.auto} onChange={e => change({ auto: e.target.checked })} />Auto-fill remaining stores</label>
      {form.auto && <label className="select-control">Fill through<input type="month" min={form.start} value={form.end}
        onChange={e => change({ end: e.target.value })} /></label>}
    </div>
    {!validPeriod ? <p role="alert">Choose 1–100 stores per month and a valid period of up to 13 months.</p> : form.auto &&
      <div className="import-counts"><span>Cycle capacity<b>{months * form.capacity}</b>{months} × {form.capacity} stores</span>
        <span>Manual selections<b>{selected.length}</b>Scheduled first</span>
        <span>Outside capacity<b>{Math.max(0, available.length - months * form.capacity)}</b>Eligible stores</span></div>}
    {stores.data ? <>
      <p>{pool.length} assigned · {pool.filter(row => !row.completed && !row.already_scheduled).length} available · {pool.filter(row => row.already_scheduled).length} already active · {pool.filter(row => row.conflict).length} active with another PMT · {pool.filter(row => row.completed).length} completed this cycle and excluded</p>
      <TransferReview key={form.employee} pool={pool} />
      <div className="filterbar">
        <label className="checkbox-row"><input type="checkbox" checked={form.include_active}
          onChange={e => scope({ include_active: e.target.checked })} />Include this technician’s existing stops</label>
        <label className="checkbox-row"><input type="checkbox" checked={form.transfer}
          onChange={e => scope({ transfer: e.target.checked })} />Include transfers from other PMTs</label>
      </div>
      <p className="thresholds">Changing technician or eligibility clears manual selections. Transfers change schedule records only. Existing store ownership is preserved.</p>
      <div className="filterbar">
        <SearchBox placeholder="Search eligible stores" value={search} onChange={value => { setPage(1); setSearch(value) }} />
        <label className="select-control">Stores per page<input type="number" min={1} max={250} value={limit}
          onChange={e => { setLimit(e.target.value); setPage(1) }} onBlur={() => setLimit(String(size))} /></label>
        <Button disabled={!shown.length || shown.every(row => marked.has(row.store_id)) || busy}
          onClick={() => change({ manual: [...new Set([...form.manual, ...shown.map(row => row.store_id)])] })}>Select page ({shown.length})</Button>
        <Button icon={MapPin} onClick={() => setShowMap(!showMap)}>{showMap ? 'Hide selection map' : 'Select on map'}</Button>
        <Button onClick={() => change({ manual: [] })} disabled={!form.manual.length}>Clear manual selection</Button>
      </div>
      <details><summary>Paste store numbers</summary>
        <label className="select-control">Store numbers in route order<textarea value={paste} onChange={e => setPaste(e.target.value)} /></label>
        <Button onClick={bulk} disabled={!paste.trim()}>Add pasted stores</Button>
      </details>
      {showMap && <Suspense fallback={<Pending />}><GeographicMap title="Assigned stores for PMT scheduling"
        stores={filtered.map(row => ({ ...row, id: row.store_id }))} selected={form.manual} describe={describe}
        onStore={toggle} selectOnMarker onSelection={ids => change({ manual: [...new Set([...form.manual, ...ids])] })} /></Suspense>}
      {form.auto && <p className="thresholds">Auto-fill considers all eligible stores, including those outside the current search and page.</p>}
      <Grid id="store_id" columns={{ store_number: 'Store', address: 'Address', city: 'City', state: 'State', distance_from_home: 'Home miles',
        scheduled_technician: 'Scheduled PMT', scheduled_date: 'Active date', scheduled_count: 'Active stops' }}
        rows={shown.map(row => ({ ...row, scheduled_date: row.conflicting_stops?.length ? row.scheduled_date :
          row.scheduled_date?.slice(0, 10) }))} action={row =>
          <Button aria-pressed={marked.has(row.store_id)} onClick={() => toggle(row.store_id)}>{marked.has(row.store_id) ? 'Deselect ' : 'Select '}{row.store_number}</Button>} />
      {filtered.length > size && <Pager page={page} setPage={setPage} total={filtered.length} size={size} allowJump />}
      {!!selected.length && <details><summary>Manual stop order · {selected.length}</summary>
        {selected.map((row, index) => <div key={row.store_id} className="filterbar">
          <strong>{index + 1} · Store {row.store_number}</strong>
          <Button icon={ArrowUp} aria-label={'Earlier · ' + row.store_number} disabled={!index} onClick={() => move(index, -1)} />
          <Button icon={ArrowDown} aria-label={'Later · ' + row.store_number} disabled={index === selected.length - 1} onClick={() => move(index, 1)} />
          <Button onClick={() => toggle(row.store_id)}>Remove</Button>
        </div>)}
      </details>}
      <label className="select-control">Add note<textarea value={form.notes} maxLength={8000} onChange={e => change({ notes: e.target.value })} /></label>
      <Button variant="primary" disabled={busy || !validPeriod || (!form.auto && !selected.length) || !available.length} onClick={() => request(false)}>
        Preview additions
      </Button>
    </> : <Pending error={stores.error} />}
    {error && <p role="alert">{error}</p>}
    {review && <>
      <h3>{review.rows.length} proposed {review.rows.length === 1 ? 'stop' : 'stops'} · {review.overflow} outside capacity</h3>
      <p className="thresholds">Saving applies the entire preview across all months and pages.</p>
      {(review.start !== plan.start || review.end !== plan.end) &&
        <p role="alert">Saving extends this plan to {review.start} through {review.end}. Check stops outside the original period before proceeding.</p>}
      <p>Dates use the first available workday. Existing stops in the same months may be renumbered when merged.</p>
      {active && <AdditionImpact review={review} plan={plan} employee={form.employee} />}
      {!!review.current.length && <>
        <h3>Active stops being moved or replaced</h3>
        <Grid id="id" rows={review.current.map(row => ({ ...row, schedule_date: visitDate(row) }))} columns={{ technician: 'Current PMT', store_number: 'Store', schedule_date: 'Current date', status: 'Status' }} />
      </>}
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />
        Confirm the additions and transfers shown above</label>
      <Button variant="primary" disabled={busy || !confirmed} onClick={() => request(true)}>Apply additions</Button>
      <Button disabled={busy} onClick={() => change({})}>Discard addition preview</Button>
    </>}
  </Panel>
}
