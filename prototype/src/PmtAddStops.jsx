import React, { lazy, Suspense, useState } from 'react'
import { ArrowDown, ArrowUp, MapPin } from 'lucide-react'
import { Button, Panel, SearchBox, Select } from './ui'
import { Pending, post, useResource } from './live'
import { Grid, Pager } from './workflows'

const GeographicMap = lazy(() => import('./GeographicMap'))
const describe = row => [row.address, row.city, row.scheduled_technician || 'No active stop']
const storeKey = number => String(number).trim().toLowerCase()

export default function PmtAddStops({ plan, path, onSaved, onExpired, review, setReview, active }) {
  const [form, setForm] = useState({
    employee: plan.people[0].employee_id, direction: plan.directions[0], start: plan.start.slice(0, 7),
    end: plan.end.slice(0, 7), manual: [], auto: false, transfer: false, include_active: false,
    capacity: plan.target || 10, notes: '',
  })
  const [showMap, setShowMap] = useState(false)
  const [search, setSearch] = useState('')
  const [paste, setPaste] = useState('')
  const [page, setPage] = useState(1)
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
  const stores = useResource(path + '?' + new URLSearchParams({ employee: form.employee, direction: form.direction }), onExpired)
  const pool = stores.data || []
  const available = pool.filter(row => !row.completed && (!row.already_scheduled || (row.conflict ? form.transfer : form.include_active)))
  const indexed = new Map(available.map(row => [row.store_id, row]))
  const selected = form.manual.map(id => indexed.get(id)).filter(Boolean)
  const filtered = available.filter(row => [row.store_number, row.address, row.city, row.scheduled_technician]
    .some(value => value && String(value).toLowerCase().includes(search.trim().toLowerCase())))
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
        ({ value: String(row.employee_id), label: row.technician_name }))} onChange={value => scope({ employee: Number(value), transfer: false, include_active: false })} />
      <Select label="Suggested order" value={form.direction} disabled={busy} options={plan.directions}
        onChange={direction => { setPage(1); change({ direction }) }} />
      <label className="select-control">First scheduled month<input type="month" value={form.start}
        onChange={e => change({ start: e.target.value })} /></label>
      <label className="select-control">Stores per month<input type="number" min={1} max={100} value={form.capacity}
        onChange={e => change({ capacity: Number(e.target.value) })} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={form.auto} onChange={e => change({ auto: e.target.checked })} />Auto-fill remaining stores</label>
      {form.auto && <label className="select-control">Fill through<input type="month" min={form.start} value={form.end}
        onChange={e => change({ end: e.target.value })} /></label>}
    </div>
    {stores.data ? <>
      <p>{pool.length} assigned · {pool.filter(row => !row.completed && !row.already_scheduled).length} available · {pool.filter(row => row.conflict).length} active with another PMT · {pool.filter(row => row.completed).length} completed this cycle and excluded</p>
      <div className="filterbar">
        <label className="checkbox-row"><input type="checkbox" checked={form.include_active}
          onChange={e => scope({ include_active: e.target.checked })} />Include this technician’s existing stops</label>
        <label className="checkbox-row"><input type="checkbox" checked={form.transfer}
          onChange={e => scope({ transfer: e.target.checked })} />Include transfers from other PMTs</label>
      </div>
      <p className="thresholds">Changing technician or eligibility clears manual selections. Transfers change schedule records only. Existing store ownership is preserved.</p>
      <div className="filterbar">
        <SearchBox placeholder="Search eligible stores" value={search} onChange={value => { setPage(1); setSearch(value) }} />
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
      <Grid id="store_id" columns={{ store_number: 'Store', city: 'City', state: 'State', distance_from_home: 'Home miles', scheduled_technician: 'Scheduled PMT' }}
        rows={filtered.slice((page - 1) * 25, page * 25)} action={row =>
          <Button onClick={() => toggle(row.store_id)}>{form.manual.includes(row.store_id) ? 'Deselect ' : 'Select '}{row.store_number}</Button>} />
      {filtered.length > 25 && <Pager page={page} setPage={setPage} total={filtered.length} />}
      {!!selected.length && <details><summary>Manual stop order · {selected.length}</summary>
        {selected.map((row, index) => <div key={row.store_id} className="filterbar">
          <strong>{index + 1} · Store {row.store_number}</strong>
          <Button icon={ArrowUp} aria-label={'Earlier · ' + row.store_number} disabled={!index} onClick={() => move(index, -1)} />
          <Button icon={ArrowDown} aria-label={'Later · ' + row.store_number} disabled={index === selected.length - 1} onClick={() => move(index, 1)} />
          <Button onClick={() => toggle(row.store_id)}>Remove</Button>
        </div>)}
      </details>}
      <label className="select-control">Add note<textarea value={form.notes} maxLength={8000} onChange={e => change({ notes: e.target.value })} /></label>
      <Button variant="primary" disabled={busy || (!form.auto && !selected.length) || !available.length} onClick={() => request(false)}>
        Preview additions
      </Button>
    </> : <Pending error={stores.error} />}
    {error && <p role="alert">{error}</p>}
    {review && <>
      <h3>{review.rows.length} proposed stops · {review.overflow} outside capacity</h3>
      {(review.start !== plan.start || review.end !== plan.end) &&
        <p role="alert">Saving extends this plan to {review.start} through {review.end}. Check stops outside the original period before proceeding.</p>}
      <p>Dates use the first available workday. Existing stops in the same months may be renumbered when merged.</p>
      <Grid id="store_id" rows={review.rows.map(row => ({ ...row, date: row['Proposed Date'].slice(0, 10) }))}
        columns={{ technician: 'PMT', store_number: 'Store', date: 'Proposed date', 'Proposed Stop': 'Stop', 'Manual or Auto-Filled': 'Source',
          distance_from_home: 'Home miles', 'Distance From Previous Stop': 'Miles from previous' }} />
      {!!review.current.length && <>
        <h3>Active stops being moved or replaced</h3>
        <Grid id="id" rows={review.current} columns={{ technician: 'Current PMT', store_number: 'Store', schedule_date: 'Current date', status: 'Status' }} />
      </>}
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />
        Confirm the additions and transfers shown above</label>
      <Button variant="primary" disabled={busy || !confirmed} onClick={() => request(true)}>Apply additions</Button>
      <Button disabled={busy} onClick={() => change({})}>Discard addition preview</Button>
    </>}
  </Panel>
}
