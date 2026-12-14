import { useDraftGuard } from './draftGuard'
import { useEnabled } from './availability'
import React, { useState } from 'react'
import EmployeeProfile from './EmployeeProfile'
import { Pending, useResource } from './live'
import { Button, Panel, SearchBox } from './ui'
import { Grid, Pager } from './workflows'

export default function MapTechnicians({ workspace, layer, group, revision, onExpired, onSaved, view }) {
  const [editing, setEditing] = useState(null)
  const canOpenProfile = useEnabled()('Employees')
  const dirty = React.useRef(false)
  const [expanded, setExpanded] = useState(false)
  useDraftGuard(() => dirty.current)
  React.useEffect(() => {
    if (!canOpenProfile) {
      setEditing(null)
      dirty.current = false
    }
  }, [canOpenProfile])
  const [search, setSearch] = useState('')
  const [notice, setNotice] = useState('')
  const [page, setPage] = useState(1)
  const path = 'workspaces/' + workspace + '/map'
  const { data, error } = useResource(path + '?roster=' + layer + '&rev=' + revision, onExpired)
  const rows = (data || []).map(row => ({
    ...row, status: row.active ? 'Active' : 'Inactive',
    home: [row.home_city, row.home_state].filter(Boolean).join(', ') || '—',
    base: [row.base_city, row.base_state].filter(Boolean).join(', ') || '—',
  })).filter(row => [row.technician, row.home, row.base].some(value => value.toLowerCase().includes(search.trim().toLowerCase())))
  function edit(id) {
    if (id === editing) {
      setExpanded(previous => !previous)
      return
    }
    if (dirty.current && !window.confirm('Discard unsaved changes to this technician?')) return
    dirty.current = false
    setNotice('')
    setExpanded(id !== null)
    setEditing(id)
  }
  return <>
    <Panel title={group + ' technician assignments'} subtitle="Scheduled counts include assigned stores with a Scheduled stop in this service.">
      <div className="filterbar">
        <SearchBox placeholder="Find technician or city" value={search} onChange={value => { setSearch(value); setPage(1) }} />
        {canOpenProfile && <Button aria-expanded={editing === 'new' && expanded} onClick={() => edit('new')}>
          {editing === 'new' && expanded ? '− Collapse technician form' : 'Add ' + group + ' technician'}
        </Button>}
      </div>
      {notice && <p role="status">{notice}</p>}
      {!data ? <Pending error={error} /> : <>
        <Grid rows={rows.slice((page - 1) * 25, page * 25)} id="employee_id" columns={{
          technician: 'Technician', status: 'Status', home: 'Home city', base: 'Base city',
          assigned_stores: 'Assigned', scheduled_this_cycle: 'Scheduled', unscheduled: 'Unscheduled',
        }} action={row => <div className="filterbar">
          {canOpenProfile && <Button aria-expanded={editing === row.employee_id && expanded}
            onClick={() => edit(row.employee_id)}>{editing === row.employee_id && expanded
              ? '− Collapse ' + row.technician : 'Edit ' + row.technician}</Button>}
          <Button disabled={!row.assigned_stores} onClick={() => view(row.employee_id)}>View on map</Button>
          <a className="button secondary" href={'/api/' + path + '/export?scope=recipient&layer=' + layer + '&recipient=' + row.employee_id}>Store Excel</a>
        </div>} />
        <Pager page={page} total={rows.length} setPage={setPage} allowJump />
      </>}
    </Panel>
    {canOpenProfile && editing !== null && <div hidden={!expanded} onChangeCapture={() => { dirty.current = true }}>
      <EmployeeProfile key={editing} identifier={editing === 'new' ? null : editing} workspace={workspace}
      mapRole={group} onExpired={onExpired} onClose={() => edit(null)}
      onSaved={message => {
        dirty.current = false
        setEditing(null)
        setSearch('')
        setPage(1)
        setNotice(message || 'Technician profile saved.')
        onSaved()
      }} /></div>}
  </>
}
