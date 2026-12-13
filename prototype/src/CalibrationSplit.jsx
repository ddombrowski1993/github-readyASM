import React, { useMemo, useState } from 'react'
import GeographicMap from './GeographicMap'
import { Button, Panel, Select } from './ui'
import { post } from './live'
import { Grid, MapDownload, Pager } from './workflows'

function summarize(preview) {
  const counts = new Map(), cities = []
  for (const anchor of preview?.anchors || []) {
    counts.set(anchor.id, {team:anchor.team_name, nearest:0, manual:0, cities:new Map()})
  }
  for (const row of preview?.rows || []) {
    const group = counts.get(row.target)
    if (row.assignment_reason === 'Manual preview move') group.manual++
    else group.nearest++
    const city = row.city?.trim() || 'City unavailable'
    group.cities.set(city,(group.cities.get(city)||0)+1)
  }
  for (const group of counts.values()) {
    for (const [city,total] of group.cities) cities.push({team:group.team,city,total})
  }
  cities.sort((a,b)=>a.team.localeCompare(b.team)||b.total-a.total||a.city.localeCompare(b.city))
  return {counts,cities}
}

export default function CalibrationSplit({ path, onExpired, onSaved, layer, group, teams }) {
  const bulk = Boolean(layer)
  const title = bulk ? group + ' team assignment' : 'Calibration area split'
  const [scope, setScope] = useState('unassigned')
  const [preview, setPreview] = useState(null)
  const [selected, setSelected] = useState([])
  const [target, setTarget] = useState('')
  const [moves, setMoves] = useState({})
  const [confirmed, setConfirmed] = useState(false)
  const [page, setPage] = useState(1)
  const [cityPage,setCityPage] = useState(1)
  const {counts,cities}=useMemo(()=>summarize(preview),[preview])
  const selectedIds = new Set(selected)
  const chosen = new Map()
  if(selected.length) for(const row of preview?.rows || []) {
    if(selectedIds.has(row.id)) chosen.set(row.target,(chosen.get(row.target)||0)+1)
  }
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')

  async function submit(edits, apply = false) {
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const result = await post(path + (bulk ? '/auto' : '/split'), {
        scope, layer, teams, moves: edits, apply, confirm: confirmed, signature: preview?.signature,
      })
      setSelected([])
      setConfirmed(false)
      setMoves(edits)
      setPage(1)
      setCityPage(1)
      if (apply) {
        setPreview(null)
        setMessage('Saved ' + (group || 'Calibration') + ' assignments for ' + result.updated + ' stores.')
        onSaved()
      } else {
        setPreview(result)
        setTarget('')
      }
    } catch (e) {
      if (e.status === 401) onExpired()
      setConfirmed(false)
      setPreview(null)
      setError(e.message)
    } finally { setBusy(false) }
  }

  const techs = new Map(preview?.anchors.map(a => [a.id, a]))
  const name = row => {
    const target = techs.get(row.target)
    if (bulk && layer !== 'bet') return target.team_name + ' · ' + (target.technician ||
      (layer === 'pmt' ? 'No PMT assigned' : 'Retain current technician'))
    return target.team_name
  }
  const color = row => techs.get(row.target).color
  const current = row => row.current_name || techs.get(row.current)?.team_name || (row.current ? 'Other technician' : 'Unassigned')
  const details = row => [row.address, row.city, 'Current · ' + current(row), 'Proposed · ' + name(row), row.assignment_reason]
  const toggle = id => setSelected(ids => ids.includes(id) ? ids.filter(value => value !== id) : [...ids, id])
  return <Panel title={title}
    subtitle={bulk ? 'Assign all active mapped field-service stores to the closest selected team city. This can replace existing assignments.' :
      'Assign mapped stores to the nearest technician city. The main nearby city takes priority over home city. Review and adjust before saving.'}>
    <div className="filterbar">
      {!bulk && <Select label="Stores to split" disabled={busy} value={scope}
        onChange={value => { setScope(value); setPreview(null); setMessage(''); setError('') }}
        options={[{ value: 'unassigned', label: 'Unassigned Calibration stores only' }, { value: 'all', label: 'All active field-service stores' }]} />}
      <Button disabled={busy} onClick={() => submit({})}>{busy ? 'Working…' : preview ? 'Reset preview' : bulk ? 'Preview auto assignment' : 'Preview area split'}</Button>
    </div>
    {error && <p role="alert">{error}</p>}
    {message && <p role="status">{message}</p>}
    {preview && <>
      <p role="status">{preview.rows.length} stores in preview · {preview.missing} without usable coordinates</p>
      {layer === 'pmt' && preview.anchors.some(a => !a.technician) && <p role="alert">
        A selected team has no linked PMT. Saving removes the individual PMT assignment for stores routed to that team.
      </p>}
      {!!preview.excluded.length && <p>Missing city or state · {preview.excluded.join(', ')}</p>}
      <div className="map-legend">{preview.anchors.map(a => <Button key={a.id} aria-pressed={target === String(a.id)}
        onClick={() => setTarget(String(a.id))}><i style={{ background: a.color }} />
        {a.team_name} · {a.city}, {a.state} · {counts.get(a.id).nearest+counts.get(a.id).manual}
      </Button>)}</div>
      {bulk && <details><summary>Assignment reasons by team</summary>
        <Grid columns={{ team: 'Team', nearest: 'Nearest city', manual: 'Manual moves' }}
          rows={[...counts.values()]} />
      </details>}
      <details><summary>Stores by team and city</summary>
        <Grid columns={{team:'Proposed team',city:'City',total:'Stores'}} rows={cities.slice((cityPage-1)*25,cityPage*25)}/>
        <Pager total={cities.length} page={cityPage} setPage={setCityPage} allowJump/>
      </details>
      <GeographicMap title={title + ' preview'} stores={preview.rows} describe={details}
        selected={selected} colorFor={color} onStore={toggle} onSelection={setSelected} fitKey={scope} />
      {!!chosen.size && <div className="map-selection" role="status"><strong>Selected by proposed team</strong>
        {[...chosen].map(([id,n])=><span key={id}>{techs.get(id).team_name} · {n}</span>)}</div>}
      <div className="filterbar">
        <Select label="Move selected stores to" value={target} onChange={setTarget} options={[
          { value: '', label: bulk ? 'Choose team' : 'Choose technician' }, ...preview.anchors.map(a => ({ value: String(a.id), label: a.team_name }))]} />
        <Button disabled={busy || !target || !selected.length}
          onClick={() => submit({ ...moves, ...Object.fromEntries(selected.map(id => [id, Number(target)])) })}>
          Move {selected.length} in preview
        </Button>
        <Button onClick={() => setSelected([])}>Clear chosen stores</Button>
        <MapDownload title={title + ' preview'} filename={bulk ? layer + '_auto_assign.html' : 'calibration_split.html'} stores={preview.rows}
          color={color} label={name} details={details}>{bulk ? 'Export auto assignment map' : 'Export split map'}</MapDownload>
      </div>
      <Grid columns={{ store_number: 'Store', city: 'City', previous: 'Current', next: 'Proposed', assignment_reason: 'Reason' }}
        rows={preview.rows.slice((page - 1) * 25, page * 25).map(row => ({ ...row, previous: current(row), next: name(row) }))}
        id="id" action={row => <Button aria-pressed={selectedIds.has(row.id)} onClick={() => toggle(row.id)}>Select store {row.store_number}</Button>} />
      <Pager page={page} setPage={setPage} total={preview.rows.length} allowJump />
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} disabled={busy}
        onChange={e => setConfirmed(e.target.checked)} /> {bulk ? 'I approve replacing the reviewed ' + group + ' assignments and boundaries.' :
          'I reviewed the split and approve updating Calibration teams, assignments and boundaries.'}</label>
      <Button disabled={busy || !confirmed || selected.length > 0} variant="primary"
        onClick={() => submit(moves, true)}>{bulk ? 'Save auto assignments' : 'Save Calibration split'}</Button>
    </>}
  </Panel>
}
