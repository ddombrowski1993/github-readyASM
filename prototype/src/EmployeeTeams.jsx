import {useDraftGuard} from './draftGuard'
import React, { useState } from 'react'
import { api, Pending, useResource } from './live'
import { Button, focusTask, Panel, SavedNotice, SearchBox, Select } from './ui'

export default function EmployeeTeams({ initialTeamId, initialQuery, workspace, onExpired, calibration = false, employeeRevision = 0 }) {
  const path = 'workspaces/' + workspace + '/employee-teams'
  const [revision, setRevision] = useState(0)
  const [search, setSearch] = useState(initialQuery||'')
  const [editing, setEditing] = useState(null)
  const [folded, collapse] = useState(false)
  const editor = React.useRef(null)
  React.useEffect(()=>{
    if (editing && !folded) focusTask(editor.current)
  },[editing,folded])
  const dirty = React.useRef(false)
  const [saving, savingTeam] = useState(false)
  useDraftGuard(()=>dirty.current)
  function open(next) {
    if (saving) return
    if (next && editing && next.id===editing.id) { collapse(!folded); return }
    if (dirty.current && !window.confirm('Discard unsaved changes to this team?')) return
    dirty.current=false
    collapse(false)
    setEditing(next)
    setNotice('')
  }
  const { data, error } = useResource(path + '?rev=' + revision + '&employees=' + employeeRevision + '&calibration=' + Number(calibration), onExpired, true)
  const people = React.useMemo(()=>[...(data?.people || [])].sort((a,b)=>a.name.localeCompare(b.name)),[data])
  const names = new Map(people.map(p=>[p.id,p.name]))
  const requested = React.useRef(initialTeamId)
  React.useEffect(()=>{
    if (!requested.current || !data) return
    const team = data.rows.find(row=>row.id===requested.current)
    requested.current = null
    if (team && !editing && !dirty.current) setEditing(team)
  },[data,editing])
  const [notice, setNotice] = useState('')
  const visible = data?.rows.filter(row => (!calibration || row.team_type === 'Calibration') && [row.team_name, row.team_type, row.city, row.state,...(row.members||[]).map(id=>names.get(id))]
    .some(value => value?.toLowerCase().includes(search.trim().toLowerCase())))
  return <>
    <Panel title={calibration ? 'Calibration teams' : 'Teams'} action={<div className="filterbar">
      <Button variant="primary" disabled={saving} aria-expanded={!!editing && !editing.id && !folded} onClick={()=>open({})}>
        {editing && !editing.id && !folded ? '− Collapse team form' : '+ Add team'}</Button>
      {editing?.id && <Button disabled={saving} aria-expanded={!folded} onClick={()=>collapse(!folded)}>
        {folded?'+ Resume':'− Collapse'} edit · {editing.team_name}</Button>}
    </div>}>
      {notice && <SavedNotice>{notice}</SavedNotice>}
      {!calibration && <p>Pair at least two active employees to create a team. Individual technicians stay on the Employee list.</p>}
      <SearchBox value={search} onChange={setSearch} placeholder="Search teams…" />
      {error || !data ? <Pending error={error} /> : <div className="table-wrap"><table>
        <thead><tr>{['Name',...calibration?[]:['Members'], 'Type', 'City', 'State', 'Status', 'Notes', 'Actions'].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{visible.map(row => <tr key={row.id}>
          <td><b>{row.team_name}</b></td>{!calibration && <td>{row.members.map(id=>names.get(id)).join(', ') || 'No active members'}</td>}<td>{row.team_type || '—'}</td><td>{row.city || '—'}</td><td>{row.state || '—'}</td>
          <td>{!calibration && row.members.length < 2
            ? <span className="badge">Needs a partner</span>
            : <span className={'badge ' + (row.active ? 'mint' : 'gray')}>{row.active ? 'Active' : 'Inactive'}</span>}</td>
          <td>{row.notes || '—'}</td><td><Button disabled={saving} onClick={()=>open(row)}>Edit team</Button></td>
        </tr>)}</tbody>
      </table>{!visible.length && <p className="empty">{!data.rows.length && !calibration ? 'No teams yet. Choose Add team to get started.' : 'No matching teams.'}</p>}</div>}
    </Panel>
    {data && editing && <div ref={editor} hidden={folded} onChangeCapture={()=>{dirty.current=true}}>
      <TeamForm busy={saving} setBusy={savingTeam} key={editing.id ?? 'new'} row={editing} calibration={calibration} types={calibration ? ['Calibration'] : data.types} path={path}
      people={people} directory={data.rows} rosterVersion={data.roster_version}
      onExpired={onExpired} onClose={() => open(null)} onSaved={() => {
        dirty.current=false
        setEditing(null)
        if (calibration) { setNotice('Calibration team and area saved.'); setSearch('') }
        else { setNotice('Team and members saved.'); setSearch('') }
        setRevision(value => value + 1)
      }} /></div>}
  </>
}

function TeamForm({ busy, setBusy, row, types, path, onExpired, onClose, onSaved, calibration, people, directory, rosterVersion }) {
  const [type, setType] = useState(row.team_type ?? types[0])
  const [members, setMembers] = useState(row.members || [])
  const [query, setQuery] = useState('')
  const taken = new Map(directory.filter(t=>t.id!==row.id).map(t=>[t.id,t.team_name]))
  const selected = people.filter(p=>members.includes(p.id))
  const [error, setError] = useState('')
  async function save(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const fields = Object.fromEntries(new FormData(event.currentTarget))
      await api(row.id ? path + '/' + row.id : path, {
        method: row.id ? 'PATCH' : 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...fields, team_type: type, version: row.updated_at,
          members:selected.map(p=>p.id), roster_version:rosterVersion,
          calibration_area: calibration, reactivate: fields.reactivate === 'on' }),
      })
      onSaved()
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally {
      setBusy(false)
    }
  }
  return <Panel title={row.id ? 'Edit team · '+row.team_name : 'New team'} action={<Button disabled={busy} onClick={onClose}>Close team form</Button>}>
    <form onSubmit={save}><fieldset className="team-fields" disabled={busy}>
      <div className="inline-edit">
        <label className="select-control">Team name<input name="team_name" defaultValue={row.team_name || ''} maxLength={120} required /></label>
        {!calibration && <Select label="Team type" value={type} onChange={setType} options={[...new Set([...types, type])]} />}
        <label className="select-control">City<input name="city" defaultValue={row.city || ''} maxLength={120} required={calibration} /></label>
        <label className="select-control">State<input name="state" defaultValue={row.state || ''} maxLength={calibration ? 2 : 20}
          required={calibration} pattern={calibration ? '[A-Za-z]{2}' : undefined} /></label>
        {calibration && row.id && !row.active && <label className="checkbox-row">
          <input type="checkbox" name="reactivate" required />Reactivate this Calibration team</label>}
        <label className="select-control">Team notes<textarea name="notes" defaultValue={row.notes || ''} maxLength={8000} /></label>
      </div>
      {!calibration && <fieldset>
        <legend>Team members · {selected.length} selected</legend>
        <p role="status">{selected.length ? selected.map(p=>p.name).join(', ') : 'Choose two or more active employees.'}
          {selected.length===1 && ' · Select at least one more active employee to save.'}</p>
        <SearchBox value={query} onChange={setQuery} placeholder="Find a team member…" />
        <div style={{maxHeight:260,overflowY:'auto'}}>
          {people.filter(p=>[p.name,p.role,p.number].join(' ').toLowerCase().includes(query.trim().toLowerCase())).map(p=>
            <label className="checkbox-row" key={p.id}>
              <input type="checkbox" checked={members.includes(p.id)} disabled={taken.has(p.team_id)}
                onChange={e=>setMembers(e.target.checked?[...members,p.id]:members.filter(id=>id!==p.id))}/>
              {[p.name,p.role,p.number,taken.get(p.team_id)].filter(Boolean).join(' · ')}
            </label>)}
        </div>
        {people.length<2 && <p>Add at least two active employees on the Employee list first.</p>}
        {selected.some(p=>p.team_id && p.team_id!==row.id) && <p role="status">Saving replaces the selected employees’ previous team links. Store assignments and published schedules stay in place.</p>}
      </fieldset>}
      <div className="inline-edit">
        <Button type="submit" variant="primary" disabled={busy || (!calibration && selected.length<2)}>{busy?'Saving…':'Save team'}</Button>
        <Button type="button" onClick={onClose}>Cancel team changes</Button>
      </div>
      {error && <p role="alert">{error}</p>}
    </fieldset></form>
  </Panel>
}
