import React, { useState } from 'react'
import { Pending, post, useResource } from './live'
import { Button, Panel, SearchBox, Select } from './ui'

const label = row => [row.first_name, row.last_name].filter(Boolean).join(' ') || row.username

export default function EmployeeClaims({ actor, admin, onExpired, onChanged }) {
  const [revision, setRevision] = useState(0)
  const [query, setQuery] = useState('')
  const [claim, setClaim] = useState('')
  const [release, setRelease] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [failure, setFailure] = useState('')
  const { data, error } = useResource('employee-claims?rev=' + revision, onExpired, true)
  const rows = data || []
  const available = rows.filter(row => row.id !== actor && !row.manager_user_id && ['User', 'Manager', 'Admin'].includes(row.role))
  const claimed = rows.filter(row => admin ? !!row.manager_user_id : row.manager_user_id === actor)
  const selected = claimed.find(row => String(row.id) === release)
  const options = list => [{ value: '', label: 'Choose an account' },
    ...list.map(row => ({ value: String(row.id), label: label(row) + ' · ' + row.email + ' · ' + row.role }))]
  async function save(action, identifier) {
    setBusy(true)
    setFailure('')
    setNotice('')
    try {
      const result = admin && action === 'release'
        ? await post('admin/accounts/' + identifier, { action: 'remove_manager', expected_manager: selected.manager_user_id })
        : await post('employee-claims/' + identifier, { action })
      setNotice(result.message)
      setClaim('')
      setRelease('')
      setRevision(value => value + 1)
      await onChanged()
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setFailure(failure.message)
    } finally {
      setBusy(false)
    }
  }
  function status(row) {
    if (row.id === actor) return 'Your account'
    if (row.manager_user_id === actor) return 'Claimed by you'
    if (row.manager_user_id) return 'Claimed by another manager'
    return ['User', 'Manager', 'Admin'].includes(row.role) ? 'Available to claim' : row.role + ' account'
  }
  const fields = { email: 'Email', role: 'Role', position: 'Position', s_number: 'S number',
    street_address: 'Street address', city: 'City', state: 'State', zip: 'ZIP', manager: 'Manager',
    created_at: 'Created', last_login: 'Last login' }
  const visible = rows.filter(row => [label(row), status(row), ...Object.keys(fields).map(key => row[key])]
    .some(value => String(value ?? '').toLowerCase().includes(query.trim().toLowerCase())))
  return <Panel title="User account claims" subtitle="Claim an account to add its workspace to your Workspace menu."
    action={<SearchBox value={query} onChange={setQuery} placeholder="Search user accounts…" />}>
    {error || !data ? <Pending error={error} /> : <>
      <div className="filterbar">
        <Select label="Available accounts" value={claim} options={options(available)} disabled={busy || !available.length} onChange={setClaim} />
        <Button variant="primary" disabled={busy || !claim} onClick={() => save('claim', claim)}>Claim user</Button>
        <Select label={admin ? 'Claimed accounts' : 'Accounts claimed by you'} value={release} options={options(claimed)} disabled={busy || !claimed.length} onChange={setRelease} />
        <Button disabled={busy || !selected} onClick={() => save('release', release)}>Release user</Button>
      </div>
      {selected && <p>Releasing {selected.email} will remove their reporting relationship with {selected.manager || 'their manager'}.</p>}
      <p>Claims preserve account roles and leave PMT, BET and Calibration assignments unchanged.</p>
      {notice && <p role="status">{notice}</p>}
      {failure && <p role="alert">{failure}</p>}
      <div className="table-wrap"><table><thead><tr><th scope="col">Name</th><th scope="col">Claim status</th>
        {Object.values(fields).map(heading => <th key={heading} scope="col">{heading}</th>)}
      </tr></thead><tbody>{visible.map(row => <tr key={row.id}>
        <td><b>{label(row)}</b></td><td>{status(row)}</td>
        {Object.keys(fields).map(field => <td key={field}>{row[field] || '—'}</td>)}
      </tr>)}</tbody></table></div>
      {!visible.length && <p className="empty">No matching accounts.</p>}
    </>}
  </Panel>
}
