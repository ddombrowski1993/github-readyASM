import {useDraftGuard} from './draftGuard'
import React, { useRef, useState } from 'react'
import { AlertTriangle, CalendarDays, Store, Users } from 'lucide-react'
import { Button, Panel, Select, Stat } from './ui'
import { api } from './live'
import { Grid, Pager } from './workflows'

const fields = {
  technician_name: 'Technician', store_number: 'Store number', schedule_date: 'Schedule date',
  schedule_month: 'Month if no date', sequence_number: 'Stop or sequence', status: 'Status', notes: 'Notes',
}

export default function PmtScheduleImport({ workspace, onExpired, onSaved, handoff, onPending }) {
  const initialFile = handoff?.file
  const fileInput = useRef(null)
  const [file, setFile] = useState(initialFile || null)
  const [review, setReview] = useState(null)
  const [options, setOptions] = useState(handoff ? { sheet: handoff.sheet } : {})
  const [saved, setSaved] = useState(null)
  const [accept, setAccept] = useState(false)
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [dirty, setDirty] = useState(false)
  const [page, setPage] = useState(1)
  React.useEffect(()=>{onPending(!!file); return ()=>onPending(false)}, [file,onPending])
  function change(next) {
    setOptions(next); setConfirmed(false); setAccept(false); setDirty(true); setError(''); setPage(1)
  }
  useDraftGuard(()=>!!file)
  function discard() {
    if (!window.confirm('Discard this schedule workbook, mappings and preview?')) return
    change({}); setFile(null); setReview(null); setSaved(null)
    fileInput.current.value = ''
  }
  async function send(save, params = options) {
    setBusy(true); setError(''); setConfirmed(false)
    try {
      const suffix = file.name.split('.').pop().toLowerCase()
      const input = save ? { ...params, confirm: true, signature: review.signature, acceptWarnings: accept } : { ...params }
      if (file === initialFile) input.assignment = params.sheet === handoff.sheet ? handoff.assignment : {}
      const result = await api('workspaces/' + workspace + '/pmt-schedule-import?name=schedule.' + encodeURIComponent(suffix), {
        method: 'POST', body: file, headers: {
          'Content-Type': 'application/octet-stream', 'X-PMT-Options': encodeURIComponent(JSON.stringify(input)),
        },
      })
      if (save) {
        if (fileInput.current) fileInput.current.value = ''
        setReview(null); setSaved(result); setFile(null); setOptions({}); onSaved(result.run_id)
      } else {
        change({ sheet: result.sheet, header_row: result.header_row, mapping: result.mapping, title: result.title })
        setReview(result); setDirty(false)
      }
    } catch (problem) {
      setDirty(true)
      if (problem.status === 401) onExpired()
      else setError(problem.message)
    } finally { setBusy(false) }
  }
  const warnings = review?.problems || []
  const ready = review && !dirty && review.ready > 0
  return <Panel title="Import an existing PMT schedule" help="Use this for visits already planned outside Field Planner. Map the store, technician and month or date. Review conflicts across the release cycle. For example, check a March visit against February before confirming a new run. Ownership stays unchanged." subtitle="Create a separate published run from Excel or CSV. Store ownership stays unchanged.">
    {file && file === initialFile && <p>Using the assignment workbook · {file.name} · {options.sheet}</p>}
    <div className="filterbar">
      <label className="select-control">Schedule workbook<input ref={fileInput} type="file"
        onClick={event=>{if(file && !window.confirm('Replace the current workbook and its mappings?')) event.preventDefault()}}
        accept=".xlsx,.xlsm,.xls,.csv"
        disabled={busy} onChange={e => {
          setFile(e.target.files[0] || null); change({}); setReview(null); setSaved(null)
        }} /></label>
      {file && file !== initialFile && <label className="select-control">Schedule header row<input type="number" min="1" max="30"
        value={options.header_row ?? 1} disabled={busy} onChange={e => change({ sheet: options.sheet,
          header_row: e.target.value === '' ? '' : Number(e.target.value), title: options.title })} /></label>}
      {file && <Button disabled={busy} onClick={discard}>Discard schedule workbook</Button>}
      <Button variant="primary" disabled={busy || !file} onClick={() => send(false)}>{busy ? 'Processing…' : 'Preview schedule file'}</Button>
    </div>
    {error && <p role="alert">{error}</p>}
    {saved && <p role="status">Imported {saved.title} · run #{saved.run_id} · {saved.created} stops. Review it in Manage published routes.</p>}
    {review && <>
      <div className="filterbar">
        <Select label="Schedule sheet" value={options.sheet} disabled={busy} options={review.sheets}
          onChange={sheet => { change({ sheet }); send(false, { sheet }) }} />
        {!dirty && <strong>{review.total.toLocaleString()} source rows</strong>}
      </div>
      {options.mapping && review.columns.length > 0 && <details open={!!review.missing || undefined}><summary>Match workbook columns</summary>
        <div className="filterbar">{Object.entries(fields).map(([key, label]) =>
          <Select key={key} label={label} disabled={busy} value={options.mapping[key] || ''}
            options={[{ value: '', label: 'Not mapped' }, ...review.columns]}
            onChange={value => change({ ...options, mapping: { ...options.mapping, [key]: value } })} />)}
        </div>
      </details>}
      <label className="select-control">Imported schedule run name<input maxLength={200} disabled={busy} value={options.title || ''}
        placeholder="Automatic from schedule dates" onChange={e => change({ ...options, title: e.target.value })} /></label>
      {dirty ? <p>Preview the file again to verify your changes.</p> : review.missing ? <p role="alert">{review.missing}</p> : <>
        <div className="stats-grid">
          <Stat label="Matched rows" value={review.ready} icon={CalendarDays} tone="green" />
          <Stat label="Technicians" value={review.technicians ?? 0} icon={Users} tone="teal" />
          <Stat label="Stores" value={review.stores ?? 0} icon={Store} tone="blue" />
          <Stat label="Warnings" value={warnings.length} icon={AlertTriangle} tone="orange" />
        </div>
        {!!warnings.length && <>
          <h3>Import warnings and skipped rows</h3>
          <Grid rows={warnings.slice((page - 1) * 25, page * 25)} columns={{ Row: 'File row', Problem: 'Problem', Value: 'Value' }} />
          {warnings.length > 25 && <Pager total={warnings.length} page={page} setPage={setPage} />}
        </>}
        {ready && <>
          <h3>Schedule preview · first {review.rows.length} stops</h3>
          <Grid rows={review.rows.map(row => ({ ...row, date: row.month_only ? 'Month only' : row.schedule_date.slice(0, 10) }))}
            columns={{ technician: 'Technician', month: 'Month', date: 'Date', sequence_number: 'Stop', store_number: 'Store',
              city: 'City', state: 'State', status: 'Status', notes: 'Notes' }} />
          {review.blocked.length ? <div role="alert"><h3>Resolve these issues before import</h3>
            {review.blocked.map((issue, index) => <p key={index}>{issue}</p>)}</div> : <>
            {!!warnings.length && <label className="checkbox-row"><input type="checkbox" checked={accept} disabled={busy}
              onChange={e => { setConfirmed(false); setAccept(e.target.checked) }} />I reviewed the warnings and skipped rows</label>}
            <label className="checkbox-row"><input type="checkbox" checked={confirmed} disabled={busy || (!!warnings.length && !accept)}
              onChange={e => setConfirmed(e.target.checked)} />Publish these matched stops as a new PMT schedule</label>
            <Button variant="primary" disabled={busy || !confirmed} onClick={() => send(true)}>Import and publish schedule</Button>
          </>}
        </>}
      </>}
    </>}
  </Panel>
}
