import React, { useEffect, useState } from 'react'
import { Button, Panel } from './ui'
import { Pending, post } from './live'
import CalibrationSplit from './CalibrationSplit'

export default function TeamAutoAssign({ path, layer, group, onExpired, onSaved }) {
  const [teams, setTeams] = useState(null)
  const [included, setIncluded] = useState([])
  const [edit, setEdit] = useState(null)
  const [clear, setClear] = useState(null)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const [message, setMessage] = useState('')
  const endpoint = path + '/auto'
  useEffect(() => {
    let ignore = false
    post(endpoint, { layer, action: 'options' }).then(data => {
      if (!ignore) {
        setTeams(data.teams)
        setIncluded(data.teams.map(t => t.id))
      }
    }).catch(e => {
      if (!ignore) e.status === 401 ? onExpired() : setError(e.message)
    })
    return () => { ignore = true }
  }, [endpoint, layer, revision, onExpired])

  function saved(message) {
    setTeams(null)
    setClear(null)
    setText('')
    setEdit(null)
    setMessage(message)
    setRevision(n => n + 1)
    onSaved()
  }

  async function request(action, apply) {
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const result = await post(endpoint, { layer, action, apply, confirm: apply, signature: clear?.signature,
        text, team: edit?.id, version: edit?.version, city: edit?.city, state: edit?.state })
      if (!apply) {
        setText('')
        setClear(result)
      } else saved(action === 'anchor' ? 'Updated the team city.' : 'Cleared assignments for ' + result.updated + ' stores.')
    } catch (e) {
      setClear(null)
      if (e.status === 401) onExpired()
      setError(e.message)
    } finally { setBusy(false) }
  }

  return <>
    <Panel title={group + ' team anchors'} subtitle="Select teams to include. Each store goes to the nearest city, regardless of team size.">
      {message && <p role="status">{message}</p>}
      {error && <p role="alert">{error}</p>}
      {!teams && !error && <Pending />}
      {teams?.length === 0 && <p>No active teams are available for this service.</p>}
      {teams?.map(t => <div className="filterbar" key={t.id}>
        <label className="checkbox-row"><input type="checkbox" checked={included.includes(t.id)}
          disabled={busy || !!edit || !!clear} onChange={e => setIncluded(e.target.checked ? [...included, t.id] : included.filter(id => id !== t.id))} />
          {t.name}</label>
        <span>{t.city && t.state ? t.city + ', ' + t.state : 'City or state missing'}</span>
        <Button disabled={busy || !!clear} onClick={() => setEdit(t)}>Edit anchor for {t.name}</Button>
      </div>)}
      {edit && <div className="filterbar">
        <label>Area city<input maxLength={120} value={edit.city} onChange={e => setEdit({ ...edit, city: e.target.value })} /></label>
        <label>Area state<input maxLength={2} value={edit.state} onChange={e => setEdit({ ...edit, state: e.target.value.toUpperCase() })} /></label>
        <Button disabled={busy || !edit.city.trim() || edit.state.length !== 2} onClick={() => request('anchor', true)}>Save city for {edit.name}</Button>
        <Button disabled={busy} onClick={() => setEdit(null)}>Cancel</Button>
      </div>}
      {!edit && teams && <details>
        <summary>Clear all {group} assignments</summary>
        <p>This affects every store, including inactive stores, and deactivates all saved {group} areas. Team filters do not apply.</p>
        {!clear ? <Button disabled={busy} onClick={() => request('clear', false)}>Review affected records</Button> : <>
          <p>{clear.stores} assigned stores · {clear.areas} active areas</p>
          <div className="filterbar">
            <label>Type CLEAR to confirm<input value={text} onChange={e => setText(e.target.value)} /></label>
            <Button disabled={busy || text !== 'CLEAR'} onClick={() => request('clear', true)}>Clear {group} assignments</Button>
            <Button disabled={busy} onClick={() => setClear(null)}>Cancel</Button>
          </div>
        </>}
      </details>}
    </Panel>
    {teams && included.length > 0 && !clear && !edit && <CalibrationSplit key={included.join(',')} path={path}
      layer={layer} group={group} teams={included} onSaved={() => saved('Saved ' + group + ' auto assignments.')} onExpired={onExpired} />}
  </>
}
