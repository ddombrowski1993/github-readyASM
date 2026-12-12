import React, { useState } from 'react'
import { MapPin, Save } from 'lucide-react'
import { Button } from './ui'
import { Pending, post, useResource } from './live'

const fields = { address: 'Street address', city: 'City', state: 'State', zip: 'ZIP' }
const limits = { address: 255, city: 120, state: 20, zip: 20 }

function Address({ values, change, prefix = '' }) {
  return <div className="inline-edit">{Object.entries(fields).map(([key, label]) =>
    <label key={key}>{prefix}{label}<input maxLength={limits[key]} value={values[key] ?? ''}
      onChange={event => change({ [key]: event.target.value })} /></label>)}</div>
}

function PublicBase({ lookup }) {
  const [base, setBase] = useState({})
  const [confirm, setConfirm] = useState(false)
  return <details className="help-section">
    <summary>Look up a public starting point</summary>
    <p>Use a public location near the starting point. These separate fields may be sent to US Census or OpenStreetMap. Keep home addresses and personal details private.</p>
    <Address prefix="Public · " values={base} change={change => { setBase({ ...base, ...change }); setConfirm(false) }} />
    <label className="checkbox-row"><input type="checkbox" checked={confirm} onChange={event => setConfirm(event.target.checked)} />
      I confirm this is a public location</label>
    <Button disabled={!confirm} onClick={() => lookup({ method: 'public', base, confirm })}>Find public coordinates</Button>
  </details>
}

export default function PmtLocations({ endpoint, onExpired, onSaved, busy, setBusy }) {
  const [revision, setRevision] = useState(0)
  const { data, error } = useResource(endpoint + '?locations=1&rev=' + revision, onExpired)
  const [edits, setEdits] = useState({})
  const [confirmed, setConfirmed] = useState(false)
  const [problem, setProblem] = useState('')
  const [notice, setNotice] = useState('')
  const rows = (data?.missing || []).map(row => ({ ...row, ...edits[row.id] }))
  const chosen = rows.filter(row => row.include)

  function change(id, values) {
    setEdits(prev => ({ ...prev, [id]: { ...prev[id], quality: '', match: '', ...values } }))
    setConfirmed(false)
    setProblem('')
    setNotice('')
  }

  async function run(action) {
    setBusy(true)
    setNotice('')
    setProblem('')
    try { await action() } catch (err) {
      if (err.status === 401) onExpired()
      else setProblem(err.message)
    } finally { setBusy(false) }
  }

  function lookup(row, params) {
    run(async () => {
      const found = await post(endpoint + '/locate', params)
      change(row.id, { ...found, include: true })
    })
  }

  function save() {
    run(async () => {
      const locations = chosen.map(({ id, version, address, city, state, zip, latitude, longitude }) =>
        ({ id, version, address, city, state, zip, latitude, longitude }))
      const result = await post(endpoint + '/save-locations', { locations, confirm: confirmed })
      setConfirmed(false)
      setEdits(Object.fromEntries(Object.entries(edits).filter(([, edit]) => !edit.include)))
      setRevision(value => value + 1)
      setNotice('Saved ' + result.saved + ' technician ' + (result.saved === 1 ? 'location' : 'locations') + '. Generate a new draft to use the updated mileage.')
      onSaved()
    })
  }

  if (!data) return <Pending error={error} />
  return <section aria-label="Missing technician locations">
    {notice && <p role="status">{notice}</p>}
    {!rows.length ? <p>All assigned technicians have home coordinates.</p> : <>
      <p className="thresholds">{rows.length} missing · Enter coordinates or estimate from saved stores in this workspace. Blank address fields keep their existing values. Saving clears the current draft.</p>
      <fieldset disabled={busy} style={{ border: 0, margin: 0, padding: 0, minWidth: 0 }}>
        {rows.map(row => <details key={row.id} className="help-section">
          <summary>{row.name} · {row.include ? 'Selected for save' : 'Missing coordinates'}</summary>
          <Address values={row} change={values => change(row.id, values)} />
          <Button icon={MapPin} onClick={() => lookup(row, { method: 'local', city: row.city, state: row.state, zip: row.zip })}>
            Estimate from local stores
          </Button>
          <PublicBase lookup={params => lookup(row, params)} />
          {row.quality && <p role="status">{row.quality} · {row.match}</p>}
          <div className="inline-edit">
            {['latitude', 'longitude'].map(key => <label key={key}>Home {key}
              <input type="number" step="any" value={row[key] ?? ''} onChange={event => change(row.id, { [key]: event.target.value, include: true })} />
            </label>)}
            <label className="checkbox-row"><input type="checkbox" checked={!!row.include}
              onChange={event => change(row.id, { include: event.target.checked, quality: row.quality, match: row.match })} />
              Save location for {row.name}</label>
          </div>
        </details>)}
        <div className="inline-edit">
          <label className="checkbox-row"><input type="checkbox" disabled={!chosen.length} checked={confirmed}
            onChange={event => setConfirmed(event.target.checked)} />Confirm selected profile updates ({chosen.length})</label>
          <Button icon={Save} variant="primary" disabled={!chosen.length || !confirmed} onClick={save}>Save home coordinates</Button>
        </div>
      </fieldset>
    </>}
    {problem && <p role="alert">{problem}</p>}
  </section>
}
