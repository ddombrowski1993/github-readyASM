import {useEnabled} from './availability'
import React, { useState } from 'react'
import { Pending, useResource } from './live'
import { Button, Panel, SearchBox } from './ui'
import { Pager } from './workflows'

const fields = { email: 'Email', role: 'Role', position_title: 'Position', s_number: 'S Number',
  city: 'City', state: 'State', zip: 'ZIP', account_slug: 'Workspace', stores: 'Active stores',
  employees: 'Active employees', open_stops: 'Open schedule items', open_followups: 'Open follow-ups',
  deferred_orders: 'Deferred work orders' }

export default function ManagedAccountSummary({ onExpired, openWorkspace }) {
  const enabled = useEnabled()
  const dependencies = {stores:'Stores',employees:'Employees',open_stops:'View Schedule',
    open_followups:'Follow-Ups',deferred_orders:'Deferred Work Orders'}
  const summaryFields = Object.fromEntries(Object.entries(fields).filter(([key])=>enabled(dependencies[key])))
  const { data, error } = useResource('settings/managed-summary', onExpired)
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  const search = query.trim().toLowerCase()
  const results = (data?.rows || []).filter(row =>
    [row.first_name, row.last_name, row.email, row.account_slug, row.role, row.city, row.state, row.s_number]
      .filter(Boolean).join(' ').toLowerCase().includes(search))
  const rows = results.slice((page - 1) * 25, page * 25)
  return <Panel title="Managed account summary" subtitle="All authorized accounts, including your own. Counts are per workspace."
    action={<SearchBox value={query} onChange={value => { setQuery(value); setPage(1) }} placeholder="Search managed accounts…" />}>
    {!data ? <Pending error={error} /> : <div className="table-wrap"><table><thead><tr>
      <th scope="col">Name</th>{Object.values(summaryFields).map(label => <th key={label} scope="col">{label}</th>)}
      {enabled('dashboard') && <th scope="col">Actions</th>}</tr></thead>
      <tbody>{rows.map(row => <tr key={row.id}>
        <th scope="row">{[row.first_name, row.last_name].filter(Boolean).join(' ') || row.email}</th>
        {Object.keys(summaryFields).map(field => <td key={field}>{row[field] == null ? 'Unavailable' : row[field] === '' ? '—' : row[field]}</td>)}
        {enabled('dashboard') && <td><Button disabled={!row.account_slug || !row.workspace_ready} onClick={() => openWorkspace(String(row.id))}>Open workspace dashboard</Button></td>}
      </tr>)}</tbody>
    </table>{!rows.length && <p className="empty">No matching accounts.</p>}</div>}
    {results.length > 25 && <Pager page={page} total={results.length} setPage={setPage} allowJump />}
  </Panel>
}
