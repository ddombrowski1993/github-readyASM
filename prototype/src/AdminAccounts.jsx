import {SectionHint} from './ContextHelp'
import {useDraftGuard} from './draftGuard'
import { ProfileFields } from './AccountProfile'
import React, { useState } from 'react'
import { Pending, post, useResource } from './live'
import { Button, focusTask, Panel, SavedNotice, SearchBox, Select } from './ui'
import { Grid, Pager } from './workflows'

const name = row => [row.first_name, row.last_name].filter(Boolean).join(' ') || row.username

export default function AdminAccounts({ onExpired, onSaved }) {
  const [revision, setRevision] = useState(0)
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState(null)
  const [folded, fold] = useState(false)
  const [busy, setBusy] = useState(false)
  const drafts = React.useRef(new Set())
  useDraftGuard(()=>drafts.current.size>0)
  function choose(next) {
    if (busy) return false
    if (next && next===selected) { fold(!folded); return }
    if (drafts.current.size && !window.confirm('Discard unsaved changes for this account?')) return false
    drafts.current.clear()
    setSelected(next)
    setMessage('')
    fold(false)
  }
  function hide() {
    // A destructive confirmation by itself should never survive a target change.
    if (drafts.current.size || busy) fold(true)
    else setSelected(null)
  }
  const [view, setView] = useState('Access')
  const [page, setPage] = useState(1)
  const [message, setMessage] = useState('')
  const { data, error } = useResource('admin/accounts?rev=' + revision, onExpired)
  const managers = new Map(data?.map(row => [row.id, row]))
  const visible = (data || []).filter(row => view !== 'Manager assignments' || row.manager_user_id)
    .map(row => ({ ...row, name: name(row), manager: managers.get(row.manager_user_id)?.email,
      status: row.active ? 'Active' : 'Inactive', created: row.created_at?.slice(0, 19),
      updated: row.updated_at?.slice(0, 19), login: row.last_login?.slice(0, 19) }))
    .filter(row => String(row.id) === query.trim() || [row.name, row.email, row.username, row.account_slug, row.account_role, row.manager, row.s_number, row.city,
      row.state, row.street_address, row.zip_code, row.position_title, row.status]
      .some(value => value?.toLowerCase().includes(query.trim().toLowerCase())))
  const current = Math.min(page, Math.max(1, Math.ceil(visible.length / 25)))
  const rows = visible.slice((current - 1) * 25, current * 25)
  const row = data?.find(account => account.id === selected)
  const controls = React.useRef(null)
  React.useEffect(()=>{
    if (row && !folded) focusTask(controls.current)
  },[row?.id,folded])
  const identity = account => <div className="account-identity">
    <div><b>{account.name}</b><small>{account.email}</small></div>
    <Button disabled={busy} onClick={() => choose(account.id)}>Manage account</Button>
  </div>
  return <>
    <Panel id="accounts" title="Account access" subtitle="Choose Manage account to update one person’s role, manager, password or sign-in access."
      action={<SearchBox value={query} onChange={value => { hide(); setQuery(value); setPage(1) }} placeholder="Find an account…" />}>
      <div className="help-actions" role="group" aria-label="Account views">{['Access', 'Account details', 'Manager assignments'].map(tab =>
        <Button key={tab} aria-pressed={view === tab} variant={view === tab ? 'primary' : 'secondary'}
          onClick={() => { hide(); setView(tab); setPage(1) }}>{tab}</Button>)}
        <Button onClick={()=>focusTask(document.getElementById('diagnostics'))}>Storage and diagnostics</Button></div>
      {error || !data ? <Pending error={error} /> : view !== 'Access' ?
        <Grid id="id" rows={rows.map(account=>({...account,identity:identity(account)}))} columns={{ identity: 'Name and email', account_role: 'Role',
          manager: 'Manager email', position_title: 'Position', s_number: 'S number', city: 'City', state: 'State', zip_code: 'ZIP',
          ...(view === 'Account details' ? { id: 'Account ID', account_slug: 'Workspace', street_address: 'Street address', username: 'Username', status: 'Status',
            created: 'Created', login: 'Last sign-in', updated: 'Last updated' } : {}) }} /> : <div className="table-wrap"><table>
        <thead><tr>{['Name and email', 'Username', 'Role', 'Status', 'Manager', 'Last sign-in'].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{rows.map(account => {
          const manager = managers.get(account.manager_user_id)
          return <tr key={account.id}>
            <td>{identity(account)}</td><td>{account.username}</td><td>{account.account_role}</td>
            <td><span className={'badge ' + (account.active ? 'mint' : 'gray')}>{account.active ? 'Active' : 'Inactive'}</span></td>
            <td>{manager ? name(manager) : '—'}</td><td>{account.last_login?.slice(0, 10) || '—'}</td>
          </tr>
        })}</tbody>
      </table>{!visible.length && <p className="empty">No matching accounts.</p>}</div>}
      {visible.length > 25 && <Pager page={current} total={visible.length} setPage={value => { hide(); setPage(value) }} allowJump />}
    </Panel>
    {message && <SavedNotice key={revision}>{message}</SavedNotice>}
    {row && <div ref={controls}><Button disabled={busy} aria-expanded={!folded} onClick={()=>fold(!folded)}>
      {folded?'+ Resume':'− Collapse'} account controls · {name(row)} · {row.email}
    </Button></div>}
    {row && <div hidden={folded}><AccountActions busy={busy} setBusy={setBusy} drafts={drafts} folded={folded} key={row.id + ':' + row.updated_at} row={row} accounts={data} onExpired={onExpired}
      onClose={() => { if (choose(null)!==false) focusTask(document.getElementById('accounts')) }} onSaved={async message => {
        drafts.current.clear()
        setMessage(message)
        setRevision(value => value + 1)
        await onSaved()
      }} /></div>}
    <AccountDiagnostics onExpired={onExpired} revision={revision} />
  </>
}

function AccountDiagnostics({ onExpired, revision }) {
  const [value, setValue] = useState('')
  const [lookup, setLookup] = useState('')
  const { data, error } = useResource('admin/account-diagnostics?rev=' + revision, onExpired)
  const result = useResource(lookup ? 'admin/account-diagnostics?' + new URLSearchParams({ q: lookup, rev: revision }) : null, onExpired)
  return <Panel id="diagnostics" title="Account storage and diagnostics">
    {!data ? <Pending error={error} /> : <div className="import-counts">
      <span><b>{data.accounts}</b>Login accounts</span><span><b>{data.workspaces}</b>Initialized workspaces</span>
      <span><b>{data.storage}</b>Workspace storage</span><span><b>{data.environment}</b>Environment</span>
      <span><b>{data.hosted ? 'Yes' : 'No'}</b>Hosted runtime</span>
      <span><b>{data.signed_in_as}</b>{data.email} · {data.role}</span>
    </div>}
    <details><summary>Storage paths</summary>
      <p>Login accounts use the hosted PostgreSQL database. Workspace data lives in separate PostgreSQL account schemas.</p>
    </details>
    <details><summary>Login account lookup</summary>
      <form className="filterbar" onSubmit={event => { event.preventDefault(); setLookup(value.trim()) }}>
        <label className="select-control">Username or email<input value={value} maxLength={120} onChange={event => setValue(event.target.value)} /></label>
        <Button type="submit" disabled={!value.trim()}>Check login account</Button>
      </form>
      {lookup && (!result.data ? <Pending error={result.error} /> : <>
        <p>Normalized search <b>{result.data.normalized_search}</b> · {result.data.user_count} accounts checked</p>
        {result.data.matches.length ? <div className="table-wrap"><table><thead><tr>
          {['Username', 'Email', 'Role', 'Status', 'Recovery set', 'Last sign-in', 'Account ID', 'Manager ID',
            'Normalized username', 'Normalized email', 'Created'].map(label => <th key={label} scope="col">{label}</th>)}
        </tr></thead><tbody>{result.data.matches.map(row => <tr key={row.id}>
          <td>{row.username}</td><td>{row.email}</td><td>{row.account_role}</td><td>{row.active ? 'Active' : 'Inactive'}</td>
          <td>{row.secret_question_set ? 'Yes' : 'No'}</td><td>{row.last_login?.slice(0, 19) || '—'}</td>
          <td>{row.id}</td><td>{row.manager_user_id ?? '—'}</td><td>{row.normalized_username}</td>
          <td>{row.normalized_email}</td><td>{row.created_at?.slice(0, 19) || '—'}</td>
        </tr>)}</tbody></table></div> : <p>No matching login account.</p>}
      </>)}
    </details>
  </Panel>
}

function AccountActions({ busy, setBusy, drafts, folded, row, accounts, onExpired, onClose, onSaved }) {
  const [role, setRole] = useState(row.account_role)
  const [manager, setManager] = useState(String(row.manager_user_id || ''))
  const [assignment, setAssignment] = useState('')
  const [confirm, setConfirm] = useState('')
  React.useEffect(()=>{if(folded) setConfirm('')},[folded])
  const [error, setError] = useState('')
  const managers = accounts.filter(account => account.active && account.id !== row.id &&
    ['Admin', 'Manager'].includes(account.account_role))
  const selectedManager = role !== 'Admin' && managers.some(account => String(account.id) === manager) ? manager : ''
  async function update(fields) {
    if (busy) return
    if ([...drafts.current].some(name=>name!==fields.action) &&
        !window.confirm('Saving will discard other unsaved changes to this account. Continue?')) return
    setError('')
    setBusy(true)
    try {
      const result = await post('admin/accounts/' + row.id, fields)
      await onSaved(result.message)
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally {
      setBusy(false)
    }
  }
  return <Panel title={'Manage ' + name(row)} action={<Button disabled={busy} onClick={onClose}>Close account controls</Button>}>
    <p>{row.email} · {row.account_role} · {row.active ? 'Active' : 'Inactive'}</p>
    <fieldset className="team-fields" disabled={busy}>
    <div className="filterbar" onChangeCapture={()=>drafts.current.add('access')}>
      <Select label="New role" value={role} onChange={setRole} options={['User', 'Manager', 'Admin']} disabled={busy} />
      <Select label="Manager for this user" value={selectedManager} onChange={setManager} disabled={busy || role === 'Admin'}
        options={[{ value: '', label: 'No manager' }, ...managers.map(account => ({ value: String(account.id), label: name(account) + " · " + account.email }))]} />
      <Button variant="primary" disabled={busy} onClick={() => update({ action: 'access', role, manager_id: selectedManager ? Number(selectedManager) : null })}>Update role</Button>
    </div>
    <details><summary>Edit user profile</summary>
      <form onChangeCapture={()=>drafts.current.add('profile')} onSubmit={event => {
        event.preventDefault()
        update({ action: 'profile', ...Object.fromEntries(new FormData(event.currentTarget)) })
      }}>
        <p>Login and access settings stay unchanged.</p>
        <ProfileFields data={row} />
        <Button type="submit" variant="primary" disabled={busy}>Save user profile</Button>
      </form>
    </details>
    <details><summary>Temporary password<SectionHint title="Temporary password"/></summary><form className="inline-edit" onChangeCapture={()=>drafts.current.add('password')} onSubmit={event => {
      event.preventDefault()
      update({ action: 'password', ...Object.fromEntries(new FormData(event.currentTarget)) })
    }}>
      <label className="select-control">Temporary password<input type="password" name="password" minLength={6} autoComplete="new-password" required /></label>
      <label className="select-control">Confirm temporary password<input type="password" name="confirmation" minLength={6} autoComplete="new-password" required /></label>
      <Button type="submit" disabled={busy}>Set temporary password</Button>
    </form></details>
    <details><summary>Account status<SectionHint title="Account status"/></summary><div className="filterbar">
      <p>Disabling access preserves the account and workspace history. Permanent deletion is unavailable.</p>
      {row.active ? <><label className="select-control">Type DISABLE to confirm<input value={confirm} onChange={event => setConfirm(event.target.value)} /></label>
        <Button disabled={busy || confirm !== 'DISABLE'} onClick={() => update({ action: 'status', active: false, confirmation: confirm })}>Disable user</Button></>
        : <Button variant="primary" disabled={busy} onClick={() => update({ action: 'status', active: true })}>Reactivate user</Button>}
    </div></details>
    <details><summary>Manager assignment<SectionHint title="Manager assignment"/></summary><div className="filterbar" onChangeCapture={()=>drafts.current.add('assign_manager')}>
      <Select label="Assign to manager" value={assignment} onChange={setAssignment} disabled={busy || !row.active || !!row.manager_user_id}
        options={[{ value: '', label: 'Choose a manager' }, ...managers.map(account => ({ value: String(account.id), label: name(account) + " · " + account.email }))]} />
      <Button variant="primary" disabled={busy || !row.active || !assignment || !!row.manager_user_id}
        onClick={() => update({ action: 'assign_manager', manager_id: Number(assignment) })}>Assign manager</Button>
      <Button disabled={busy || !row.manager_user_id} onClick={() => update({ action: 'remove_manager', expected_manager: row.manager_user_id })}>Remove manager assignment</Button>
    </div></details>
    </fieldset>
    {error && <p role="alert">{error}</p>}
  </Panel>
}
