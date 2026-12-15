import {useDraftGuard} from './draftGuard'
import { useEnabled } from './availability'
import React, { useRef, useState } from 'react'
import { MapPin, Store, Users, UserCheck } from 'lucide-react'
import { Button, Panel, Select, Stat } from './ui'
import { api } from './live'
import { Grid, Pager } from './workflows'

const labels = {
  technician_name: 'Technician name', store_number: 'Store number', store_address: 'Store address',
  store_city: 'Store city', store_state: 'Store state', store_zip: 'Store ZIP', latitude: 'Latitude', longitude: 'Longitude',
  home_address: 'Home address', home_city: 'Home city', home_state: 'Home state', home_zip: 'Home ZIP',
  home_latitude: 'Home latitude', home_longitude: 'Home longitude',
}

function Columns({ mapping, choices, onChange, disabled, home }) {
  return <details open={Object.values(mapping).every(value => !value) || undefined}>
    <summary>{home ? 'Home address columns' : 'Assignment columns'}</summary>
    <div className="filterbar">{Object.entries(mapping).map(([key, value]) =>
      <Select key={key} label={home && key === 'technician_name' ? 'Name on address sheet' : labels[key]}
        disabled={disabled} value={value || ''} options={[{ value: '', label: 'Not mapped' }, ...choices]}
        onChange={source => onChange({ ...mapping, [key]: source })} />)}
    </div>
  </details>
}

function ReviewTable({ rows, columns }) {
  const [page, setPage] = useState(1)
  return <>
    <Grid rows={rows.slice((page - 1) * 25, page * 25)} columns={columns} />
    {rows.length > 25 && <Pager page={page} setPage={setPage} total={rows.length} />}
  </>
}

export default function PmtAssignmentImport({ workspace, onExpired, openSchedule, onSaved, onPlan }) {
  const enabled = useEnabled()
  const input = useRef(null)
  const [file, setFile] = useState(null)
  const [review, setReview] = useState(null)
  const [options, setOptions] = useState({})
  const [checks, setChecks] = useState({})
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(null)
  const [schedule, setSchedule] = useState(null)
  const handoff = () => ({ file, sheet: options.sheet, assignment: {
    technician_name: options.mapping.technician_name || '', store_number: options.mapping.store_number || '',
  } })
  function change(values) {
    setOptions(values); setChecks({}); setDirty(true); setError('')
  }
  useDraftGuard(()=>!!file)
  function discard() {
    if (!window.confirm('Discard this assignment workbook, mappings and preview?')) return
    change({}); setFile(null); setReview(null); setSaved(null); setSchedule(null)
    input.current.value = ''
  }
  async function send(save, params = options) {
    setBusy(true); setError('')
    try {
      const body = save ? { ...params, ...checks, confirm: true, signature: review.signature } : params
      const extension = file.name.split('.').pop().toLowerCase()
      const result = await api('workspaces/' + workspace + '/pmt-assignment-import?name=assignments.' + encodeURIComponent(extension), {
        method: 'POST', body: file, headers: {
          'Content-Type': 'application/octet-stream', 'X-PMT-Options': encodeURIComponent(JSON.stringify(body)),
        },
      })
      if (save) {
        if (review.dated) setSchedule(handoff())
        setSaved(result); setFile(null); setReview(null); change({}); onSaved()
        if (input.current) input.current.value = ''
      } else {
        change({ sheet: result.sheet, mapping: result.mapping, home: result.home, addresses: result.addresses })
        setReview(result); setDirty(false)
      }
    } catch (failure) {
      setChecks({}); setDirty(true)
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally { setBusy(false) }
  }
  const summary = review?.summary
  const needsPeople = review?.people?.some(person => person.action !== 'Existing' || person.updates !== 'None')
  const warnings = review?.problems?.length || review?.warnings?.length || review?.locations?.length
  function check(key, text) {
    return <label className="checkbox-row"><input type="checkbox" disabled={busy} checked={!!checks[key]}
      onChange={e => setChecks({ ...checks, confirmed: false, [key]: e.target.checked })} />{text}</label>
  }
  return <Panel title="Import PMT assignments" help="Use a roster to update owners. Match each store and technician, review any employee changes and confirm the import. For example, after moving a territory, review its published stops separately. They keep their original technicians." subtitle="Review ownership and optional employee updates before saving. Published stops and other service assignments are preserved.">
    <div className="filterbar">
      <label className="select-control">Assignment workbook<input ref={input} type="file"
        onClick={event=>{if(file && !window.confirm('Replace the current workbook and its mappings?')) event.preventDefault()}}
        accept=".xlsx,.xlsm,.xls,.csv" disabled={busy}
        onChange={e => { change({}); setFile(e.target.files[0] || null); setReview(null); setSaved(null); setSchedule(null) }} /></label>
      {file && <Button disabled={busy} onClick={discard}>Discard assignment workbook</Button>}
      <Button variant="primary" disabled={busy || !file} onClick={() => send(false)}>{busy ? 'Processing…' : 'Preview assignments'}</Button>
    </div>
    {error && <p role="alert">{error}</p>}
    {saved && <p role="status">Saved {saved.stores} stores for {saved.technicians} technicians · {saved.created} new employees · {saved.locations} locations added.</p>}
    {enabled('PMT schedule import') && (schedule || review?.dated) && <div className="filterbar">
      <strong>This file appears to include schedule dates.</strong>
      <Button disabled={busy} onClick={() => openSchedule(schedule || handoff())}>Use file for schedule import</Button>
    </div>}
    {review && <>
      <div className="filterbar">
        <Select label="Assigned store sheet" value={options.sheet} disabled={busy} options={review.sheets}
          onChange={sheet => { change({ sheet }); setReview(null); send(false, { sheet }) }} />
        <Select label="Home locations" value={options.home} disabled={busy}
          options={[{ value: '', label: 'Use saved employee locations' }, ...review.sheets]}
          onChange={home => {
            const next = { ...options, home, addresses: undefined }
            change(next); send(false, next)
          }} />
        <strong>{review.total} rows · Header on row {review.header}</strong>
      </div>
      <Columns choices={review.columns} disabled={busy} mapping={options.mapping} onChange={mapping => change({ ...options, mapping })} />
      {options.addresses && <Columns home choices={review.homeColumns} disabled={busy} mapping={options.addresses}
        onChange={addresses => change({ ...options, addresses })} />}
      {dirty ? <p>Preview again to verify the updated columns.</p> : review.missing ? <p role="alert">{review.missing}</p> : <>
        {summary && <div className="stats-grid">
          <Stat label="Matched stores" value={summary.Stores} icon={Store} tone="green" />
          <Stat label="Technicians" value={summary.Technicians} icon={Users} tone="blue" />
          <Stat label="Store locations missing" value={summary['Stores Missing Coordinates']} icon={MapPin} tone="orange" />
          <Stat label="Home locations missing" value={summary['Missing Home Coordinates']} icon={UserCheck} tone="teal" />
        </div>}
        {!!review.warnings.length && <ReviewTable rows={review.warnings} columns={{ Sheet: 'Sheet', Message: 'Workbook warning' }} />}
        {!!review.problems.length && <ReviewTable rows={review.problems} columns={{ Problem: 'Match problem', Detail: 'Details' }} />}
        {!!review.locations?.length && <ReviewTable rows={review.locations} columns={{ Severity: 'Severity', Problem: 'Needs attention' }} />}
        {!review.rows.length ? <p role="alert">No matched stores to assign. Check the columns and store numbers.</p> : <>
          <h3>Employee changes</h3>
          <ReviewTable rows={review.people} columns={{ name: 'PMT', action: 'Employee record', updates: 'Home fields to update' }} />
          <h3>Store ownership</h3>
          <ReviewTable rows={review.rows} columns={{ number: 'Store', city: 'City', state: 'State', current: 'Current PMT', next: 'Proposed PMT', location: 'Coordinates' }} />
          {!!review.coordinates.length && <>
            <ReviewTable rows={review.coordinates} columns={{ number: 'Store', latitude: 'File latitude', longitude: 'File longitude' }} />
            {check('fillCoordinates', 'Also fill missing store coordinates from the file for routing')}
          </>}
          {review.blocked.length ? <div role="alert">{review.blocked.map((message, index) => <p key={index}>{message}</p>)}</div> : <>
            <p>Saving refreshes planning and clears the unsaved draft. Existing schedules stay in place. Use reconciliation to review changes to active routes.</p>
            {!!warnings && check('acceptWarnings', 'I reviewed the warnings and unmatched rows')}
            {review.temporary && <div className="help-section">
              <h3>Try this territory before saving</h3>
              <p>Use matched stores to build, edit and export routes. This replaces any open draft. No employees, assignments or targets will be saved.</p>
              <Button disabled={busy || (!!warnings && !checks.acceptWarnings)} onClick={() => onPlan({
                file, source: { ...options, signature: review.signature }, data: review.temporary,
                changed: review.rows.some(row => row.current !== row.next) || review.people.some(row => row.action !== 'Existing'),
              })}>Plan with this file</Button>
            </div>}
            {review.dated && check('confirmOwnership', 'Change ownership even though the file contains schedule dates')}
            {needsPeople && check('confirmEmployees', 'Approve the listed employee changes')}
            {check('confirmed', 'Confirm the reviewed PMT assignments')}
            <Button variant="primary" disabled={busy || !checks.confirmed || (!!warnings && !checks.acceptWarnings) ||
              (needsPeople && !checks.confirmEmployees) || (review.dated && !checks.confirmOwnership)}
              onClick={() => send(true)}>Save PMT assignments</Button>
          </>}
        </>}
      </>}
    </>}
  </Panel>
}
