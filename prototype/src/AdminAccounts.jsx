import React, { useState } from 'react'
import { Pending, post, useResource } from './live'
import { Button, Panel, SearchBox, Select } from './ui'

const name = row => [row.first_name, row.last_name].filter(Boolean).join(' ') || row.username

export default function AdminAccounts({ onExpired, onSaved, openProfile }) {
  const [revision, setRevision] = useState(0)
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState(null)
  const [message, setMessage] = useState('')
  const { data, error } = useResource('admin/accounts?rev=' + revision, onExpired, true)
  const row = data?.find(account => account.id === selected)
  const visible = data?.filter(account => [name(account), account.email, account.username, account.account_role]
    .some(value => value?.toLowerCase().includes(query.trim().toLowerCase())))
  return <>
    {message && <p role="status">{message}</p>}
    <Panel title="Account access" action={<SearchBox value={query} onChange={setQuery} placeholder="Find an account…" />}>
      {error || !data ? <Pending error={error} /> : <div className="table-wrap"><table>
        <thead><tr>{['Name', 'Email', 'Username', 'Role', 'Status', 'Manager', 'Last sign-in', 'Actions'].map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{visible.map(account => {
          const manager = data.find(row => row.id === account.manager_user_id)
          return <tr key={account.id}>
            <td><b>{name(account)}</b></td><td>{account.email}</td><td>{account.username}</td><td>{account.account_role}</td>
            <td><span className={'badge ' + (account.active ? 'mint' : 'gray')}>{account.active ? 'Active' : 'Inactive'}</span></td>
            <td>{manager ? name(manager) : '—'}</td><td>{account.last_login?.slice(0, 10) || '—'}</td>
            <td><Button onClick={() => { setSelected(account.id); setMessage('') }}>Manage account</Button></td>
          </tr>
        })}</tbody>
      </table>{!visible.length && <p className="empty">No matching accounts.</p>}</div>}
    </Panel>
    {row && <AccountActions key={row.id + ':' + row.updated_at} row={row} accounts={data} onExpired={onExpired}
      onClose={() => setSelected(null)} openProfile={openProfile} onSaved={async message => {
        setMessage(message)
        setRevision(value => value + 1)
        await onSaved()
      }} />}
  </>
}

function AccountActions({ row, accounts, onExpired, onClose, onSaved, openProfile }) {
  const [role, setRole] = useState(row.account_role)
  const [manager, setManager] = useState(String(row.manager_user_id || ''))
  const [confirm, setConfirm] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const managers = accounts.filter(account => account.active && account.id !== row.id &&
    ['Admin', 'Manager'].includes(account.account_role))
  async function update(fields) {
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
    <div className="filterbar">
      <Select label="New role" value={role} onChange={setRole} options={['User', 'Manager', 'Admin']} disabled={busy} />
      <Select label="Manager for this user" value={role === 'Admin' ? '' : manager} onChange={setManager} disabled={busy || role === 'Admin'}
        options={[{ value: '', label: 'No manager' }, ...managers.map(account => ({ value: String(account.id), label: name(account) }))]} />
      <Button variant="primary" disabled={busy} onClick={() => update({ action: 'access', role, manager_id: manager ? Number(manager) : null })}>Update role</Button>
      <Button disabled={busy} onClick={() => openProfile(String(row.id))}>Edit user profile</Button>
    </div>
    <details><summary>Temporary password</summary><form className="filterbar" onSubmit={event => {
      event.preventDefault()
      update({ action: 'password', ...Object.fromEntries(new FormData(event.currentTarget)) })
    }}>
      <label className="select-control">Temporary password<input type="password" name="password" minLength={6} autoComplete="new-password" required /></label>
      <label className="select-control">Confirm temporary password<input type="password" name="confirmation" minLength={6} autoComplete="new-password" required /></label>
      <Button type="submit" disabled={busy}>Set temporary password</Button>
    </form></details>
    <details><summary>Account status</summary><div className="filterbar">
      {row.active ? <><label className="select-control">Type DISABLE to confirm<input value={confirm} onChange={event => setConfirm(event.target.value)} /></label>
        <Button disabled={busy || confirm !== 'DISABLE'} onClick={() => update({ action: 'status', active: false, confirmation: confirm })}>Disable user</Button></>
        : <Button variant="primary" disabled={busy} onClick={() => update({ action: 'status', active: true })}>Reactivate user</Button>}
    </div></details>
    {error && <p role="alert">{error}</p>}
  </Panel>
}
