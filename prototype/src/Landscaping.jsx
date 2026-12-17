import {SectionHint} from './ContextHelp'
import {catalogSections, SectionActions, SectionCenter} from './SectionExports'
import { useDraftGuard } from './draftGuard'
import React, { useState } from 'react'
import { Download, MapPin } from 'lucide-react'
import GeographicMap, { located } from './GeographicMap'
import { api, Pending, post, useResource } from './live'
import { Button, Panel, Select, Stat } from './ui'
import { Grid, Pager } from './workflows'

const initial = { vendor: '', state: '', market: '', status: '', territories: true, labels: true, unassigned: true }
const describe = row => [row.address, [row.city, row.state, row.zip].filter(Boolean).join(' '),
  row.vendor_label, row.landscaping_schedule]
const vendorColor = row => row.color

// Only non-identifying map controls travel between interfaces.
function mapSettings(view) {
  const parts = /^(all|assigned|unassigned)-(all|[A-Z]{2})-([01]{4})$/.exec(view || '')
  if (!parts) return { ...initial, dots: true }
  const [, status, state, flags] = parts
  return { ...initial, status: status === 'all' ? '' : status, state: state === 'all' ? '' : state,
    dots: flags[0] === '1', territories: flags[1] === '1', labels: flags[2] === '1', unassigned: flags[3] === '1' }
}

export default function Landscaping({ workspace, onExpired, initialView, rememberView }) {
  const { dots: initialDots, ...settings } = mapSettings(initialView)
  const [filters, setFilters] = useState(settings)
  const [query, setQuery] = useState('')
  const [input, setInput] = useState('')
  const unapplied = query !== input.trim()
  const [dots, setDots] = useState(initialDots)
  const flags = [dots, filters.territories, filters.labels, filters.unassigned].map(Number).join('')
  const state = /^[A-Z]{2}$/.test(filters.state) ? filters.state : 'all'
  const view = query ? '' : [filters.status || 'all', state, flags].join('-')
  React.useEffect(() => rememberView?.(view), [view, rememberView])
  const [page, setPage] = useState(1)
  const [editing, setEditing] = useState(null)
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  useDraftGuard(() => dirty || saving)
  function discardEdit() {
    return !dirty || window.confirm('Discard unsaved landscaping changes for store ' + editing.store_number + '?')
  }
  function finishEdit(refresh = false) {
    setEditing(null)
    setDirty(false)
    if (refresh) setRevision(value => value + 1)
  }
  const [revision, setRevision] = useState(0)
  const base = 'workspaces/' + workspace + '/landscaping'
  const path = base + '?' + new URLSearchParams({ ...filters, q: query, revision })
  const { data, error } = useResource(path, onExpired)
  const change = (key, value) => { setFilters(current => ({ ...current, [key]: value })); setPage(1) }
  const columns = { 'Landscaping Vendor': 'Vendor', Stores: 'Stores', '% of Landscaping Stores': 'Share of stores' }
  const largest = data?.summary.find(row => row['Landscaping Vendor'] !== 'Unassigned')
  const scoped = Object.fromEntries(new URLSearchParams({...filters, q:query}))
  const action = id => <SectionActions id={id} workspace={workspace} filters={scoped}
    title={catalogSections('landscaping')[id]} disabled={!data || unapplied}/>
  return <><h1>Landscaping</h1><p>Find a store or vendor and check coverage before importing or correcting vendor assignments.</p>
    <details className="panel"><summary>Import landscaping assignments<SectionHint title="Import landscaping assignments"/></summary>
      <LandscapingImport path={base + '/import'} onExpired={onExpired} onSaved={() => {
        setPage(1); setRevision(value => value + 1)
      }} />
    </details>
    {data && <div className="stats service-metrics">{[
      ['Total stores', data.total, 'blue'], ['Vendors', data.vendors, 'teal'], ['Assigned', data.assigned, 'green'],
      ['Unassigned', data.total - data.assigned, 'orange'], ['Largest vendor', largest?.Stores ?? 'None', 'violet', largest?.['Landscaping Vendor'] ?? (data.total ? 'No assigned vendor' : 'No matching stores')],
    ].map(([label, value, tone, detail]) => <Stat key={label} label={label} value={value} icon={MapPin} tone={tone} detail={detail} />)}</div>}
    <Panel title="Landscaping assignments" action={action('landscaping.assignments')}>
      {data && filters.state && !data.choices.state.includes(filters.state) &&
        <p role="alert">State {filters.state} is unavailable. <Button onClick={() => change('state', '')}>Show all states</Button></p>}
      <div className="filterbar form-fields">
        {Object.entries({ vendor: 'Landscaping vendor', state: 'State', market: 'Market' }).map(([key, label]) =>
          <Select label={label} key={key} value={filters[key]} onChange={value => change(key, value)}
            options={[{ value: '', label: 'All' }, ...(data?.choices[key] ?? [])]} />)}
        <Select label="Assignment status" value={filters.status} onChange={value => change('status', value)}
          options={[{ value: '', label: 'All' }, { value: 'assigned', label: 'Assigned' }, { value: 'unassigned', label: 'Unassigned' }]} />
      </div>
      <form className="filterbar form-fields" onSubmit={event => {
        event.preventDefault(); setQuery(input.trim()); setPage(1)
      }}>
        <label className="select-control">Find store on map<input name="store" maxLength={120}
          value={input} onChange={event => setInput(event.target.value)} /></label>
        <Button type="submit">Find store</Button>
        <Button type="button" onClick={() => { setInput(''); setQuery(''); setPage(1) }}>Clear search</Button>
      </form>
      <div className="filterbar form-fields">
        <label><input type="checkbox" checked={dots || !!query} disabled={!!query} onChange={event => setDots(event.target.checked)} /> Store dots</label>
        {Object.entries({ territories: 'Vendor territory shading', labels: 'Vendor labels', unassigned: 'Unassigned stores' })
          .map(([key, label]) => <label key={key}><input type="checkbox" checked={filters[key]}
            onChange={event => change(key, event.target.checked)} /> {label}</label>)}
        {unapplied && <span role="status">Apply or clear your store search before downloading.</span>}
        {data && !unapplied && ['csv', 'xlsx'].map(format => <a key={format} className="button secondary" href={'/api/' + path + '&format=' + format}>
          <Download size={16} />{format === 'xlsx' ? 'Excel' : 'CSV'}</a>)}
      </div>
      {query && <p>Store search includes all active stores in this workspace. Comparison opens the full map.</p>}
      {!query && (filters.vendor || filters.market || (filters.state && state === 'all')) &&
        <p>Vendor, market and custom state names stay private to this view.</p>}
      {editing && <AssignmentForm key={editing.id} row={editing} vendors={editing.vendors}
        path={base + '/' + editing.id} onExpired={onExpired} busy={saving} setBusy={setSaving}
        onChange={setDirty} onClose={reload => { if (discardEdit()) finishEdit(reload) }}
        onSaved={() => finishEdit(true)} />}
      {data ? <>
        {data.stores.some(located) ? <GeographicMap title="Landscaping territory map" stores={data.stores} areas={data.areas}
          describe={describe} colorFor={vendorColor} showMarkers={dots || !!query} fitKey={path} />
          : <p>No stores with coordinates match this view.</p>}
        <ul className="filterbar" aria-label="Vendor map legend">{data.legend.map(row => <li key={row['Landscaping Vendor']}>
          <span style={{ color: row.color }} aria-hidden="true">● </span>{row['Landscaping Vendor']} ({row.Stores})
        </li>)}</ul>
        <Grid id="id" rows={data.stores.slice((page - 1) * 25, page * 25)} columns={{ store_number: 'Store', address: 'Address',
          city: 'City', state: 'State', market: 'Market', vendor_label: 'Vendor', landscaping_schedule: 'Landscaping schedule' }}
          action={row => <Button disabled={unapplied || saving} onClick={() => {
            if (editing?.id === row.id || !discardEdit()) return
            setDirty(false)
            setEditing({...row, vendors:data.choices.vendor})
          }}>Edit store {row.store_number}</Button>} />
        <Pager page={page} total={data.stores.length} setPage={setPage} />
      </> : <Pending error={error} />}
    </Panel>
    {data && <Panel title="Vendor overview" action={action('landscaping.vendors')}><Grid rows={data.summary} columns={columns} id="Landscaping Vendor" /></Panel>}
    {data && !unapplied && <SectionCenter context="landscaping" workspace={workspace} filters={scoped} sections={catalogSections('landscaping')}/>}
  </>
}

const mappingLabels = { store_number: 'Store number', landscaping_vendor: 'Landscaping vendor',
  landscaping_schedule: 'Landscaping schedule', address: 'Address', city: 'City', state: 'State', zip: 'ZIP' }
const diagnosticColumns = {
  'Raw Uploaded Store Number': 'Uploaded number', 'Normalized Uploaded Store Number': 'Normalized number',
  'Landscaping Vendor': 'Vendor', 'Address From Upload': 'Uploaded address', 'City From Upload': 'Uploaded city',
  'State From Upload': 'Uploaded state', Reason: 'Reason',
}

function LandscapingImport({ path, onExpired, onSaved }) {
  const [file, setFile] = useState(null)
  const [mappings, setMappings] = useState({})
  const [sheets, setSheets] = useState(null)
  const [sheet, setSheet] = useState('')
  const [mapping, setMapping] = useState({})
  const [preview, setPreview] = useState(null)
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useDraftGuard(() => busy || (!!file && !result))
  function discardUpload() {
    return !file || !!result || window.confirm('Discard the landscaping workbook and its mappings?')
  }
  function replaceFile(next) {
    if (!discardUpload()) return
    setFile(next); setMappings({}); setSheets(null); setSheet(''); setMapping({}); setPreview(null); setResult(null); setError('')
  }
  async function send(stage) {
    if (busy) return
    setBusy(true)
    setError('')
    const params = new URLSearchParams({ stage, name: file.name, sheet, mapping: JSON.stringify(mapping) })
    if (stage === 'apply') params.set('token', preview.token)
    try {
      const data = await api(path + '?' + params, {
        method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file,
      })
      if (stage === 'scan') {
        const first = Object.keys(data.sheets)[0]
        setSheets(data.sheets); setSheet(first); setMapping(data.sheets[first].mapping); setPreview(null)
      } else if (stage === 'preview') setPreview(data)
      else { setResult(data); setPreview(null); onSaved() }
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else {
        if (failure.status === 409) setPreview(null)
        setError(failure.message)
      }
    } finally {
      setBusy(false)
    }
  }
  return <>
    <div className="filterbar form-fields">
      <label className="select-control">Landscaping workbook<input type="file" accept=".xlsx,.xls,.xlsm,.csv" disabled={busy}
        onChange={event => {
          const next = event.target.files[0]
          event.target.value = ''
          if (next) replaceFile(next)
        }} /></label>
      {file && <span>Selected workbook · {file.name}</span>}
      {file && !result && <Button disabled={busy} onClick={() => replaceFile(null)}>Cancel landscaping import</Button>}
      <Button disabled={!file?.size || busy || !!sheets} onClick={() => send('scan')}>Detect worksheets</Button>
    </div>
    {sheets && <div className="filterbar form-fields">
      <Select label="Workbook sheet" value={sheet} options={Object.keys(sheets)} disabled={busy}
        onChange={value => { setMappings(previous => ({ ...previous, [sheet]:mapping }))
          setSheet(value); setMapping(Object.hasOwn(mappings,value) ? mappings[value] : sheets[value].mapping); setPreview(null) }} />
      <p>Header row {sheets[sheet].header} · {sheets[sheet].rows} rows</p>
      {Object.entries(mappingLabels).map(([key, label]) =>
        <Select key={key} label={'Column for ' + label} value={mapping[key] ?? ''} disabled={busy}
          options={[{ value: '', label: 'Unmapped' }, ...sheets[sheet].columns]}
          onChange={value => { setMapping(previous => ({ ...previous, [key]: value })); setPreview(null) }} />)}
      <Button disabled={busy || !mapping.store_number || !mapping.landscaping_vendor}
        onClick={() => send('preview')}>Preview assignments</Button>
    </div>}
    {error && <p role="alert">{error}</p>}
    {preview && <>
      <ImportCounts counts={preview.summary} labels={{
        uploaded_rows: 'Uploaded rows', rows_with_vendor: 'Rows with vendor', unique_stores: 'Unique stores',
        matched_stores: 'Matched stores', unmatched_stores: 'Unmatched stores', landscaping_vendors: 'Vendors',
        duplicate_store_rows_skipped: 'Duplicate stores', blank_store_rows: 'Blank store numbers',
        invalid_store_rows: 'Invalid store numbers', blank_vendor_rows: 'Blank vendors',
      }} />
      <p>Blank vendors preserve current assignments.</p>
      <ImportIssues key={preview.token} rows={preview.rows} columns={{ Store: 'Store',
        'Current vendor': 'Current vendor',
        'Current schedule': 'Current schedule', 'Landscaping Schedule': 'Uploaded schedule',
        'Match Status': 'Match', Location: 'Location', ...diagnosticColumns,
        'Landscaping Vendor': 'Uploaded vendor' }} />
      {!!preview.unmatched.length && <details open><summary>Unmatched store diagnostics</summary>
        <ImportIssues key={preview.token} rows={preview.unmatched} columns={diagnosticColumns} />
      </details>}
      <Button variant="primary" disabled={busy || !preview.rows.length} onClick={() => send('apply')}>Import landscaping workbook</Button>
    </>}
    {result && <Panel title="Last import">
      <ImportCounts counts={result} labels={{ matched_stores: 'Matched stores', updated_assignments: 'Updated assignments',
        unchanged_assignments: 'Unchanged', new_vendors_created: 'New vendors', unmatched_stores: 'Unmatched',
        blank_vendor_rows: 'Blank vendors ignored' }} />
      {!!result.unmatched.length && <details open><summary>Unmatched stores from last import</summary>
        <ImportIssues rows={result.unmatched} columns={Object.fromEntries(Object.keys(result.unmatched[0]).map(key => [key, key]))} />
      </details>}
    </Panel>}
  </>
}

function ImportCounts({ counts, labels }) {
  return <div className="stats">{Object.entries(labels).map(([key, label]) =>
    <Stat key={key} icon={MapPin} label={label} value={counts[key]} tone="blue" />)}
  </div>
}

function ImportIssues({ rows, columns }) {
  const [page, setPage] = useState(1)
  return <><Grid rows={rows.slice((page - 1) * 25, page * 25)} columns={columns} />
    {rows.length > 25 && <Pager page={page} total={rows.length} setPage={setPage} allowJump />}
  </>
}

function AssignmentForm({ row, vendors, path, onExpired, onClose, onSaved, onChange, busy, setBusy }) {
  const [stale, setStale] = useState(false)
  const [error, setError] = useState('')
  async function save(event) {
    event.preventDefault()
    if (busy || stale) return
    const fields = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    try {
      await post(path, { version: row.version, vendor: fields.get('new_vendor').trim() || fields.get('vendor'), schedule: fields.get('schedule') })
      onSaved()
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else {
        if (failure.status === 409) setStale(true)
        setError(failure.message)
      }
    } finally {
      setBusy(false)
    }
  }
  return <Panel title={'Landscaping assignment for store ' + row.store_number} action={<Button disabled={busy} onClick={() => onClose(false)}>Close</Button>}>
    <details open><summary>Edit landscaping assignment</summary>
    <form onChange={event => {
      const fields = new FormData(event.currentTarget)
      onChange(!!fields.get('new_vendor') || fields.get('vendor') !== (row.landscaping_vendor ?? '') ||
        fields.get('schedule') !== (row.landscaping_schedule ?? ''))
    }} onSubmit={save}>
      <fieldset className="filterbar form-fields" disabled={busy}>
      <label className="select-control">Assigned vendor<select aria-label="Assigned vendor" name="vendor" defaultValue={row.landscaping_vendor}>
        <option value="">Unassigned</option>
        {vendors.filter(vendor => vendor !== 'Unassigned').map(vendor => <option key={vendor}>{vendor}</option>)}
      </select></label>
      <label className="select-control">New vendor name<input name="new_vendor" maxLength={180} /></label>
      <label className="select-control">Landscaping schedule<input name="schedule" maxLength={180}
        defaultValue={row.landscaping_schedule ?? ''} /></label>
      <Button type="submit" disabled={busy || stale} variant="primary">Save landscaping assignment</Button>
      </fieldset>
    </form>
    </details>
    {error && <p role="alert">{error}</p>}
    {stale && <Button onClick={() => onClose(true)}>Reload assignment</Button>}
  </Panel>
}
