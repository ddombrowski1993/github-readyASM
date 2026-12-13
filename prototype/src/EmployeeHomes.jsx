import React, { useEffect, useRef, useState } from 'react'
import { Pending, post, useResource } from './live'
import { Button, Panel, Progress, Select } from './ui'

export default function EmployeeHomes({ workspace, revision, onExpired, onSaved }) {
  const path = 'workspaces/' + workspace + '/employee-homes'
  const [refresh, setRefresh] = useState(0)
  const { data, error } = useResource(path + '?rev=' + revision + '-' + refresh, onExpired)
  const [selected, setSelected] = useState('')
  const [results, setResults] = useState([])
  const [count, setCount] = useState(0)
  const [confirm, setConfirm] = useState(false)
  const stop = useRef(false)
  const latitude = useRef(null)
  const [unprocessed, setUnprocessed] = useState(0)
  useEffect(() => () => { stop.current = true }, [])
  const rows = data?.rows || []
  const current = rows.find(row => String(row.id) === selected) || rows[0]
  const candidates = new Map(rows.map(row => [row.id, row]))
  const names = new Map()
  for (const row of rows) names.set(row.name, (names.get(row.name) || 0) + 1)
  function locate(row) {
    setConfirm(false)
    setSelected(String(row.id))
    requestAnimationFrame(() => latitude.current?.focus())
  }

  async function run(list, manual) {
    stop.current = false
    setConfirm(false)
    setResults([])
    setCount(list.length)
    setUnprocessed(0)
    let saved = 0
    let processed = 0
    try {
      for (const row of list) {
        if (stop.current) break
        processed++
        try {
          const outcome = await post(path + '/' + row.id, {
            version: row.version, method: manual ? 'manual' : 'lookup', ...manual,
          })
          if (outcome.saved) saved++
          setResults(previous => [...previous, { ...row, ...outcome }])
        } catch (failure) {
          if (failure.status === 401) return onExpired()
          setResults(previous => [...previous, { ...row, error: failure.message }])
          if (![400, 409].includes(failure.status)) break
        }
      }
    } finally {
      setCount(0)
      setUnprocessed(list.length - processed)
      if (saved) onSaved()
      else setRefresh(value => value + 1)
    }
  }

  return <Panel title="Missing home coordinates" subtitle="Active employees with a street address and missing latitude or longitude."
    action={<Button disabled={!!count} onClick={() => { setConfirm(false); setRefresh(value => value + 1) }}>Refresh list</Button>}>
    {!data ? <Pending error={error} /> : count ? <>
      <p role="status">Processed {results.length} of {count} addresses</p>
      <Progress value={Math.round(results.length / count * 100)} />
      <Button onClick={() => { stop.current = true }}>Stop after this address</Button>
    </> : !rows.length ? <p>No missing coordinates for active employees with addresses.</p> : <>
      <p>Address lookup uses US Census and OpenStreetMap services and may save approximate positions. Manual entry stays in this workspace.</p>
      <div className="filterbar">
        <Select label="Employee to locate" value={current.id} onChange={setSelected}
          options={rows.map(row => ({ value: row.id, label: names.get(row.name) > 1 ? row.name + ' · ' + row.address.filter(Boolean).join(', ') : row.name }))} />
        <span>{current.address.filter(Boolean).join(', ')}</span>
        <Button variant="primary" onClick={() => run([current])}>Find and save coordinates</Button>
      </div>
      <form key={current.version} className="filterbar" onSubmit={event => {
        event.preventDefault()
        run([current], Object.fromEntries(new FormData(event.currentTarget)))
      }}>
        <label className="select-control">Home latitude<input ref={latitude} type="number" name="latitude" required step="any" min="-90" max="90" defaultValue={current.latitude ?? ''} /></label>
        <label className="select-control">Home longitude<input type="number" name="longitude" required step="any" min="-180" max="180" defaultValue={current.longitude ?? ''} /></label>
        <Button type="submit">Save manual coordinates</Button>
      </form>
      <details open={confirm}><summary>Review all {rows.length} addresses</summary>
        <ul>{rows.map(row => <li key={row.id}><strong>{row.name}</strong> · {row.address.filter(Boolean).join(', ')}</li>)}</ul>
      </details>
      <div className="filterbar">{confirm ? <>
        <Button variant="primary" onClick={() => run(rows)}>Confirm lookup and save all</Button>
        <Button onClick={() => setConfirm(false)}>Cancel</Button>
      </> : <Button onClick={() => setConfirm(true)}>Find all missing coordinates</Button>}</div>
    </>}
    {!!results.length && <div role="status"><h3>{results.filter(row => row.saved).length} saved · {results.filter(row => !row.saved).length} unresolved</h3>
      {!!unprocessed && <p>{unprocessed} addresses were not attempted. Review the refreshed list before continuing.</p>}
      {results.map(row => <div key={row.id}>
        <p><strong>{row.name}</strong> · {row.saved
          ? row.quality + ' · ' + row.latitude + ', ' + row.longitude
          : row.error || 'No match. Correct the address or enter coordinates manually.'}</p>
        {!row.saved && <div className="filterbar">
          <span>{row.address.filter(Boolean).join(', ')}</span>
          {!count && candidates.has(row.id) && <Button onClick={() => locate(row)}>
            {candidates.get(row.id).version === row.version ? 'Enter coordinates for ' : 'Review changed address for '}{row.name}
          </Button>}
        </div>}
        {!!row.attempts?.length && <details><summary>{row.name} lookup details</summary>
          <ul>{row.attempts.map((attempt, index) => <li key={index}>{attempt.source} · {attempt.result}</li>)}</ul>
        </details>}
      </div>)}
    </div>}
  </Panel>
}
