import React, { lazy, Suspense, useEffect, useState } from 'react'
import { CalendarCheck, CalendarDays, ChevronLeft, ChevronRight, ClipboardList, Store, Users } from 'lucide-react'
import { Button, Panel, SearchBox, Stat } from './ui'

const DashboardCharts = lazy(() => import('./dashboardCharts'))

export async function api(path, options) {
  const response = await fetch('/api/' + path, options)
  const body = await response.json().catch(() => ({}))
  if (!response.ok) {
    const error = new Error(body.error || 'Field Planner could not load this request.')
    error.status = response.status
    throw error
  }
  return body
}

export function post(path, body = {}) {
  return api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
}

export function useResource(path, onExpired, keepPrevious = false) {
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  useEffect(() => {
    const controller = new AbortController()
    api(path, { signal: controller.signal })
      .then(data => setResult({ path, data }))
      .catch(error => {
        if (controller.signal.aborted) return
        if (error.status === 401) onExpired()
        else setError({ path, message: error.message })
      })
    return () => controller.abort()
  }, [path, onExpired])
  return { data: result && (result.path === path || keepPrevious) ? result.data : null, error: error?.path === path ? error.message : null }
}

export function Pending({ error }) {
  return error ? <div role="alert" className="panel">{error}</div> : <div role="status" className="panel loading">Loading workspace…</div>
}

export function LiveDashboard({ workspace, navigate, onExpired }) {
  const { data, error } = useResource('workspaces/' + workspace + '/dashboard', onExpired)
  return <>
    <div className="hero"><div><p className="hero-label"><CalendarDays size={15} /> FIELD OPERATIONS</p><h1>Operations overview</h1><p>See today’s scheduled work, staffing, and the follow-ups that need attention.</p><Button variant="hero-button" icon={Store} onClick={() => navigate('Stores')}>Browse stores</Button></div></div>
    {data ? <>
      <div className="stats">
        <Stat icon={Store} tone="blue" label="Active stores" value={data.active_stores} detail="In this workspace" onClick={() => navigate('Stores')} />
        <Stat icon={Users} tone="violet" label="Active employees" value={data.active_employees} detail="In this workspace" onClick={() => navigate('Employees')} />
        <Stat icon={CalendarDays} tone="orange" label="Scheduled today" value={data.scheduled_today} detail="Brand Enhancement and Calibration" />
        <Stat icon={CalendarCheck} tone="mint" label="Completed this week" value={data.completed_week} detail="Brand Enhancement and Calibration" />
      </div>
      <div className="stats">
        <Stat icon={ClipboardList} tone="blue" label="Open follow-ups" value={data.open_followups} detail={data.overdue_followups + ' overdue'} />
        <Stat icon={Users} tone="violet" label="Employees off today" value={data.off_today} />
        <Stat icon={ClipboardList} tone="orange" label="Available deferred work orders" value={data.deferred_available} />
        <Stat icon={CalendarDays} tone="orange" label="Needs rescheduling" value={data.needs_rescheduled} />
      </div>
      <Suspense fallback={<Pending />}><DashboardCharts data={data} navigate={navigate} /></Suspense>
    </> : <Pending error={error} />}
  </>
}

export function LiveDirectory({ workspace, kind, onExpired }) {
  const [query, setQuery] = useState('')
  const [revision, setRevision] = useState(0)
  const [edit, setEdit] = useState(null)
  const [editError, setEditError] = useState('')
  const [saving, setSaving] = useState(false)
  const [request, setRequest] = useState({ query: '', page: 1 })
  useEffect(() => {
    const timer = setTimeout(() => setRequest(current => current.query === query ? current : { query, page: 1 }), 250)
    return () => clearTimeout(timer)
  }, [query])
  const params = new URLSearchParams({ q: request.query, page: request.page, rev: revision })
  const { data, error } = useResource('workspaces/' + workspace + '/directory/' + kind + '?' + params, onExpired, true)
  const employees = kind === 'employees'
  const title = employees ? 'Employees' : 'Stores'
  const fields = employees ? { phone: 'Phone' } : { store_name: 'Store name' }
  async function save(event) {
    event.preventDefault()
    const input = new FormData(event.currentTarget)
    const changes = Object.fromEntries(Object.keys(fields).map(key => [key, input.get(key)]))
    setSaving(true)
    setEditError('')
    try {
      await api('workspaces/' + workspace + '/directory/' + kind + '/' + edit.id, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ version: edit.updated_at, changes }),
      })
      setEdit(null)
      setRevision(revision + 1)
    } catch (error) {
      if (error.status === 401) onExpired()
      else setEditError(error.message)
    } finally {
      setSaving(false)
    }
  }
  const pageCount = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1
  return <><div className="page-title"><h1>{title}</h1></div>
    <Panel title={employees ? 'Employee directory' : 'Store directory'} action={<SearchBox value={query} onChange={setQuery} placeholder={'Search ' + kind + '…'} />}>
      {error && data && <p role="alert">{error}</p>}
      {data ? <>
      <div className="table-wrap"><table><thead><tr>{(employees ? ['Employee', 'Employee number', 'Role', 'Base', 'Status', 'Actions'] : ['Store', 'Name', 'City', 'Area', 'Status', 'Actions']).map(name => <th key={name} scope="col">{name}</th>)}</tr></thead>
      <tbody>{data.rows.map(row => <tr key={row.id}>
        <td><b>{employees ? row.full_name : row.store_number}</b></td><td>{(employees ? row.employee_number : row.store_name) || '—'}</td>
        <td>{(employees ? row.role : [row.city, row.state].filter(Boolean).join(', ')) || '—'}</td>
        <td>{(employees ? [row.base_city, row.base_state].filter(Boolean).join(', ') : row.area) || '—'}</td>
        <td><span className={'badge ' + (row.active ? 'mint' : 'gray')}>{row.active ? 'Active' : 'Inactive'}</span></td>
        <td><Button onClick={() => { setEdit(row); setEditError('') }}>Edit</Button></td>
      </tr>)}</tbody></table>{!data.rows.length && <p className="empty">No matching records.</p>}</div>
      <div className="pagination"><span>{data.total} results</span><div><Button icon={ChevronLeft} disabled={request.page === 1} onClick={() => setRequest({ ...request, page: request.page - 1 })}>Previous</Button><span>{request.page} / {pageCount}</span><Button icon={ChevronRight} disabled={request.page >= pageCount} onClick={() => setRequest({ ...request, page: request.page + 1 })}>Next</Button></div></div>
      </> : <Pending error={error} />}
    </Panel>
    {edit && <Panel title={employees ? 'Edit employee contact' : 'Edit store details'}><form className="inline-edit" onSubmit={save}>
      {Object.entries(fields).map(([key, label]) => <label key={key}>{label}<input name={key} defaultValue={edit[key] ?? ''} /></label>)}
      {editError && <p role="alert">{editError}</p>}
      <Button type="submit" variant="primary" disabled={saving}>Save changes</Button>
      <Button type="button" disabled={saving} onClick={() => { setEdit(null); setRevision(revision + 1) }}>Close and reload</Button>
    </form></Panel>}
  </>
}
