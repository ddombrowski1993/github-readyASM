import React, { useState } from 'react'
import { Pending, post, useResource } from './live'
import { Button, Panel, Select } from './ui'

const fields = { city: 'City', state: 'State code', latitude: 'Latitude', longitude: 'Longitude', notes: 'Notes' }
const blank = { city: '', state: '', latitude: '', longitude: '', notes: '' }

export default function WorkspaceSettings({ workspace, onExpired }) {
  const path = 'workspaces/' + workspace + '/settings/anchors'
  const [search, setSearch] = useState({ city: '', state: '', source: '' })
  const [filters, setFilters] = useState(search)
  const [page, setPage] = useState(1)
  const [revision, setRevision] = useState(0)
  const [form, setForm] = useState(blank)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const params = new URLSearchParams({ q: filters.city, state: filters.state, source: filters.source, page, revision })
  const result = useResource(path + '?' + params, onExpired, true)
  const data = result.data

  async function change(action, payload) {
    setBusy(true)
    setNotice('')
    setError('')
    try {
      const response = await post(path + '/' + action, payload)
      if (action === 'lookup') {
        setForm(current => ({ ...current, latitude: String(response.latitude), longitude: String(response.longitude) }))
        setNotice('Anchor found' + (response.match_quality ? ' · ' + response.match_quality : '') + '.')
      } else {
        setNotice(response.message)
        setRevision(value => value + 1)
      }
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally {
      setBusy(false)
    }
  }
  return <>
    <Panel title="City anchors" subtitle="City and state centers support auto assignment and location lookup. Custom anchors take precedence.">
      <form className="filterbar" onSubmit={event => { event.preventDefault(); setFilters(search); setPage(1) }}>
        <label className="select-control">Search city<input value={search.city} maxLength={120} onChange={event => setSearch({ ...search, city: event.target.value })} /></label>
        <label className="select-control">Filter by state<input value={search.state} maxLength={2} onChange={event => setSearch({ ...search, state: event.target.value })} /></label>
        <Select label="Source" value={search.source} onChange={source => setSearch({ ...search, source })}
          options={[{ label: 'All sources', value: '' }, 'Custom', 'Built-in']} />
        <Button type="submit">Apply filters</Button>
      </form>
      {result.error || !data ? <Pending error={result.error} /> : <>
        <details><summary>Anchor counts by state</summary><div className="import-counts">
          {data.state_counts.map(row => <span key={row.state}><b>{row.count}</b>{row.state}</span>)}
        </div></details>
        <AnchorTable rows={data.rows} source />
        <div className="pagination"><span>{data.total} filtered of {data.active_count} active anchors</span><div>
          <Button disabled={page === 1} onClick={() => setPage(value => value - 1)}>Previous</Button>
          <span>Page {page}</span>
          <Button disabled={page * 25 >= data.total} onClick={() => setPage(value => value + 1)}>Next</Button>
        </div></div>
      </>}
    </Panel>
    <Panel title="Check or save a custom anchor">
      <form className="filterbar" onSubmit={event => {
        event.preventDefault()
        change(event.nativeEvent.submitter?.value === 'lookup' ? 'lookup' : 'save', form)
      }}>
        {Object.entries(fields).map(([key, label]) => <label className="select-control" key={key}>{label}
          <input value={form[key]} required={key !== 'notes'} maxLength={key === 'state' ? 2 : undefined}
            onChange={event => setForm({ ...form, [key]: event.target.value })} />
        </label>)}
        <Button type="submit" value="lookup" formNoValidate disabled={busy || !form.city.trim() || form.state.trim().length !== 2}>Check anchor</Button>
        <Button type="submit" variant="primary" disabled={busy}>Save custom anchor</Button>
      </form>
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{error}</p>}
    </Panel>
    {data && <Panel title="Custom anchor overrides">
      <AnchorTable rows={data.custom} onEdit={row => setForm(Object.fromEntries(Object.keys(fields).map(
        key => [key, String(row[key] ?? '')])))} onDeactivate={id => change('deactivate', { id })} busy={busy} />
    </Panel>}
  </>
}

function AnchorTable({ rows, source, onEdit, onDeactivate, busy }) {
  if (!rows.length) return <p className="empty">No matching anchors.</p>
  return <div className="table-wrap"><table><thead><tr>
    {['City', 'State', 'Latitude', 'Longitude', 'Notes', source ? 'Source' : 'Status'].map(label => <th key={label} scope="col">{label}</th>)}
    {onEdit && <th scope="col">Actions</th>}
  </tr></thead><tbody>{rows.map(row => <tr key={row.id ?? row.city + ':' + row.state}>
    <td><b>{row.city}</b></td><td>{row.state}</td><td>{row.latitude}</td><td>{row.longitude}</td>
    <td>{row.notes || '—'}</td><td>{source ? row.source : row.active ? 'Active' : 'Inactive'}</td>
    {onEdit && <td><Button onClick={() => onEdit(row)} disabled={busy}>Edit anchor</Button>
      {row.active && <Button onClick={() => onDeactivate(row.id)} disabled={busy}>Deactivate anchor</Button>}</td>}
  </tr>)}</tbody></table></div>
}
