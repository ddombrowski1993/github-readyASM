import React, { lazy, Suspense, useState } from 'react'
import { Button, Panel, Select } from './ui'
import { Pending, post, useResource } from './live'
import { Grid } from './workflows'

const GeographicMap = lazy(() => import('./GeographicMap'))
const sourceModes = ['Unassigned stores only', 'Pull from selected technicians', 'Pull from overloaded technicians', 'All stores']

function TechnicianSelection({ legend, values, selected, setSelected }) {
  return <fieldset><legend>{legend}</legend><div className="map-selection">
    {values.map(item => <label className="checkbox-row" key={item.id}>
      <input type="checkbox" checked={selected.includes(item.id)} disabled={item.disabled}
        onChange={event => setSelected(event.target.checked ? [...selected, item.id] : selected.filter(id => id !== item.id))} />
      {item.name}
    </label>)}
  </div></fieldset>
}

export default function TerritoryRebalance({ path, layer, sourceTechnicians, onExpired, onSaved }) {
  const { data, error } = useResource(path + '/options', onExpired)
  const [mode, setMode] = useState(sourceModes[0])
  const [targets, setTargets] = useState([])
  const [sources, setSources] = useState([])
  const [count, setCount] = useState(20)
  const [distance, setDistance] = useState('')
  const [initial, setInitial] = useState(false)
  const [preview, setPreview] = useState(null)
  const [selected, setSelected] = useState([])
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [notice, setNotice] = useState('')
  const selectedSource = mode === sourceModes[1] ? sources : []

  function update(setter, value) {
    setter(value)
    setPreview(null)
    setConfirm(false)
    setNotice('')
  }

  async function submit(apply = false) {
    setBusy(true); setProblem(''); setNotice('')
    try {
      const result = await post(path + '/rebalance', {
        layer, targets, sources: selectedSource, source_mode: mode, count: Number(count),
        distance: distance ? Number(distance) : null, initial,
        ...(apply ? { apply: true, confirm, selected, signature: preview.signature } : {}),
      })
      if (apply) {
        setPreview(null)
        setConfirm(false)
        setNotice(result.changes.length + ' store assignments updated.')
        onSaved()
      } else {
        setPreview(result)
        setSelected(result.rows.map(row => row.store_id))
        setConfirm(false)
      }
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setProblem(failure.message)
    } finally { setBusy(false) }
  }

  if (!data) return <Pending error={error} />
  return <Panel title="Automatic territory rebalance" subtitle="Preview one or more proposed receiving technicians and review the store moves before applying them.">
    <form onSubmit={event => { event.preventDefault(); submit() }}>
      <div className="filterbar">
        <Select label="Source stores" value={mode} options={sourceModes} onChange={value => update(setMode, value)} />
        <label className="select-control">Maximum moves <input required min={1} max={60} type="number" value={count}
          onChange={event => update(setCount, event.target.value)} /></label>
        <label className="select-control">Distance limit in miles <input min={1} max={10000} type="number"
          value={distance} placeholder="No limit" onChange={event => update(setDistance, event.target.value)} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={initial}
          onChange={event => update(setInitial, event.target.checked)} /> Initial assignment</label>
      </div>
      {mode === sourceModes[1] && <TechnicianSelection legend="Source technicians" selected={sources}
        setSelected={values => update(setSources, values)}
        values={sourceTechnicians.map(row => ({ id: Number(row.value), name: row.label, disabled: targets.includes(Number(row.value)) }))} />}
      <TechnicianSelection legend="Receiving technicians" selected={targets} setSelected={values => update(setTargets, values)}
        values={data[layer].map(row => ({ ...row, disabled: selectedSource.includes(row.id) }))} />
      <Button type="submit" variant="primary" disabled={busy || !targets.length || (mode === sourceModes[1] && !sources.length)}>
        Preview territory rebalance
      </Button>
    </form>
    {problem && <p role="alert">{problem}</p>}
    {notice && <p role="status">{notice}</p>}
    {preview && (preview.rows.length ? <>
      <Panel title="Suggested store moves">
        <Grid id="store_id" rows={preview.rows} columns={{ store_number: 'Store', city: 'City', current_technician: 'Current technician',
          proposed_technician: 'Receiving technician', distance_from_target_home: 'Miles from base', reason: 'Reason', review_flag: 'Review' }}
          action={row => <input type="checkbox" aria-label={'Include store ' + row.store_number} checked={selected.includes(row.store_id)}
            onChange={event => { setSelected(event.target.checked ? [...selected, row.store_id] : selected.filter(id => id !== row.store_id)); setConfirm(false) }} />} />
        <Grid rows={preview.impact} columns={{ Technician: 'Technician', 'Before Stores': 'Before', 'After Stores': 'After all suggestions', Change: 'Change' }} />
        <Suspense fallback={<Pending />}><GeographicMap title="Proposed territory moves"
          stores={preview.rows.map(row => ({ ...row, id: row.store_id }))}
          selected={selected} onSelection={ids => { setSelected(ids); setConfirm(false) }}
          onStore={id => { setSelected(ids => ids.includes(id) ? ids.filter(value => value !== id) : [...ids, id]); setConfirm(false) }}
          describe={row => [row.current_technician + ' → ' + row.proposed_technician, row.reason]} /></Suspense>
        <label className="checkbox-row"><input type="checkbox" checked={confirm} onChange={event => setConfirm(event.target.checked)} />
          Confirm changing {selected.length} store assignments</label>
        <Button variant="primary" disabled={busy || !confirm || !selected.length} onClick={() => submit(true)}>Apply selected moves</Button>
      </Panel>
    </> : <p role="status">{preview.issue}</p>)}
  </Panel>
}
