import React, { lazy, Suspense, useState } from 'react'
import { Button, Panel, Select } from './ui'
import { Pending, post, useResource } from './live'
import { Grid, MapDownload, Pager } from './workflows'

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

// Project only checked moves, keeping technicians with identical names separate.
function impactFor(preview, included) {
  const impact = new Map()
  function adjust(id, name, change) {
    if (id == null) return
    const before = preview.counts[id] ?? 0
    const entry = impact.get(id) || { id, name, before, after: before, change: 0 }
    entry.after += change
    entry.change += change
    impact.set(id, entry)
  }
  for (const row of preview.rows) {
    if (!included.has(row.store_id)) continue
    adjust(row.current_employee_id, row.current_technician, -1)
    adjust(row.proposed_employee_id, row.proposed_technician, 1)
  }
  return [...impact.values()].sort((a, b) => a.name.localeCompare(b.name))
}

async function downloadMoves(path, payload) {
  const response = await fetch('/api/' + path + '/rebalance', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  })
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw Object.assign(new Error(body.error || 'Unable to download the preview.'), { status: response.status })
  }
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = payload.layer + '_store_change_' + payload.export + '.xlsx'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export default function TerritoryRebalance({ path, layer, revision, sourceTechnicians, stores, technicianColor, bases, onExpired, onSaved }) {
  const { data, error } = useResource(path + '?roster=' + layer + '&staffing=1&rev=' + revision, onExpired)
  const [spread, setSpread] = useState(false)
  const [mode, setMode] = useState(sourceModes[0])
  const [targets, setTargets] = useState([])
  const [sources, setSources] = useState([])
  const [count, setCount] = useState(20)
  const [page, setPage] = useState(1)
  const [distance, setDistance] = useState('')
  const [initial, setInitial] = useState(false)
  const [refresh, setRefresh] = useState(false)
  const [savedWorkbook, setSavedWorkbook] = useState('')
  const [preview, setPreview] = useState(null)
  const [selected, setSelected] = useState([])
  const [overrides, setOverrides] = useState([])
  const [marked, setMarked] = useState([])
  const [groups, setGroups] = useState([])
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [notice, setNotice] = useState('')
  const selectedSource = mode === sourceModes[1] ? sources : []

  function update(setter, value) {
    setter(value)
    resetDrawing()
    setProblem('')
    setPreview(null)
    setConfirm(false)
    setNotice('')
  }

  const included = new Set(selected)
  const moves = new Map(preview?.rows.map(row => [row.store_id, row]))
  const byId = new Map(stores.map(store => [store.id, store]))
  const pending = groups.length > 0 || marked.length > 0
  const valid = selected.length > 0
  const current = store => store[layer] || store[layer + '_team'] || 'Unassigned'
  const color = row => included.has(row.id) ? '#00a86b' : moves.has(row.id) ? '#ff7a00' : technicianColor(row[layer + '_id'])
  const label = row => included.has(row.id) ? 'Included' : moves.has(row.id) ? 'Excluded' : 'Current · ' + current(row)
  const affected = new Set(preview?.rows.flatMap(row => [row.proposed_employee_id, row.current_employee_id]))
  const involvedBases = bases.filter(base => affected.has(base.id))
  const details = row => {
    const move = moves.get(row.id)
    return [row.address, [row.city, row.state].filter(Boolean).join(', '), 'Current · ' + current(row),
      move && 'Proposed · ' + move.proposed_technician, label(row),
      Number.isFinite(move?.distance_from_target_home) && move.distance_from_target_home + ' miles from target',
      move?.reason, move?.review_flag]
  }

  function select(ids) {
    setSelected(ids)
    setConfirm(false)
    setNotice('')
  }

  function resetDrawing() {
    setMarked([])
    setGroups([])
  }

  function editGroups(next) {
    setGroups(next)
    setConfirm(false)
  }

  function revise(choices) {
    const changes = new Map(overrides.map(item => [item.id, item.target]))
    const next = new Set(selected)
    for (const { ids, target } of choices) {
      for (const id of ids) {
        if (!target || byId.get(id)?.[layer + '_id'] === Number(target)) {
          next.delete(id)
        } else {
          changes.set(id, Number(target))
          next.add(id)
        }
      }
    }
    const edits = [...changes].map(([id, target]) => ({ id, target }))
    submit('edit', edits, next)
  }

  async function submit(action = 'preview', edits = [], next = null) {
    setBusy(true); setProblem(''); setNotice('')
    try {
      const payload = {
        layer, targets, sources: selectedSource, source_mode: mode, count: Number(count),
        distance: distance ? Number(distance) : null, initial, refresh, spread,
      }
      if (action === 'apply' || action === 'all' || action === 'selected') {
        Object.assign(payload, { overrides, selected, signature: preview.signature })
        if (action !== 'apply') {
          await downloadMoves(path, { ...payload, export: action })
          setNotice('Excel preview downloaded.')
          return
        }
        const result = await post(path + '/rebalance', { ...payload, apply: true, confirm, workbook: true })
        setSavedWorkbook(result.workbook)
        setPreview(null)
        setConfirm(false)
        setNotice(result.changes.length + ' store assignments updated.' +
          (refresh ? ' Refreshed ' + result.areas + ' technician areas.' : ''))
        onSaved()
      } else {
        const result = await post(path + '/rebalance', { ...payload, overrides: edits })
        setPreview(result)
        setPage(1)
        setOverrides(edits)
        select(result.rows.filter(row => !next || next.has(row.store_id)).map(row => row.store_id))
        if (next) setNotice('Updated preview. Review the selected moves before saving.')
      }
      resetDrawing()
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setProblem(failure.message)
    } finally { setBusy(false) }
  }

  if (!data) return <Pending error={error} />
  const eligible = new Set(data[layer].map(row => row.id))
  const empty = data.staff.filter(row => !row.assigned_stores && eligible.has(row.employee_id))
  const overloaded = data.staff.filter(row => row.assigned_stores > data.average &&
    sourceTechnicians.some(option => Number(option.value) === row.employee_id))
  const receiving = data.staff.filter(row => row.assigned_stores < data.average && eligible.has(row.employee_id))
  function suggest(isInitial) {
    update(setMode, isInitial ? sourceModes[0] : sourceModes[1])
    setSpread(true)
    setInitial(isInitial)
    setSources(isInitial ? [] : overloaded.map(row => row.employee_id))
    setTargets((receiving.length ? receiving : empty).map(row => row.employee_id))
  }
  return <Panel title="Automatic territory rebalance" subtitle="Preview one or more proposed receiving technicians and review the store moves before applying them.">
    <fieldset className="rebalance-plan" disabled={busy}>
    <p>{data.average} stores on average · {overloaded.length} above average · {empty.length} active technicians without stores</p>
    {!!empty.length && <details><summary>Technicians without stores</summary>
      <Grid id="employee_id" rows={empty} columns={{ technician: 'Technician', home_city: 'Home city', home_state: 'Home state',
        base_city: 'Base city', base_state: 'Base state', home_latitude: 'Home latitude', home_longitude: 'Home longitude' }} />
    </details>}
    <div className="filterbar">
      <Button onClick={() => suggest(true)}>Suggest initial recipients</Button>
      <Button onClick={() => suggest(false)}>Suggest realignment teams</Button>
    </div>
    <form onSubmit={event => { event.preventDefault(); submit() }}>
      <div className="filterbar">
        <Select label="Source stores" value={mode} options={sourceModes} onChange={value => {
          update(setMode, value); setSources(sources.filter(id => !targets.includes(id)))
        }} />
        <Select label="Rebalance result" value={spread ? 'spread' : 'automatic'} onChange={value => update(setSpread, value === 'spread')}
          options={[{ value: 'automatic', label: 'Single recipient or spread when multiple' },
            { value: 'spread', label: 'Spread across nearby technicians' }]} />
        <label className="select-control">Maximum moves <input required min={1} type="number" value={count}
          onChange={event => update(setCount, event.target.value)} /></label>
        <label className="select-control">Distance limit in miles <input min={1} max={10000} type="number"
          list="rebalance-miles" value={distance} placeholder="No limit" onChange={event => update(setDistance, event.target.value)} /></label>
        <datalist id="rebalance-miles">{[25, 50, 75].map(miles => <option key={miles} value={miles} />)}</datalist>
        <label className="checkbox-row"><input type="checkbox" checked={initial}
          onChange={event => update(setInitial, event.target.checked)} /> Initial assignment</label>
        <label className="checkbox-row"><input type="checkbox" checked={refresh}
          onChange={event => update(setRefresh, event.target.checked)} /> Rebuild all active {layer === 'pmt' ? 'PMT' : 'Calibration'} technician boundaries when saving</label>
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
    {preview && <Button onClick={() => update(setPreview, null)}>Cancel preview</Button>}
    {savedWorkbook && <Button onClick={() => {
      const link = document.createElement('a')
      const bytes = Uint8Array.from(atob(savedWorkbook), c => c.charCodeAt(0))
      const url = URL.createObjectURL(new Blob([bytes], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' }))
      link.href = url
      link.download = layer + '_saved_store_changes.xlsx'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    }}>Download last saved changes</Button>}
    {preview && (preview.rows.length ? <>
      <Panel title="Suggested store moves">
        <div className="filterbar">
          <strong aria-live="polite">{selected.length} of {preview.rows.length} moves selected</strong>
          <Button onClick={() => select([...moves.keys()])}>Include all</Button>
          <Button onClick={() => select([])}>Exclude all</Button>
          <Button disabled={pending} onClick={() => submit('all')}>Full preview Excel</Button>
          <Button disabled={pending || !selected.length} onClick={() => submit('selected')}>Selected moves Excel</Button>
          <MapDownload title={(layer === 'pmt' ? 'PMT' : 'Calibration') + ' rebalance preview'}
            filename={layer + '_rebalance_preview_map.html'} stores={stores} bases={involvedBases} disabled={pending}
            selected={selected} color={color} label={label} details={details}>Download rebalance map</MapDownload>
        </div>
        <Grid id="store_id" rows={preview.rows.slice((page - 1) * 50, page * 50)} columns={{ store_number: 'Store', city: 'City', current_technician: 'Current technician',
          distance_from_current_home: 'Current miles', distance_from_target_home: 'New miles', distance_improvement: 'Miles saved',
          reason: 'Reason', review_flag: 'Review' }}
          action={row => <div className="filterbar">
            <label className="checkbox-row"><input type="checkbox" aria-label={'Include store ' + row.store_number}
              checked={included.has(row.store_id)} onChange={event => select(event.target.checked
                ? [...selected, row.store_id] : selected.filter(id => id !== row.store_id))} />Include</label>
            <Select label={'Recipient for ' + row.store_number} disabled={pending} value={row.proposed_employee_id}
              options={data[layer].filter(item => item.id !== row.current_employee_id).map(item => ({ value: item.id, label: item.name }))}
              onChange={target => revise([{ ids: [row.store_id], target }])} />
          </div>} />
        {preview.rows.length > 50 && <Pager page={page} setPage={setPage} total={preview.rows.length} size={50} allowJump />}
        {selected.length > 0 && <Grid id="id" rows={impactFor(preview, included)}
          columns={{ name: 'Technician', before: 'Before', after: 'After selected moves', change: 'Change' }} />}
        <p className="thresholds">Green marks selected moves. Orange marks exclusions. Other colors show current territories.
          Draw areas or select individual markers to add or adjust stores. Manual choices can exceed the automatic distance and source limits.</p>
        <Suspense fallback={<Pending />}><GeographicMap title="Proposed territory moves"
          stores={stores} selected={marked}
          onSelection={ids => {
            if (busy) return
            if (!ids.length) { setProblem('No mapped field-service stores in that area.'); return }
            setProblem('')
            editGroups([...groups, { ids, target: '' }])
          }}
          onStore={id => {
            if (busy) return
            setMarked(ids => ids.includes(id) ? ids.filter(value => value !== id) : [...ids, id])
            setConfirm(false)
          }}
          colorFor={color} describe={details} bases={involvedBases} /></Suspense>
        {marked.length > 0 && <Button onClick={() => {
          editGroups([...groups, { ids: marked, target: '' }])
          setMarked([])
        }}>Review {marked.length} marked stores</Button>}
        {groups.map((group, index) => <div key={index}>
          <div className="filterbar">
            <Select label={'Area ' + (index + 1) + ' · ' + group.ids.length + ' stores'} value={group.target}
              options={[{ value: '', label: 'Keep current technician' }, ...data[layer].map(item => ({ value: item.id, label: item.name }))]}
              onChange={target => editGroups(groups.map((entry, i) => i === index ? { ...entry, target } : entry))} />
            <Button onClick={() => editGroups(groups.filter((_, i) => i !== index))}>Remove area {index + 1}</Button>
          </div>
          <Grid id="id" rows={group.ids.map(id => byId.get(id)).filter(Boolean).map(store => ({ ...store,
            original: current(store), proposal: included.has(store.id) ? moves.get(store.id).proposed_technician : 'Keep current' }))}
            columns={{ store_number: 'Store', city: 'City', original: 'Current technician', proposal: 'Before area edits' }} />
        </div>)}
        {pending && <div className="filterbar">
          <p>Later areas take precedence where they overlap.</p>
          <Button variant="primary" disabled={!!marked.length} onClick={() => revise(groups)}>Update move preview</Button>
          <Button onClick={resetDrawing}>Discard area edits</Button>
        </div>}
        {refresh && <p role="alert">Saving will replace existing technician boundaries for this service with polygons based on active assigned stores.</p>}
        <label className="checkbox-row"><input type="checkbox" disabled={pending || !valid} checked={confirm} onChange={event => setConfirm(event.target.checked)} />
          Confirm changing {selected.length} store assignments</label>
        <Button variant="primary" disabled={busy || pending || !confirm || !valid} onClick={() => submit('apply')}>Apply selected moves</Button>
      </Panel>
    </> : <p role="status">{preview.issue}</p>)}
    </fieldset>
  </Panel>
}
