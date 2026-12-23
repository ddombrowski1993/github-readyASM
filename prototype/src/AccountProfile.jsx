import {useDraftGuard} from './draftGuard'
import React, { useState } from 'react'
import { Pending, post, useResource } from './live'
import { Button, Panel } from './ui'

const groups = {
  'Employee information': { first_name: 'First name', last_name: 'Last name', position_title: 'Position / job title', s_number: 'S Number' },
  'Home base': { street_address: 'Street address', city: 'City', state: 'State', zip_code: 'ZIP code' },
}

export default function AccountProfile({ own, workspace, name, onExpired, onSaved }) {
  const dirty = React.useRef(false)
  useDraftGuard(()=>dirty.current)
  const [folded, fold] = useState(false)
  const path = 'workspaces/' + workspace + '/profile'
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [failure, setFailure] = useState('')
  const { data, error } = useResource(path + '?rev=' + revision, onExpired)
  async function save(event) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setFailure('')
    setNotice('')
    try {
      const result = await post(path, Object.fromEntries(new FormData(event.currentTarget)))
      dirty.current=false
      setNotice(result.message)
      setRevision(value => value + 1)
      await onSaved()
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setFailure(failure.message)
    } finally {
      setBusy(false)
    }
  }
  const missing = data && Object.values(groups).flatMap(fields => Object.entries(fields)
    .filter(([key]) => !data[key]?.trim()).map(([, label]) => label))
  return <Panel title={own ? 'My profile' : 'Workspace profile'} action={<Button aria-expanded={!folded} disabled={busy} onClick={()=>fold(!folded)}>
    {folded?'+ Show profile form':'− Collapse profile form'}</Button>} subtitle={name ? 'Editing account for ' + name + (own ? '' : ' · For your profile, choose Account menu → My own profile.') : undefined}>
    {!!missing?.length && <p className="thresholds">Complete the missing profile fields so managers can identify this account. Missing fields include {missing.join(', ')}.</p>}
    {notice && <p role="status">{notice}</p>}
    {failure && <p role="alert">{failure}</p>}
    {!data ? <Pending error={error} /> : <form key={revision} hidden={folded} onChangeCapture={()=>{dirty.current=true;setNotice('')}} onSubmit={save}>
      <fieldset disabled={busy} className="team-fields">
      <ProfileFields data={data} />
      <h3>Login information</h3>
      <p>Profile changes preserve the username, email, password and role.</p>
      <div className="filterbar">
        <label className="select-control">Email<input value={data.email || ''} readOnly /></label>
        <label className="select-control">Username<input value={data.username || ''} readOnly /></label>
      </div>
      <div className="filterbar">
        <Button variant="primary" type="submit" disabled={busy}>Save profile</Button>
        <Button type="button" onClick={e=>{
          if (dirty.current && !window.confirm('Discard unsaved changes to this profile?')) return
          e.currentTarget.form.reset()
          dirty.current=false
          setFailure('')
          fold(true)
        }}>Cancel profile changes</Button>
      </div>
      </fieldset>
    </form>}
  </Panel>
}

export function ProfileFields({ data }) {
  return (Object.entries(groups).map(([heading, fields]) => <section key={heading}>
        <h3>{heading}</h3>
        <div className="inline-edit">{Object.entries(fields).map(([key, label]) => <label className="select-control" key={key}>
          {label}<input name={key} defaultValue={data[key] || ''} maxLength={key === 'state' ? 2 : undefined} required />
        </label>)}</div>
      </section>))
}
