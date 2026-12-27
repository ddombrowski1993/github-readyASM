import {DirectorySummary} from './DirectorySummary'
import {SectionHint} from './ContextHelp'
import React, { useState } from 'react'
import SupportContacts from './SupportContacts'
import { api, Pending, post, useResource } from './live'
import { Button, Panel, Select } from './ui'

const identity = { first_name: 'First name', last_name: 'Last name', employee_number: 'Employee number' }
const contact = { phone: 'Phone', email: 'Email', truck_number: 'Truck number' }
const location = { home_address: 'Home address', home_city: 'Home city', home_state: 'Home state', home_zip: 'Home ZIP' }

function Inputs({ fields, row }) {
  return Object.entries(fields).map(([key, label]) => <label className="select-control" key={key}>{label}
    <input name={key} defaultValue={row?.[key] ?? ''} />
  </label>)
}

export default function EmployeeProfile({ workspace, navigate, identifier, onExpired, onClose, onSaved, mapRole, guide }) {
  const base = 'workspaces/' + workspace
  const path = base + '/employee-profile' + (identifier ? '/' + identifier : '')
  const { data, error } = useResource(path, onExpired)
  return <Panel title={identifier ? 'Edit employee profile' : 'New employee'} action={<Button onClick={onClose}>Close employee form</Button>}>
    {data ? <>{data.employee && <DirectorySummary row={data.employee} {...{path,identifier,onExpired}}/>}
      <ProfileFields onClose={onClose} data={data} path={path} lookupPath={base + '/stores/coordinates'} onExpired={onExpired} onSaved={onSaved} mapRole={mapRole} guide={guide} />
      {identifier && <SupportContacts workspace={workspace} onExpired={onExpired} employee={identifier}/>}
      {data.employee && <EmployeeStatus row={data.employee} path={path} onExpired={onExpired} onSaved={onSaved} />}
      {data.employee?.role === 'PMT' && data.employee.assignment_count > 0 &&
        <PmtTransfer navigate={navigate} departing={String(identifier)} path={path + '/pmt-transfer'} onExpired={onExpired} onSaved={onSaved} />}</>
      : <Pending error={error} />}
  </Panel>
}

function PmtTransfer({ path, onExpired, onSaved, navigate, departing }) {
  const [run, setRun] = useState('')
  const [effective, setEffective] = useState('')
  const [open, setOpen] = useState(false)
  const [mode, setMode] = useState('unassigned')
  const [split, setSplit] = useState('3')
  const [reason, setReason] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState('')
  const [revision, setRevision] = useState(0)
  const params = new URLSearchParams({ mode, split, revision })
  const { data, error } = useResource(open ? path + '?' + params : null, onExpired)
  const reviewRun = data?.runs.find(row => String(row.id) === run) || data?.runs[0]
  const review = navigate && reviewRun && <Button type="button" disabled={busy} onClick={() =>
    navigate('Schedule reconciliation', String(reviewRun.id), {departing,effective})}>Review Schedule Changes</Button>
  async function apply(event) {
    event.preventDefault()
    setBusy(true)
    setFailure('')
    try {
      const result = await post(path, { mode, split, reason, preview: data.preview, confirm: confirmed })
      onSaved(<>PMT transfer saved. {result.stores_reassigned} reassigned, {result.stores_unassigned} unassigned
        and {result.backlog_transferred} backlog records transferred. Published schedules are unchanged.
        Review any remaining visits separately. {navigate && reviewRun && <Button type="button" onClick={() =>
          navigate('Schedule reconciliation', String(reviewRun.id), {departing,effective})}>Review Schedule Changes</Button>}</>)
    } catch (error) {
      if (error.status === 401) onExpired()
      else setFailure(error.message)
      setConfirmed(false)
      setRevision(value => value + 1)
    } finally {
      setBusy(false)
    }
  }
  return <details onToggle={event => setOpen(event.currentTarget.open)}><summary>PMT territory redistribution<SectionHint title="PMT territory redistribution"/></summary>
    <div className="filterbar">
      <Select label="Reassignment option" value={mode} disabled={busy}
        onChange={value => { setMode(value); setConfirmed(false); setFailure('') }} options={[
          { value: 'unassigned', label: 'Leave stores unassigned' },
          { value: 'single', label: 'Assign all stores to closest single technician' },
          { value: 'split', label: 'Split stores across nearby technicians' },
        ]} />
      {mode === 'split' && <Select label="Receiving technicians" value={split} disabled={busy}
        onChange={value => { setSplit(value); setConfirmed(false); setFailure('') }} options={['2', '3', '4', '5']} />}
      {data && <a className="button secondary" href={'/api/' + path + '?' + new URLSearchParams({ mode, split, format: 'xlsx' })}>Download reassignment Excel</a>}
    </div>
    {open && (!data ? <Pending error={error} /> : <>
      <p>Applying changes store ownership and marks the technician inactive. Published stops keep their current technician until a separate schedule repair is confirmed.</p>
      {review && <div className="filterbar">
        <Select label="Schedule to review" options={data.runs.map(row => ({value:String(row.id),label:'#' + row.id + ' · ' + row.run_name}))}
          value={String(reviewRun.id)} disabled={busy} onChange={setRun} />
        <label className="select-control">Schedule review effective date
          <input type="date" value={effective} disabled={busy} onChange={e=>setEffective(e.target.value)}/></label>
        <small>Leave blank for today. This date only sets the schedule review. Applying the transfer changes ownership immediately.</small>
        {review}
      </div>}
      <TransferTable title="Transfer summary" rows={data.summary}
        fields={['Receiving Technician', 'Current Stores', 'Stores Added', 'After Stores', 'Average Miles']} />
      <TransferTable title="Store changes" rows={data.rows}
        fields={['Store Number', 'City', 'State', 'Original Technician', 'New Technician', 'Estimated Miles From New Tech']} />
      <form className="filterbar" onSubmit={apply}>
        <label className="select-control">PMT status reason<input value={reason} maxLength={8000} onChange={event => setReason(event.target.value)} /></label>
        <label><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />
          Confirm these store changes and mark the technician inactive</label>
        <Button type="submit" variant="primary" disabled={!confirmed || busy}>Apply PMT reassignment</Button>
      </form>
    </>)}
    {failure && <p role="alert">{failure}</p>}
  </details>
}

function TransferTable({ title, rows, fields }) {
  return <section><h3>{title}</h3><div className="table-wrap"><table><thead><tr>
    {fields.map(field => <th key={field} scope="col">{field}</th>)}
  </tr></thead><tbody>{rows.map((row, index) => <tr key={index}>
    {fields.map(field => <td key={field}>{row[field] ?? '—'}</td>)}
  </tr>)}</tbody></table></div></section>
}

function EmployeeStatus({ row, path, onExpired, onSaved }) {
  const [reason, setReason] = useState('')
  const [unassign, setUnassign] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [deleteConfirmation, setDeleteConfirmation] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const eligible = ['PMT', 'Calibration'].includes(row.role)
  const label = row.active ? 'Mark employee inactive' : 'Reactivate employee'
  async function change(event, deleting = false) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      if (deleting) {
        await api(path, { method: 'DELETE', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ confirmation: deleteConfirmation, version: row.updated_at }) })
      } else {
        await post(path + '/status', { active: !row.active, reason, unassign, confirm_unassign: confirm,
          assignment_count: row.assignment_count, assignment_version: row.assignment_version, version: row.updated_at })
      }
      onSaved([row.first_name, row.last_name].filter(Boolean).join(' ') +
        (deleting ? ' permanently deleted.' : row.active ? ' marked inactive.' : ' reactivated.'))
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally {
      setBusy(false)
    }
  }
  return <details><summary>Employee status<SectionHint title="Employee status"/></summary>
    <form onSubmit={event => change(event)}>
      {row.active ? <div className="filterbar">
        <label className="select-control">Reason for deactivation<input value={reason} maxLength={8000}
          onChange={event => setReason(event.target.value)} /></label>
        {eligible && <><span>{row.assignment_count} active stores · {row.inactive_store_count} inactive stores · {row.area_count} map areas</span>
          <label><input type="checkbox" checked={unassign} onChange={event => { setUnassign(event.target.checked); setConfirm(false) }} />
            Unassign this employee’s {row.role} stores</label>
          {unassign && <label><input type="checkbox" required checked={confirm} onChange={event => setConfirm(event.target.checked)} />
            Confirm clearing {row.role} assignments on active and inactive stores and retiring the employee’s {row.role} map areas</label>}
        </>}
      </div> : <p>Inactive reason {row.inactive_reason || 'Unavailable'}</p>}
      {error && <p role="alert">{error}</p>}
      <Button type="submit" variant="primary" disabled={busy || (unassign && !confirm)}>{label}</Button>
    </form>
    {!row.active && (row.related_records_count > 0 ? <p>{row.related_records_count} related records. Keep this employee inactive to preserve their history.</p>
        : <form className="filterbar" onSubmit={event => change(event, true)}>
          <label className="select-control">Type DELETE to confirm permanent deletion<input value={deleteConfirmation}
            onChange={event => setDeleteConfirmation(event.target.value)} /></label>
          <Button type="submit" disabled={busy || deleteConfirmation !== 'DELETE'}>Permanently delete employee</Button>
        </form>)}
  </details>
}

function ProfileFields({ onClose, data, path, lookupPath, onExpired, onSaved, mapRole, guide }) {
  const row = data.employee
  const suggested = !row && (guide === 'pmt' ? 'PMT' : guide === 'calibration' ? 'Calibration' : '')
  const [role, setRole] = useState(row?.role || mapRole || (data.roles.includes(suggested) && suggested) || 'Brand Enhancement')
  const [missingName, setMissingName] = useState(false)
  const [team, setTeam] = useState(String(row?.team_id ?? ''))
  const [store, setStore] = useState(String(row?.drop_ship_store_id ?? ''))
  const [lat, setLat] = useState(row?.home_latitude ?? '')
  const [lon, setLon] = useState(row?.home_longitude ?? '')
  const [active, setActive] = useState(row?.active ?? true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function save(event) {
    event.preventDefault()
    const values = Object.fromEntries(new FormData(event.currentTarget))
    const lookup = event.nativeEvent.submitter?.value === 'locate'
    const name = [values.first_name.trim(),values.last_name.trim()].filter(Boolean).join(' ')
    if (!lookup && !name) {
      setError('')
      setMissingName(true)
      event.currentTarget.elements.first_name.focus()
      return
    }
    setBusy(true)
    setError('')
    try {
      const address = Object.fromEntries(Object.keys(location).map(key => [key.slice(5), values[key]]))
      const auto = values.geocode === 'on' && lat === '' && lon === '' && Object.values(address).some(value => value.trim())
      if (lookup || auto) {
        try {
          const found = await post(lookupPath, address)
          setLat(found.latitude); setLon(found.longitude)
          values.home_latitude = found.latitude
          values.home_longitude = found.longitude
        } catch (failure) {
          if (lookup || failure.status !== 400) throw failure
        }
      }
      if (lookup) return
      await api(path, { method: row ? 'PATCH' : 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
        ...values, role, map_profile: Boolean(mapRole), team_id: role === 'Brand Enhancement' ? team : '', drop_ship_store_id: store, active, version: row?.updated_at,
      }) })
      onSaved(mapRole ? undefined : <><strong>Employee saved.</strong> {name} · {role} · {active?'Active':'Inactive'}
        {guide==='bet' && active && !team && ' · Open Teams to pair active employees before assigning BET stores.'}</>)
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally {
      setBusy(false)
    }
  }
  return <form className="employee-fields" onSubmit={save}>
    <h3>Employee information</h3>
    <p className="field-guidance">Enter a first or last name and check the role. {role==='PMT' && 'The monthly target is used when planning PMT visits.'}</p>
    {missingName && <p className="field-error" role="alert">Enter a first or last name to save this employee.</p>}
    <div className="filterbar" onInput={event=>{
      if (['first_name','last_name'].includes(event.target.name) && event.target.value.trim()) setMissingName(false)
    }}>
      <Inputs fields={identity} row={row} />
      <Select label="Role" value={role} options={data.roles} onChange={setRole} disabled={Boolean(mapRole)} />
      {role === 'Brand Enhancement' && <Select label="Team" value={team} onChange={setTeam}
        options={[{ label: 'No team', value: '' }, ...data.teams]} />}
      <label hidden={role!=='PMT'} className="select-control">Monthly PMT store target<input name="monthly_pmt_store_target" type="number" min="1" max="100"
        defaultValue={row?.monthly_pmt_store_target ?? 10} disabled={role!=='PMT'} required /></label>
      {role!=='PMT' && <input type="hidden" name="monthly_pmt_store_target" value={row?.monthly_pmt_store_target ?? 10}/>}
    </div>
    {role === 'Calibration' && <>
      <h3>Calibration routing base</h3>
      <div className="filterbar">
        <Inputs fields={{ base_city: 'Main nearby city', base_state: 'Main city state' }} row={row} />
      </div>
      <p className="thresholds">Area splits use this city first. Leave both fields empty to use the home city.</p>
    </>}
    <h3>Home location</h3>
    <p className="field-guidance">Optional for saving. For routing, enter an address and look up its coordinates or enter both coordinates directly.</p>
    <div className="filterbar">
      <Inputs fields={location} row={row} />
      <label className="select-control">Home latitude<input name="home_latitude" type="number" step="any" min="-90" max="90"
        value={lat} onChange={event => setLat(event.target.value)} /></label>
      <label className="select-control">Home longitude<input name="home_longitude" type="number" step="any" min="-180" max="180"
        value={lon} onChange={event => setLon(event.target.value)} /></label>
      <Button type="submit" value="locate" formNoValidate disabled={busy}>Find home coordinates</Button>
      <label><input type="checkbox" name="geocode" defaultChecked={!row} /> Look up missing coordinates on save</label>
    </div>

    <div className="filterbar">
      {!row && <label><input type="checkbox" checked={active} onChange={event => setActive(event.target.checked)} /> Active employee</label>}
      {!active && <label className="select-control">Inactive reason<input name="inactive_reason" defaultValue={row?.inactive_reason ?? ''} /></label>}
    </div>
    <details className="extra-tools">
      <summary>Additional information · contact, equipment and notes</summary>
    <h3>Contact and equipment</h3>
    <div className="filterbar">
      <Inputs fields={contact} row={row} />
      <label className="select-control">Hire date<input name="hire_date" type="date" defaultValue={row?.hire_date || ''} /></label>
      <Select label="Drop ship store" value={store} onChange={setStore}
        options={[{ label: 'No drop ship store', value: '' }, ...data.stores]} />
    </div>
    <div className="filterbar">
      <label className="select-control">Employee notes<textarea name="notes" defaultValue={row?.notes ?? ''} /></label>
    </div>
    </details>
    <div className="download-row">
      <Button type="button" disabled={busy} onClick={onClose}>Cancel</Button>
      <Button type="submit" variant="primary" data-saving={busy || undefined} disabled={busy}>{busy ? 'Working…' : 'Save employee'}</Button>
    </div>
    {error && <p role="alert">{error}</p>}
  </form>
}
