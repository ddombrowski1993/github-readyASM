import {SectionHint} from './ContextHelp'
import {useDraftGuard} from './draftGuard'
import React, { useState } from 'react'
import { api, Pending, post, useResource } from './live'
import { Button, Panel, Select } from './ui'
import ManagedAccountSummary from './ManagedAccountSummary'

const fields = { city: 'City', state: 'State code', latitude: 'Latitude', longitude: 'Longitude', notes: 'Notes' }
const blank = { city: '', state: '', latitude: '', longitude: '', notes: '' }

export default function WorkspaceSettings({ workspace, onExpired, navigate, openWorkspace }) {
  const [tab, setTab] = useState('City anchors')
  function section(label) {
    return <Button key={label} aria-pressed={tab === label} variant={tab === label ? 'primary' : 'secondary'}
      onClick={() => setTab(label)}>{label}</Button>
  }
  return <>
    <div className="page-title"><h1>Settings</h1></div>
    <div className="filterbar" role="group" aria-label="Settings sections">
      {['Status', 'Sample data', 'City anchors', 'Backup', 'Audit log', 'Managed accounts'].map(section)}
      <Button onClick={()=>navigate('My Settings')}>Manage my modules</Button>
      <Button destination="Admin controls" navigate={navigate}>Account access</Button>
      <Button destination="My profile" navigate={navigate}>My profile</Button>
    </div>
    <div className="filterbar permanent-actions" role="group" aria-label="Permanent removal">
      <strong>Permanent removal</strong>
      {['Hard delete', 'Workspace wipe'].map(section)}
    </div>
    <div hidden={tab!=='City anchors'}><CityAnchors workspace={workspace} onExpired={onExpired} /></div>
    {tab === 'Status' ? <WorkspaceStatus workspace={workspace} onExpired={onExpired} />
      : tab === 'Sample data' ? <WorkspaceSamples workspace={workspace} onExpired={onExpired} />
      : tab === 'Managed accounts' ? <ManagedAccountSummary onExpired={onExpired} openWorkspace={openWorkspace} />
      : tab === 'Hard delete' ? <HardDelete workspace={workspace} onExpired={onExpired} />
      : tab === 'Workspace wipe' ? <WorkspaceWipe workspace={workspace} onExpired={onExpired} />
      : tab === 'City anchors' ? null
      : <WorkspaceBackup key={tab} workspace={workspace} onExpired={onExpired} audit={tab === 'Audit log'} />}
  </>
}

function WorkspaceWipe({ workspace, onExpired }) {
  const path = 'workspaces/' + workspace + '/settings/wipe'
  const [revision, setRevision] = useState(0)
  const [confirmation, setConfirmation] = useState('')
  const [acknowledged, setAcknowledged] = useState(false)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [failure, setFailure] = useState('')
  const { data, error } = useResource(path + '?rev=' + revision, onExpired)
  async function wipe(event) {
    event.preventDefault()
    const form = event.currentTarget
    setBusy(true)
    setNotice('')
    setFailure('')
    try {
      const password = new FormData(form).get('password')
      const result = await post(path, { password, confirmation, acknowledged, preview: data.preview })
      setNotice(result.message)
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setFailure(failure.message)
    } finally {
      form.reset()
      setConfirmation('')
      setAcknowledged(false)
      setRevision(value => value + 1)
      setBusy(false)
    }
  }
  return <Panel title="Wipe workspace records" subtitle="This permanently clears the listed workspace records and their attached files.">
    {notice && <p role="status">{notice}</p>}
    {failure && <p role="alert">{failure}</p>}
    {!data ? <Pending error={error} /> : <>
      <p>Selected workspace <strong>{data.workspace}</strong></p>
      <div className="table-wrap"><table><thead><tr><th scope="col">Table</th><th scope="col">Records</th></tr></thead>
        <tbody>{data.rows.map(row => <tr key={row.table}><td>{row.table.replaceAll('_', ' ')}</td><td>{row.count}</td></tr>)}</tbody>
      </table></div>
      {data.blocked_by && <p role="alert">Records in {data.blocked_by.replaceAll('_', ' ')} still reference this workspace data. Wipe is blocked.</p>}
      <form className="filterbar" onSubmit={wipe}>
        <label className="select-control">Administrator password<input type="password" name="password" required disabled={busy}
          maxLength={1024} autoComplete="current-password" /></label>
        <label className="select-control">Type WIPE to confirm<input value={confirmation} disabled={busy}
          onChange={event => setConfirmation(event.target.value)} /></label>
        <label><input type="checkbox" checked={acknowledged} disabled={busy} onChange={event => setAcknowledged(event.target.checked)} />
          I understand this permanently clears the listed records in the selected workspace.</label>
        <Button type="submit" variant="primary" disabled={busy || !acknowledged || confirmation !== 'WIPE' ||
          !!data.blocked_by || !data.rows.some(row => row.count)}>Wipe workspace records</Button>
      </form>
    </>}
  </Panel>
}

function HardDelete({ workspace, onExpired }) {
  const path = 'workspaces/' + workspace + '/settings/delete-record'
  const [kind, setKind] = useState('employee')
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(1)
  const [revision, setRevision] = useState(0)
  const [selected, setSelected] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [failure, setFailure] = useState('')
  const { data, error } = useResource(path + '?' + new URLSearchParams({ kind, q: query, page, revision }), onExpired)
  const record = data?.rows.find(row => String(row.id) === selected)
  function choose(value) {
    setSelected(value)
    setConfirmation('')
  }
  async function remove() {
    if (!record || confirmation !== 'DELETE') return
    setBusy(true)
    setNotice('')
    setFailure('')
    try {
      const result = await post(path, { kind, id: record.id, version: record.updated_at, confirmation })
      setNotice(result.message)
      choose('')
      setRevision(value => value + 1)
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setFailure(failure.message)
    } finally {
      setBusy(false)
    }
  }
  return <Panel title="Hard delete" subtitle="Permanently remove an employee or store record. Use inactive status for records with operational history.">
    <form className="filterbar" onSubmit={event => { event.preventDefault(); choose(''); setQuery(search); setPage(1) }}>
      <Select label="Record type" value={kind} disabled={busy}
        onChange={value => { choose(''); setSearch(''); setQuery(''); setKind(value); setPage(1) }}
        options={[{ value: 'employee', label: 'Employee' }, { value: 'store', label: 'Store' }]} />
      <label className="select-control">Find a record<input value={search} disabled={busy} maxLength={120}
        placeholder={kind === 'employee' ? 'Employee name' : 'Store number'}
        onChange={event => { choose(''); setSearch(event.target.value) }} /></label>
      <Button type="submit" disabled={busy}>Search records</Button>
    </form>
    {error || !data ? <Pending error={error} /> : <div className="filterbar">
      <Select label="Record" value={selected} disabled={busy || search !== query} onChange={choose} options={[
        { value: '', label: 'Choose a record' }, ...data.rows.map(row => ({ value: String(row.id),
          label: row.label + ' · #' + row.id + ' · ' + (row.active ? 'Active' : 'Inactive') })),
      ]} />
      <Button disabled={busy || page === 1} onClick={() => { choose(''); setPage(value => value - 1) }}>Previous records</Button>
      <Button disabled={busy || page * 25 >= data.total} onClick={() => { choose(''); setPage(value => value + 1) }}>Next records</Button>
      <label className="select-control">Type DELETE to confirm<input value={confirmation} disabled={busy || !record}
        onChange={event => setConfirmation(event.target.value)} /></label>
      {record && <p role="status">Selected {kind} <strong>{record.label} · #{record.id}</strong> in workspace {workspace}</p>}
      <Button variant="primary" disabled={busy || !record || confirmation !== 'DELETE'} onClick={remove}>Permanently delete record</Button>
    </div>}
    {notice && <p role="status">{notice}</p>}
    {failure && <p role="alert">{failure}</p>}
  </Panel>
}

const mappingStatus = {
  database: 'Database privileges verified',
  readonly: 'Read only · existing mappings can be used and exported',
  temporary: 'Temporary server files',
  definition: 'Review table definition',
  permissions: 'Review access or row policies',
}

function WorkspaceStatus({ workspace, onExpired }) {
  const path = 'workspaces/' + workspace + '/settings/'
  const [revision, setRevision] = useState(0)
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [failure, setFailure] = useState('')
  const { data, error } = useResource(path + 'status?rev=' + revision, onExpired)
  const [folderError, setFolderError] = useState('')
  async function prepareFolders() {
    setBusy(true)
    setFolderError('')
    try {
      const folders = await post(path + 'folders', { confirmed: true })
      if (Object.values(folders).some(folder => folder.status !== 'Available')) {
        setFolderError('Some folders remain unavailable. Review the status below.')
      }
      setRevision(value => value + 1)
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setFolderError(failure.message)
    } finally { setBusy(false) }
  }
  async function maintain() {
    setBusy(true)
    setNotice('')
    setFailure('')
    try {
      const result = await post(path + 'maintenance', { confirmed })
      setNotice(result.message + ' ' + (result.created.length ? 'Tables created: ' + result.created.join(', ') + '.' : 'All expected tables were present.'))
      setRevision(value => value + 1)
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setFailure(failure.message)
    } finally {
      setConfirmed(false)
      setBusy(false)
    }
  }
  return <Panel title="Database status">
    {!data ? <Pending error={error} /> : <dl className="import-counts">
      {Object.entries({ Configured: data.configured ? 'Yes' : 'No', Connection: data.connected ? 'Connected' : 'Unavailable', 'Database type': data.type,
        Database: data.database, 'Workspace schema': data.schema, 'Active schema': data.active_schema,
        Stores: data.stores, Schedules: data.schedules, 'Login accounts': data.users,
        'Attachment storage': data.attachments_ready ? 'Available' : 'Unavailable', 'App version': data.version,
        'PMT reconciliation TEMP permission': data.reconciliation_temp ? 'Granted' : 'Missing',
        'Employee workbook mappings': mappingStatus[data.mapping_storage.employees],
        'Store workbook mappings': mappingStatus[data.mapping_storage.stores],
      }).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? 'Unavailable'}</dd></div>)}
    </dl>}
    {data && <>
      {!data.reconciliation_temp && <p role="alert">Schedule reconciliation needs permission to use temporary tables.</p>}
      {Object.values(data.mapping_storage).includes('temporary') && <p role="status">Mappings in temporary files can disappear on restart. Preserve them before redeploying. Workspace table maintenance does not install mapping storage.</p>}
      <p className="thresholds">Read-only checks use the current application connection. No workbook data is opened and no changes are saved.</p>
      <Button disabled={busy} onClick={() => setRevision(value => value + 1)}>Recheck database access</Button>
    </>}
    <details><summary>Folder status</summary>
      <p>These working folders are shared by the server and may reset on deploy. Attachment content is stored in PostgreSQL.</p>
      {folderError && <p role="alert">{folderError}</p>}
      {data && <><dl>{Object.entries(data.folders).map(([name, folder]) => <div key={name}>
        <dt><b>{name}</b> · {folder.status}</dt><dd style={{ overflowWrap: 'anywhere' }}>{folder.path}</dd>
      </div>)}</dl>
        {Object.values(data.folders).some(folder => folder.status === 'Missing') &&
          <Button disabled={busy} onClick={prepareFolders}>Create missing working folders</Button>}
        <Button disabled={busy} onClick={() => setRevision(value => value + 1)}>Refresh status</Button>
      </>}
    </details>
    <details><summary>Sign-in security</summary>
      <p>Account login is enabled. Each workspace uses its own schema. Email verification is not required. Sign out before switching accounts.</p>
    </details>
    <details><summary>Workspace table maintenance<SectionHint title="Workspace table maintenance"/></summary>
      <p>Check tables, known compatibility columns, and indexes for the selected workspace.</p>
      <div className="filterbar">
        <label><input type="checkbox" checked={confirmed} disabled={busy}
          onChange={event => setConfirmed(event.target.checked)} /> Confirm table maintenance for this workspace</label>
        <Button type="button" variant="primary" onClick={maintain} disabled={!confirmed || busy}>
          {busy ? 'Checking tables…' : 'Create or update tables'}
        </Button>
      </div>
      {notice && <p role="status">{notice}</p>}
      {failure && <p role="alert">{failure}</p>}
    </details>
  </Panel>
}

function WorkspaceSamples({ workspace, onExpired }) {
  const [action, setAction] = useState('employees')
  const [confirmation, setConfirmation] = useState('')
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const word = action === 'activate' ? 'ACTIVATE' : 'IMPORT'
  async function apply(event) {
    event.preventDefault()
    setError('')
    setResult(null)
    setBusy(true)
    try {
      const data = await post('workspaces/' + workspace + '/settings/sample', { action, confirmation })
      setResult({ action, data })
      setConfirmation('')
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally {
      setBusy(false)
    }
  }
  return <Panel title="Sample data" subtitle="Sample imports add demonstration records to the selected workspace.">
    <form className="filterbar" onSubmit={apply}>
      <Select label="Sample data action" value={action} disabled={busy} onChange={value => {
        setAction(value); setConfirmation(''); setResult(null); setError('')
      }}
        options={[{ value: 'employees', label: 'Import sample employees' }, { value: 'stores', label: 'Import sample stores' },
          { value: 'activate', label: 'Reactivate stores and employees' }]} />
      <label className="select-control">Type {word} to confirm<input value={confirmation} disabled={busy}
        onChange={event => setConfirmation(event.target.value)} /></label>
      <Button variant="primary" type="submit" disabled={busy || confirmation !== word}>Apply sample data action</Button>
    </form>
    {action === 'activate' && <p>This action reactivates every inactive store and employee in the selected workspace.</p>}
    {result?.data.review?.length > 0 && <ul>{result.data.review.map((issue, index) => <li key={index}>{issue}</li>)}</ul>}
    {error && <p role="alert">{error}</p>}
    {result && <p role="status">{result.action === 'activate'
      ? `${result.data.stores} stores and ${result.data.employees} employees reactivated.`
      : `${result.data.created} created, ${result.data.updated} updated, ${result.data.skipped} skipped.`}</p>}
  </Panel>
}

function WorkspaceBackup({ workspace, onExpired, audit }) {
  const path = 'workspaces/' + workspace + '/settings/backup'
  const [table, setTable] = useState(audit ? 'audit_log' : 'employees')
  const [page, setPage] = useState(1)
  const list = useResource(audit ? null : path, onExpired)
  const data = useResource(path + '?' + new URLSearchParams({ table, page }), onExpired)
  const format = value => value == null ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value)
  const label = field => field.replaceAll('_', ' ').replace(/^./, character => character.toUpperCase())
  return <>
    {!audit && <Panel title="Full workspace backup" subtitle="Download the Field Planner workbook for the selected workspace.">
      <a className="button primary" href={'/api/' + path + '?format=xlsx'}>Export full workspace backup</a>
    </Panel>}
    {!audit && <RestorePreview workspace={workspace} onExpired={onExpired} />}
    <Panel title={audit ? 'Audit log' : 'Single table CSV backup'}>
      <div className="filterbar">
        {!audit && <Select label="Backup table" value={table} onChange={value => { setTable(value); setPage(1) }}
          options={(list.data?.tables || [table]).map(value => ({ value, label: label(value) }))} />}
        {data.data && <a className="button secondary" href={'/api/' + path + '?' + new URLSearchParams({ table, format: 'csv' })}>
          Download CSV backup
        </a>}
      </div>
      {list.error && <p role="alert">{list.error}</p>}
      {data.error || !data.data ? <Pending error={data.error} /> : <>
        <div className="table-wrap"><table><thead><tr>
          {data.data.columns.map(field => <th key={field} scope="col">{label(field)}</th>)}
        </tr></thead><tbody>{data.data.rows.map((row, index) => <tr key={row.id ?? index}>
          {data.data.columns.map(field => <td key={field}>{format(row[field])}</td>)}
        </tr>)}</tbody></table>{!data.data.rows.length && <p className="empty">This table has no records.</p>}</div>
        <div className="pagination"><span>{data.data.total} records</span><div>
          <Button disabled={page === 1} onClick={() => setPage(value => value - 1)}>Previous</Button>
          <span>Page {page}</span><Button disabled={page * 25 >= data.data.total} onClick={() => setPage(value => value + 1)}>Next</Button>
        </div></div>
      </>}
    </Panel>
  </>
}

function RestorePreview({ workspace, onExpired }) {
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const [confirmation, setConfirmation] = useState(false)
  const [summary, setSummary] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function review(event) {
    event.preventDefault()
    if (!file) return
    const apply = event.nativeEvent.submitter?.value === 'apply'
    if (!apply) setPreview(null)
    setSummary(null)
    setConfirmation(false)
    setError('')
    setBusy(true)
    try {
      const params = new URLSearchParams({ name: file.name, ...(apply && { preview: preview.preview, confirm: 'true' }) })
      const result = await api('workspaces/' + workspace + '/settings/restore-' + (apply ? 'apply?' : 'preview?') + params, {
        method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file,
      })
      if (apply) {
        setPreview(null)
        setSummary(result)
      } else setPreview(result)
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally {
      setBusy(false)
    }
  }
  return <Panel title="Review a workspace backup" subtitle="A confirmed restore merges workbook records into the workspace selected above.">
    <form className="filterbar" onSubmit={review}>
      <label className="select-control">Backup workbook<input type="file" accept=".xlsx,.xlsm" disabled={busy}
        onChange={event => { setFile(event.target.files[0] || null); setPreview(null); setConfirmation(false); setSummary(null); setError('') }} /></label>
      <Button type="submit" variant="primary" disabled={busy || !file}>{busy ? 'Reviewing…' : 'Preview restore'}</Button>
      {preview && <>
        <label><input type="checkbox" checked={confirmation} onChange={event => setConfirmation(event.target.checked)} />
          Confirm merging this workbook into the selected workspace</label>
        <Button type="submit" value="apply" variant="primary"
          disabled={busy || !confirmation || preview.rows.some(row => !row.Ready)}>Apply workspace restore</Button>
      </>}
    </form>
    {error && <p role="alert">{error}</p>}
    {preview && <>
      <p>Existing audit entries are preserved. Undo keeps the audit history. Attachment sheets contain file information only, without the original file contents.</p>
      <RestoreTable rows={preview.rows} />
    </>}
    {summary && <><p role="status">Restore saved. {summary.completed} eligible past stops marked completed.</p>
      <p>{summary.undo_rows ? `Undo covers only the ${summary.undo_rows} affected record${summary.undo_rows === 1 ? '' : 's'}. A later edit to any affected record blocks reversal.`
        : 'No reversible records changed. The previous undo point is unchanged.'}</p>
      <RestoreTable rows={summary.summary} /></>}
  </Panel>
}

function RestoreTable({ rows }) {
  return <div className="table-wrap"><table>
    <thead><tr>{Object.keys(rows[0]).map(field => <th key={field} scope="col">{field}</th>)}</tr></thead>
    <tbody>{rows.map(row => <tr key={row.Table}>{Object.entries(row).map(([key, value]) =>
      <td key={key}>{typeof value === 'boolean' ? (value ? 'Yes' : 'No') : value === '' ? '—' : value}</td>)}</tr>)}</tbody>
  </table></div>
}

function CityAnchors({ workspace, onExpired }) {
  const path = 'workspaces/' + workspace + '/settings/anchors'
  const [search, setSearch] = useState({ city: '', state: '', source: '' })
  const [filters, setFilters] = useState(search)
  const [page, setPage] = useState(1)
  const [revision, setRevision] = useState(0)
  const [form, setForm] = useState(blank)
  const [initial, setInitial] = useState(blank)
  const [folded, fold] = useState(false)
  const dirty = Object.keys(blank).some(key=>form[key]!==initial[key])
  useDraftGuard(()=>dirty)
  function start(row) {
    if (dirty && !window.confirm('Discard unsaved changes to this city anchor?')) return
    const next = Object.fromEntries(Object.keys(fields).map(key=>[key,String(row[key]??'')]))
    setInitial(next)
    setForm(next)
    setError('')
    setNotice('')
    fold(row===blank)
  }
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const params = new URLSearchParams({ q: filters.city, state: filters.state, source: filters.source, page, revision })
  const result = useResource(path + '?' + params, onExpired, true)
  const data = result.data

  async function change(action, payload) {
    setBusy(true)
    setNotice('')
    setError('')
    try {
      const response = await post(path + '/' + action, payload)
      if (action === 'lookup') {
        setForm(current => ({ ...current, latitude: String(response.latitude), longitude: String(response.longitude) }))
        setNotice('Anchor found' + (response.match_quality ? ' · ' + response.match_quality : '') + '.')
      } else {
        if (action==='save') { setInitial(blank); setForm(blank); fold(true) }
        setNotice(response.message)
        setRevision(value => value + 1)
      }
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally {
      setBusy(false)
    }
  }
  return <>
    <Panel title="City anchors" subtitle="City and state centers support auto assignment and location lookup. Custom anchors take precedence.">
      <form className="filterbar" onSubmit={event => { event.preventDefault(); setFilters(search); setPage(1) }}>
        <label className="select-control">Search city<input value={search.city} maxLength={120} onChange={event => setSearch({ ...search, city: event.target.value })} /></label>
        <label className="select-control">Filter by state<input value={search.state} maxLength={2} onChange={event => setSearch({ ...search, state: event.target.value })} /></label>
        <Select label="Source" value={search.source} onChange={source => setSearch({ ...search, source })}
          options={[{ label: 'All sources', value: '' }, 'Custom', 'Built-in']} />
        <Button type="submit">Apply filters</Button>
      </form>
      {result.error || !data ? <Pending error={result.error} /> : <>
        <details><summary>Anchor counts by state</summary><div className="import-counts">
          {data.state_counts.map(row => <span key={row.state}><b>{row.count}</b>{row.state}</span>)}
        </div></details>
        <AnchorTable rows={data.rows} source />
        <div className="pagination"><span>{data.total} filtered of {data.active_count} active anchors</span><div>
          <Button disabled={page === 1} onClick={() => setPage(value => value - 1)}>Previous</Button>
          <span>Page {page}</span>
          <Button disabled={page * 25 >= data.total} onClick={() => setPage(value => value + 1)}>Next</Button>
        </div></div>
      </>}
    </Panel>
    <Panel title={initial.city?'Edit anchor · '+initial.city+', '+initial.state:'Check or save a custom anchor'}
      action={<Button disabled={busy} aria-expanded={!folded} onClick={()=>fold(!folded)}>{folded?'+ Show anchor form':'− Collapse anchor form'}</Button>}>
      <form hidden={folded} onSubmit={event => {
        event.preventDefault()
        change(event.nativeEvent.submitter?.value === 'lookup' ? 'lookup' : 'save', form)
      }}>
        <fieldset disabled={busy} className="team-fields inline-edit">
        {Object.entries(fields).map(([key, label]) => <label className="select-control" key={key}>{label}
          <input value={form[key]} required={key !== 'notes'} maxLength={key === 'state' ? 2 : undefined}
            onChange={event => setForm({ ...form, [key]: event.target.value })} />
        </label>)}
        <Button type="submit" value="lookup" formNoValidate disabled={busy || !form.city.trim() || form.state.trim().length !== 2}>Check anchor</Button>
        <Button type="submit" variant="primary" disabled={busy}>Save custom anchor</Button>
        <Button type="button" onClick={()=>start(blank)}>Cancel anchor changes</Button>
        </fieldset>
      </form>
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{error}</p>}
    </Panel>
    {data && <Panel title="Custom anchor overrides">
      <AnchorTable rows={data.custom} onEdit={start} onDeactivate={id => change('deactivate', { id })} busy={busy} />
    </Panel>}
  </>
}

function AnchorTable({ rows, source, onEdit, onDeactivate, busy }) {
  if (!rows.length) return <p className="empty">No matching anchors.</p>
  return <div className="table-wrap"><table><thead><tr>
    {['City', 'State', 'Latitude', 'Longitude', 'Notes', source ? 'Source' : 'Status'].map(label => <th key={label} scope="col">{label}</th>)}
    {onEdit && <th scope="col">Actions</th>}
  </tr></thead><tbody>{rows.map(row => <tr key={row.id ?? row.city + ':' + row.state}>
    <td><b>{row.city}</b></td><td>{row.state}</td><td>{row.latitude}</td><td>{row.longitude}</td>
    <td>{row.notes || '—'}</td><td>{source ? row.source : row.active ? 'Active' : 'Inactive'}</td>
    {onEdit && <td><Button onClick={() => onEdit(row)} disabled={busy}>Edit anchor</Button>
      {row.active && <Button onClick={() => onDeactivate(row.id)} disabled={busy}>Deactivate anchor</Button>}</td>}
  </tr>)}</tbody></table></div>
}
