import { useDraftGuard } from './draftGuard'
import React, { useState } from 'react'
import { Pending, post, useResource } from './live'
import { Button, Panel, SearchBox, Select } from './ui'

import { shade } from './assignmentLayer'

export default function BrandAreas({ path, revision, onExpired, onSaved, view, edit, colors }) {
  const used = new Set(Object.values(colors || {}))
  let next = 0
  while (used.has(shade(next))) next++
  const base = path + '/brand-team'
  const { data, error } = useResource(base + '?rev=' + revision, onExpired, true)
  const [search, setSearch] = useState('')
  const [form, setForm] = useState(null)
  const [notice, setNotice] = useState('')
  const [failure, setFailure] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirmation, setConfirmation] = useState('')
  const dirty = React.useRef(false)
  const [collapsed, setCollapsed] = useState(false)
  useDraftGuard(() => dirty.current || busy)
  const open = (action, team) => {
    if (action && action === form?.action && team?.id === form?.team?.id) {
      setCollapsed(value => !value)
      return
    }
    if (dirty.current && !window.confirm('Discard unsaved changes to this BET team area?')) return
    dirty.current = false
    setCollapsed(false)
    setFailure(''); setNotice(''); setConfirmation('')
    setForm(action ? { action, team } : null)
  }
  const { action, team } = form || {}
  async function save(event) {
    event.preventDefault()
    if (busy) return
    const values = Object.fromEntries(new FormData(event.currentTarget))
    const members = [values.first, values.second].filter(Boolean).map(Number)
    setFailure(''); setBusy(true)
    try {
      const result = await post(base + (team ? '/' + team.id : ''), {
        ...values, members, action, confirmation, version: team?.version,
      })
      dirty.current = false
      open(null); setNotice(result.message); onSaved()
    } catch (err) {
      if (err.status === 401) onExpired()
      else setFailure(err.message)
    } finally { setBusy(false) }
  }
  const rows = data?.rows.filter(row => [row.name, row.city, row.state].join(' ').toLowerCase().includes(search.trim().toLowerCase()))
  return <Panel title="Brand Enhancement teams" subtitle="Manage areas and their store assignments separately from PMT and Calibration."
    action={<Button variant="primary" disabled={busy} onClick={() => open('create')}
      aria-expanded={action === 'create' && !team && !collapsed}>
      {action === 'create' && !team && !collapsed ? '− Collapse team form' : 'Create team area'}</Button>}>
    {notice && <p role="status">{notice}</p>}
    {data ? <>
      <SearchBox value={search} onChange={setSearch} placeholder="Find a team or city…" />
      {!!data.inactive.length && <Select label="Reactivate an inactive BET team" disabled={busy}
        value={action === 'reactivate' ? String(team.id) : ''}
        options={[{ value: '', label: 'Choose inactive team' }, ...data.inactive.map(row => ({ value: String(row.id), label: row.name }))]}
        onChange={id => open(id ? 'reactivate' : null, data.inactive.find(row => String(row.id) === id))} />}
      {error && <Pending error={error} />}
      {form && team && <Button aria-expanded={!collapsed} disabled={busy} onClick={() => setCollapsed(!collapsed)}>
        {collapsed ? '+ Resume' : '− Collapse'} · {team.name}
      </Button>}
      {form && !collapsed && <h3>{action === 'rename' ? 'Rename or relocate' : action === 'reactivate' ?
        'Reactivate' : action === 'retire' ? 'Retire' : team ? 'Add boundary' : 'New team area'} {team?.name}</h3>}
      {form && <form hidden={collapsed} key={action + team?.id} onSubmit={save} onChange={() => {dirty.current=true}}>
        <fieldset disabled={busy}>
        {action === 'reactivate' && <p>Reactivating creates a new empty area. Previously cleared store assignments stay unassigned.</p>}
        {action === 'create' && !team && <p>If another service uses this name, the team name will include Brand Enhancement.</p>}
        {action === 'retire' ? <>
          <p role="alert">Retire {team.name} and its {team.areas.length} saved areas. This clears BET team and technician assignments on {team.active} active and {team.total - team.active} inactive stores. Schedule history stays intact.</p>
          <label className="select-control">Type DELETE to retire this team<input value={confirmation} onChange={event => setConfirmation(event.target.value)} /></label>
        </> : <div className="filterbar form-fields">
          <label className="select-control">Team name<input name="name" defaultValue={team?.name} maxLength={120} required /></label>
          <label className="select-control">Area city<input name="city" defaultValue={team?.city} maxLength={120} required /></label>
          <label className="select-control">Area state<input name="state" defaultValue={team?.state} maxLength={2} required /></label>
          {action !== 'rename' && <>
            {['first', 'second'].map((field, index) => <label className="select-control" key={field}>Technician {index + 1}
              <select name={field}><option value="">None</option>{data.technicians.map(t => <option key={t.value} value={t.value}>{t.label}</option>)}</select>
            </label>)}
            <label className="select-control">Starting address<input name="base" maxLength={255} /></label>
            <label className="select-control">Area color<input type="color" name="color" defaultValue={shade(next)} /></label>
          </>}
        </div>}
        {failure && <p role="alert">{failure}</p>}
        <div className="filterbar">
          <Button variant="primary" disabled={busy || (action === 'retire' && confirmation !== 'DELETE')} type="submit">
            {action === 'retire' ? 'Retire and clear BET assignments' : action === 'reactivate' ? 'Reactivate team area' : 'Save team area'}
          </Button>
          <Button type="button" disabled={busy} onClick={() => open(null)}>Cancel</Button>
        </div>
        </fieldset>
      </form>}
      <div className="table-wrap"><table><thead><tr>{['Team','Active stores','City','Areas','Actions'].map(title =>
        <th key={title} scope="col">{title}</th>)}</tr></thead><tbody>
        {rows.map(row => <tr key={row.id}><td><b>{row.name}</b></td><td>{row.active}</td>
          <td>{[row.city,row.state].filter(Boolean).join(', ') || 'Missing'}</td>
          <td>{row.areas.map(area => <Button key={area.id} onClick={() => edit(area.id)}>Edit boundary · {area.name}</Button>)}</td>
          <td><div className="filterbar">
            <Button onClick={() => view(row)}>View stores</Button>
            <a className="button" href={'/api/' + path + '/export?scope=team&layer=bet&recipient=' + row.id}>Store Excel</a>
            <Button disabled={busy} onClick={() => open('rename', row)}>Rename or relocate</Button>
            <Button disabled={busy} onClick={() => open('create', row)}>Add boundary</Button>
            <Button disabled={busy} onClick={() => open('retire', row)}>Retire team</Button>
          </div></td></tr>)}
      </tbody></table></div>
      {!rows.length && <p>No matching teams.</p>}
    </> : <Pending error={error} />}
  </Panel>
}
