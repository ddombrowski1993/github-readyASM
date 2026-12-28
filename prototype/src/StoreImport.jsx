import {ImportOwnership} from './AsmReview'
import {SectionHint} from './ContextHelp'
import {PreferenceOwner, preference, remember} from './preferences'
import {useDraftGuard} from './draftGuard'
import React, { useRef, useState } from 'react'
import { CirclePlus, Copy, FilePenLine, SkipForward } from 'lucide-react'
import { api, post, useResource } from './live'
import { Button, focusTask, Panel, SavedNotice, Select, Stat } from './ui'
import { Pager } from './RecordTable'

const labels = { zip: 'ZIP', assigned_pmt: 'Assigned PMT', assigned_brand: 'Assigned Brand Enhancement',
  pmt_team: 'PMT team', brand_team: 'Brand Enhancement team', calibration_team: 'Calibration team',
  assigned_calibration: 'Assigned Calibration' }
const label = key => labels[key] || key.replace(/^./, char => char.toUpperCase()).replaceAll('_', ' ')

function PreviewTable({ rows }) {
  if (!rows.length) return null
  const columns = Object.keys(rows[0])
  return <div className="table-wrap"><table><thead><tr>
    {columns.map(column => <th key={column} scope="col">{label(column)}</th>)}
  </tr></thead><tbody>{rows.map((row, index) => <tr key={index}>
    {columns.map(column => <td key={column}>{row[column]}</td>)}
  </tr>)}</tbody></table></div>
}

function ImportResults({ result, employees }) {
  const messages = [...result.errors, ...result.review]
  const prefix = employees ? 'home_' : ''
  const missing = result[prefix+'coordinates_still_missing']
  const metrics = [
    ['coordinates_from_upload', 'Coordinates from file'], ['coordinates_geocoded', 'Coordinates found'],
    ['coordinates_still_missing', 'Missing coordinates'], ['addresses_from_coordinates', 'Addresses found'],
    ['addresses_still_missing', 'Addresses unresolved'],
  ]
  return <section aria-label="Import results">
    <SavedNotice attention={result.errors.length>0}><strong>{employees?'Employee':'Store'} import {result.errors.length?'finished with errors':'complete'}</strong>
      <p>{result.created} created, {result.updated} updated, {employees ? result.inactive + ' inactive, ' :
        result.deactivated + ' deactivated, '}{result.skipped} skipped. {result.errors.length} {result.errors.length===1?'error':'errors'} · {result.review.length} {result.review.length===1?'review note':'review notes'}</p>
      {!!missing && <p>Missing coordinates for {missing} {missing===1?'record':'records'}. Check locations before mapping.</p>}
    </SavedNotice>
    <div className="stats">
      <Stat icon={CirclePlus} tone="mint" label="Created" value={result.created} />
      <Stat icon={FilePenLine} tone="violet" label="Updated" value={result.updated} />
      <Stat icon={SkipForward} tone="orange" label="Skipped" value={result.skipped} />
      <Stat icon={Copy} tone="orange" label="Duplicates" value={result.duplicates ?? 'Unavailable'} />
    </div>
    <details className="import-details" open={result.errors.length>0}><summary>Import details</summary>
      <div className="filterbar">
        {employees && <span>Active employees in file · {result.active}</span>}
        {metrics.map(([key, name]) => <span key={key}>{name} · {result[prefix + key] ?? 'Unavailable'}</span>)}
      </div>
      {messages.length > 0 && <ul>{messages.map((message, index) => <li key={index}>{message}</li>)}</ul>}
    </details>
  </section>
}

function RecoverLibrary({ base, busy, setBusy, onExpired, refresh, setMessage }) {
  const [review, setReview] = useState(null)
  const [confirmed, setConfirmed] = useState(false)
  const [page, setPage] = useState(1)
  const [failure, setFailure] = useState('')
  const input = useRef(null)
  async function recover(apply) {
    setBusy(true); setFailure(''); setMessage(''); setConfirmed(false); setPage(1)
    try {
      const source = input.current.files[0]
      if (!source || source.size > 5 * 1024 * 1024) throw new Error('Choose a backup up to 5 MB.')
      const backup = JSON.parse(await source.text())
      const result = await post(base + '/patterns/recover', {backup, confirm:apply, signature:review?.signature})
      if (!apply) return setReview(result)
      setReview(null)
      input.current.value = ''
      setMessage(result.restored + (result.restored === 1 ? ' mapping' : ' mappings') +
        ' restored. No existing mappings or directory records changed.')
      refresh()
    } catch (err) {
      if (err.status === 401) return onExpired()
      setReview(null)
      setFailure(err instanceof SyntaxError ? 'Choose a valid JSON mapping backup.' : err.message)
    } finally { setBusy(false) }
  }
  return <details>
    <summary>Restore missing mappings to this workspace</summary>
    <p>Review a private backup from this directory. Existing names are protected. No workbook is needed.</p>
    <div className="filterbar">
      <label className="select-control">Saved mappings file<input ref={input} type="file" accept=".json" disabled={busy}
        onChange={() => { setReview(null); setConfirmed(false); setFailure(''); setMessage('') }} /></label>
      <Button disabled={busy} onClick={() => recover(false)}>Review saved mappings</Button>
    </div>
    {failure && <p role="alert">{failure}</p>}
    {review && <>
      <PreviewTable rows={review.rows.slice((page-1)*25, page*25)} />
      {review.rows.length > 25 && <Pager page={page} total={review.rows.length} setPage={setPage} allowJump />}
      {review.missing ? <div className="filterbar">
        <label><input type="checkbox" disabled={busy} checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />
          Confirm restoring {review.missing} missing {review.missing === 1 ? 'mapping' : 'mappings'}</label>
        <Button variant="primary" disabled={busy || !confirmed} onClick={() => recover(true)}>Restore missing mappings</Button>
      </div> : <p>All names already exist. No changes needed.</p>}
    </>}
  </details>
}

export default function StoreImport({ workspace, onExpired, onClose, onImported, onRequested, onStorage, employees = false }) {
  const record = employees ? 'employee' : 'store'
  const title = employees ? 'Employee' : 'Store'
  const base = 'workspaces/' + workspace + '/' + record + '-import'
  const fileInput = useRef(null)
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const reviewStart = useRef(null)
  React.useEffect(()=>{
    if (preview) focusTask(reviewStart.current)
  },[!!preview])
  const [mapping, setMapping] = useState({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState(null)
  const owner=React.useContext(PreferenceOwner)
  const storage=base+'/pending'
  const [pending,setPending]=useState(()=>preference(owner,storage))
  const [receipt,setReceipt]=useState(null)
  const retry=useRef(preference(owner,storage+'/retry'))
  function track(id) {
    const stored=remember(owner,storage,id)
    if(id && !stored) setError('Browser storage is unavailable. Stay here until the import is confirmed so you can check its result.')
    setPending(id)
  }
  async function reconcile() {
    setBusy(true)
    setError('')
    try {
      const response=await api(base+'/result',{headers:{'X-Import-Attempt':pending}})
      if(!Object.hasOwn(response,'receipt')) throw new Error('Import status unavailable.')
      if(response.receipt) {
        setReceipt(response.receipt)
        retry.current=null
        remember(owner,storage+'/retry',null)
        onImported()
        track(null)
      } else {
        setError('No committed import found for this attempt. Review the directory and scan again before retrying.')
        retry.current=pending
        remember(owner,storage+'/retry',pending)
        setPreview(null)
        track(null)
      }
    } catch(failure) {
      if(failure.status===401) onExpired()
      else setError(failure.message)
    } finally { setBusy(false) }
  }
  useDraftGuard(()=>Boolean(file && !result && !receipt))
  const [mode, setMode] = useState('fill_missing')
  const [replace, setReplace] = useState(false)
  const [confirmReplace, setConfirmReplace] = useState(false)
  const [clearBlanks, setClearBlanks] = useState(false)
  const [createEmployees, setCreateEmployees] = useState(true)
  const [geocode, setGeocode] = useState(false)
  const [defaultRole, setDefaultRole] = useState('')
  const [pattern, setPattern] = useState('')
  const [patternName, setPatternName] = useState('')
  const [patternRevision, setPatternRevision] = useState(0)
  const [patternNotice, setPatternNotice] = useState('')
  const [recoveryNotice, setRecoveryNotice] = useState('')
  const [backup, setBackup] = useState(null)
  const [backupName, setBackupName] = useState('')
  const { data: library, error: patternError } = useResource(base + '/patterns?details=1&rev=' + patternRevision, onExpired)
  const patterns = library?.patterns
  React.useEffect(() => {
    if (library) onStorage?.(library.storage)
    else if (patternError) onStorage?.('unavailable')
  }, [library, patternError, onStorage])
  const canSavePattern = ['database','temporary'].includes(library?.storage)
  const [missingColumns, setMissingColumns] = useState([])
  const mappingChanged = preview && (missingColumns.length > 0 || preview.fields.some(field => (mapping[field] || '') !== (preview.mapping[field] || '')))

  function selectFile(next) {
    setBackup(null); setBackupName('')
    setClearBlanks(false)
    setReceipt(null); setFile(next); setPreview(null); setMapping({}); setError(''); setResult(null); setConfirmReplace(false)
    setPattern(''); setPatternNotice(''); setMissingColumns([]); setPatternName('')
  }

  async function savePattern() {
    setBusy(true)
    setError('')
    setPatternNotice('')
    try {
      const saved = await post(base + '/patterns', { name: patternName.trim(), mapping: preview.mapping })
      setPatternRevision(value => value + 1)
      setPatternNotice(saved.storage === 'database' ? 'Workbook mapping saved for this workspace.'
        : 'Mapping saved on this server only. It may be lost when the service restarts or redeploys.')
      setPatternName('')
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  function downloadMappings() {
    const json = JSON.stringify({ version: 1, workspace: String(workspace), record, patterns }, null, 2)
    const url = URL.createObjectURL(new Blob([json], { type: 'application/json' }))
    const link = document.createElement('a')
    link.href = url
    link.download = record + '-mappings.json'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  async function readMappings(source) {
    setBackup(null); setBackupName(''); setError('')
    if (!source) return
    setBusy(true)
    try {
      if (source.size > 5 * 1024 * 1024) throw new Error()
      const saved = JSON.parse(await source.text())
      if (saved.version !== 1 || saved.workspace !== String(workspace) || saved.record !== record ||
          !saved.patterns || typeof saved.patterns !== 'object' || Array.isArray(saved.patterns) ||
          !Object.keys(saved.patterns).length) throw new Error()
      for (const [name, fields] of Object.entries(saved.patterns)) {
        if (!name.trim() || name.length > 80 || !fields || typeof fields !== 'object' || Array.isArray(fields) ||
            !Object.entries(fields).every(([key, value]) => preview.fields.includes(key) &&
              typeof value === 'string' && value.length <= 128) ||
            !(employees ? fields.full_name || (fields.first_name && fields.last_name) : fields.store_number)) throw new Error()
      }
      setBackup(saved.patterns)
    } catch {
      setError('Choose a valid ' + record + ' mapping backup from this workspace (up to 5 MB).')
    } finally { setBusy(false) }
  }

  function applyPattern(saved) {
    const fields = Object.entries(saved)
    const missing = fields.filter(([, column]) => column && !preview.columns.includes(column))
    const compatible = Object.fromEntries(fields.filter(([field, column]) =>
      !preview.locked.includes(field) && (!column || preview.columns.includes(column))))
    if (missing.length) {
      setPatternNotice('')
      setResult(null)
      setConfirmReplace(false)
      setClearBlanks(false)
      setMissingColumns(missing)
      const revised = { ...preview.mapping, ...compatible }
      for (const [field] of missing) if (!preview.locked.includes(field)) revised[field] = ''
      setMapping(revised)
      return
    }
    scan(preview.sheet, compatible)
  }

  async function loadBundled() {
    setBusy(true)
    setError('')
    try {
      const response = await fetch('/api/' + base + '/bundled')
      if (response.status === 401) {
        onExpired()
      } else if (!response.ok) {
        setError('The bundled store workbook is unavailable.')
      } else {
        selectFile(new File([await response.blob()], 'stores.csv', { type: 'text/csv' }))
        fileInput.current.value = ''
        setReplace(false)
      }
    } catch {
      setError('Could not load the bundled store workbook.')
    } finally {
      setBusy(false)
    }
  }

  async function scan(sheet = '', columns = {}, format, apply = false, page = null, source = file) {
    if (!source || busy || pending || (apply && (receipt || result))) return
    if (!format && !page) {setResult(null);setReceipt(null)}
    setBusy(true)
    setError('')
    const params = new URLSearchParams({ name: source.name, sheet, mapping: JSON.stringify(columns), ...(format && { format }) })
    if (page) params.set('page', page)
    if ((apply || format === 'replacement') && replace && preview.replacement) {
      params.set('replacement_version', preview.replacement.version)
    }
    if (apply) {
      params.set('fingerprint', preview.fingerprint)
      params.set('mode', mode)
      params.set('replace', replace)
      params.set('confirm_replace', confirmReplace)
      params.set('geocode', geocode)
      if (employees) params.set('default_role', defaultRole)
      else {
        params.set('confirm_clear_blanks', clearBlanks)
        params.set('create_employees', createEmployees)
      }
    }
    const path = base + (apply ? '/apply?' : '/preview?') + params
    const options = { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: source }
    try {
      if (format) {
        const response = await fetch('/api/' + path, options)
        if (!response.ok) {
          const failure = new Error((await response.json().catch(() => ({}))).error || 'Could not download the review.')
          failure.status = response.status
          throw failure
        }
        const url = URL.createObjectURL(await response.blob())
        const link = document.createElement('a')
        link.href = url
        link.download = format === 'replacement' ? 'stores_to_deactivate.xlsx' : record + '_import_review.' + format
        link.click()
        setTimeout(() => URL.revokeObjectURL(url), 1000)
      } else if (apply) {
        const id=retry.current || crypto.randomUUID().replaceAll('-','')
        track(id)
        options.headers['X-Import-Attempt']=id
        const saved=await api(path, options)
        if(!Number.isInteger(saved.created)) throw new Error('Import response unavailable.')
        track(null)
        retry.current=null
        remember(owner,storage+'/retry',null)
        setError(''); setResult(saved)
        onImported()
      } else {
        const result = await api(path, options)
        setPreview(result)
        if (!page) {
          setMissingColumns([])
          setClearBlanks(false)
          setConfirmReplace(false)
        }
        setMapping(result.mapping)
      }
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else {
        if (apply && failure.status>=400 && failure.status<500 && failure.status!==409) track(null)
        setError(failure.message)
      }
    } finally {
      setBusy(false)
    }
  }

  const ownership=preview?.ownership
  const conflicts=!!ownership?.conflicts.length
  const blocked=conflicts && (replace || !ownership.existing && !ownership.unclaimed)
  return <Panel title={title + ' workbook review'} help="Map the columns and review matched records first. Fill missing fields only preserves existing values. Use uploaded values when correcting a field such as a ZIP code. Review any proposed removals separately before confirming replacement. Preview leaves live records unchanged." action={<Button onClick={()=>{
    if(!file || result || receipt || window.confirm('Discard this workbook review and the unsaved mapping changes?')) onClose()
  }} disabled={busy}>Close workbook review</Button>}>
    <p>Choose a CSV or Excel file. {employees?'Include employee names.':'Include a store number for each location. Add an address or coordinates for mapping.'} Review the preview before importing.</p>
    {pending && <div role="status">{busy?'Checking import…':'Import outcome unknown. Check before retrying.'}
      <Button disabled={busy} onClick={reconcile}>Check import result</Button></div>}
    {receipt && <SavedNotice>Import confirmed · {receipt.created} created · {receipt.updated} updated · {receipt.skipped} skipped · {receipt.errors} errors · {receipt.review} review notes. Check the directory before another import.</SavedNotice>}
    {patternError && <p role="alert">{patternError}</p>}
    {recoveryNotice && <p role="status">{recoveryNotice}</p>}
    {library?.storage === 'temporary' && <p role="status">Saved mappings are temporary. Back them up before a server restart.</p>}
    {library?.storage === 'readonly' && <p role="status">Saved mappings are read only. You can apply or back them up and still import your workbook.</p>}
    {library?.storage === 'unavailable' && <p role="alert">Database mappings are unavailable. Check the detected columns before importing. Ask an administrator to review Settings → Status.</p>}
    <details className="extra-tools"><summary>Advanced import tools{replace?' · Replacement selected':''}</summary>
    {library?.storage === 'database' && <RecoverLibrary base={base} busy={busy} setBusy={setBusy} setMessage={setRecoveryNotice}
      onExpired={onExpired} refresh={() => setPatternRevision(value => value + 1)} />}
    {!!Object.keys(patterns || {}).length && <div className="filterbar">
      <Button disabled={busy} onClick={downloadMappings}>Back up saved mappings</Button>
      <small>Includes mapping names and column headers. Keep this file private.</small>
    </div>}
    {!employees && <div className="store-import-mode">
      <strong>Update or replace your active stores</strong>
      <p>Leave replacement off to add or update stores. For a complete new territory list, select replacement and scan the workbook to review removals before saving.</p>
      <label><input type="checkbox" checked={replace} disabled={busy || !!pending || !!result || !!receipt} onChange={event => { setReplace(event.target.checked); setConfirmReplace(false) }} /> Replace active store list</label>
    </div>}
    </details>
    <div className="filterbar workbook-file">
      <label className="select-control">{title} workbook<input ref={fileInput} type="file" accept=".csv,.xlsx,.xls,.xlsm" disabled={busy || !!pending}
        onChange={event => {
          const source=event.target.files[0] || null
          selectFile(source)
          if(source) scan('',{},undefined,false,null,source)
        }} /></label>
      {!employees && <Button disabled={busy || !!pending} onClick={loadBundled}>Load bundled store list</Button>}
      {busy && <span role="status">Processing workbook…</span>}
      {file && !busy && !result && !receipt && <Button disabled={!!pending} onClick={() => scan()}>Scan workbook</Button>}
      <a className="button secondary" href={'/api/' + base + '/template'}>Download {record} template</a>
    </div>
    {file && <p>Selected file <strong>{file.name}</strong></p>}
    {error && <p role="alert">{error}</p>}
    {result && <>
      <ImportResults result={result} employees={employees} />
      {result.ownership && <ImportOwnership summary={result.ownership} workspace={workspace} onExpired={onExpired} onRequested={onRequested}/>}
      <Button onClick={onClose}>Return to directory</Button>
    </>}
    {preview && !result && !receipt && <>
      <div className="workbook-stage" ref={reviewStart}>
        <strong>Review {record}s · Preview only</strong>
        {conflicts ? <p>Ownership conflicts found. Review the matching stores before importing eligible rows.</p> :
          <p>{preview.summary.ready} of {preview.summary.rows} rows ready. Check the columns and rows below, then choose Import {record}s to save.</p>}
        {replace && <strong>Replacement selected · Review removals before confirming.</strong>}
      </div>
      <div className="filterbar"><Select label={'Detected ' + record + ' sheet'} value={preview.sheet} disabled={busy}
        options={preview.sheets.filter(sheet => sheet.usable).map(sheet => sheet.name)} onChange={sheet => scan(sheet)} />
        <span>Header row {preview.header_row}</span></div>
      {preview.sheets.filter(sheet => sheet.warning).map(sheet => <p key={sheet.name}>{sheet.name} · {sheet.warning}</p>)}
      <details open={preview.uncertain.length > 0 || !preview.identity_mapped}>
        <summary>Column detection · {preview.columns.length} columns</summary>
        <p>These are the original suggestions. Advanced mapping and protected assignment headers determine the final preview.</p>
        {preview.uncertain.length > 0 && <p role="alert">Verify {preview.uncertain.map(label).join(', ')}. Use Advanced column mapping to correct uncertain matches.</p>}
        <PreviewTable rows={preview.detection} />
      </details>
      <details key={preview.sheet} open={!preview.identity_mapped}>
        <summary>Advanced column mapping<SectionHint title="Advanced column mapping"/></summary>
        <div className="filterbar">
          <Select label="Saved mapping" value={pattern} onChange={setPattern} disabled={busy}
            options={[{ label: 'Choose a saved mapping', value: '' }, ...Object.keys(patterns || {}).sort()]} />
          <Button disabled={busy || !pattern || !Object.hasOwn(patterns || {}, pattern)} onClick={() => applyPattern(patterns[pattern])}>Apply saved mapping</Button>
          <label className="select-control">Mapping name<input value={patternName} maxLength={80} disabled={busy}
            onChange={event => setPatternName(event.target.value)} /></label>
          <Button disabled={!canSavePattern || busy || mappingChanged || !patternName.trim() || !preview.identity_mapped}
            onClick={savePattern}>Save workbook mapping</Button>
        </div>
        {patternNotice && <p role="status">{patternNotice}</p>}
        <details><summary>Recover mappings from a backup</summary>
          <p>Preview one mapping against this workbook. Check the columns and save it under a new name to keep it.</p>
          <div className="filterbar">
            <label className="select-control">Mapping backup<input type="file" accept=".json" disabled={busy}
              onChange={event => readMappings(event.target.files[0])} /></label>
            {backup && <><Select label="Backup mapping" value={backupName} disabled={busy} onChange={setBackupName}
              options={[{value:'',label:'Choose a mapping'}, ...Object.keys(backup).sort()]} />
              <Button disabled={busy || !backupName || !Object.hasOwn(backup, backupName)} onClick={() => {
                setPatternName(Object.hasOwn(patterns || {}, backupName) ? '' : backupName)
                setPattern(''); setPatternNotice(''); applyPattern(backup[backupName])
              }}>Preview backup mapping</Button></>}
          </div>
        </details>
        {!!missingColumns.length && <div role="alert">
          <strong>Some saved columns are missing from this sheet.</strong>
          <ul>{missingColumns.map(([field, column]) => <li key={field}>{label(field)} · {column}
            {preview.locked.includes(field) && ' · Using the protected assignment column'}</li>)}</ul>
          Choose replacement columns or skip optional fields, then update the preview before importing.
        </div>}
        <div className="filterbar">{preview.fields.map(field => <Select key={field} label={label(field)}
          value={mapping[field] || ''} disabled={busy || preview.locked.includes(field)}
          options={[{ label: 'Skip this field', value: '' }, ...preview.columns]}
          onChange={value => setMapping(current => ({ ...current, [field]: value }))} />)}</div>
        <Button disabled={busy || !mappingChanged} onClick={() => scan(preview.sheet, mapping)}>Update preview</Button>
      </details>
      {mappingChanged && <p role="status">The rows below reflect the previous preview. Update the preview to review your mapping changes.</p>}
      {!preview.identity_mapped && <p role="alert">{employees
        ? 'Map the employee name or both first and last name columns in Advanced column mapping.'
        : 'Select the Store number column in Advanced column mapping.'}</p>}
      <div className="import-counts">
        <span><b>{preview.summary.rows}</b>Workbook rows</span>
        {!conflicts && <span><b>{preview.summary.ready}</b>Ready for import</span>}
        <span><b>{preview.review_total}</b>All findings</span>
        <span><b>{preview.summary.needs_review}</b>Needs review</span>
        <span><b>{preview.summary.must_fix}</b>Must fix</span>
        <span><b>{preview.summary.warnings}</b>Warnings</span>
        {!employees && <span><b>{preview.active_stores}</b>Active stores now</span>}
      </div>
      {ownership && <ImportOwnership key={preview.fingerprint} summary={ownership} workspace={workspace} onExpired={onExpired}
        disabled={busy || mappingChanged || !!pending} onRequested={onRequested}/>}
      {!employees && Object.entries(preview.assignments).map(([key, values]) =>
        <details key={key}><summary>{label(key)} · {values.unique} distinct · {values.blank} blank</summary>
          <p>{values.sample.join(', ')}{values.unique > 20 && ' …'}</p>
        </details>)}
      {!employees && preview.summary.rows > 10 && preview.assignments.assigned_pmt?.unique === 1 &&
        <p role="alert">Only one PMT technician appears in this workbook. Check the assignment before importing.</p>}
      {preview.summary.rows > preview.rows.length && <p>Showing the first {preview.rows.length} workbook rows.</p>}
      <PreviewTable rows={preview.rows} />
      {preview.review.length > 0 && <>
        <h3>Rows needing review</h3>
        {preview.review_total > 100 && <fieldset disabled={busy || mappingChanged} style={{ border: 0, minWidth: 0, padding: 0 }} aria-label="Review findings">
          <Pager page={preview.review_page} size={100} total={preview.review_total} allowJump
            setPage={page => scan(preview.sheet, mapping, undefined, false, page)} />
        </fieldset>}
        <div className="filterbar">{['xlsx', 'csv'].map(format => <Button key={format} disabled={busy || mappingChanged}
          onClick={() => scan(preview.sheet, mapping, format)}>Download review {format === 'xlsx' ? 'Excel' : 'CSV'}</Button>)}</div>
        <PreviewTable rows={preview.review} />
      </>}
      <h3 className="import-confirm">Confirm import</h3>
      <p>{mode==='fill_missing'?'Fill blanks and preserve existing values.':'Uploaded values will update existing fields.'} {replace && 'Replacement also deactivates absent stores.'}</p>
      {geocode && <p role="status">Missing locations may require external address lookups. Large uploads can take longer.</p>}
      {!employees && preview.locked.length > 0 && <p>Assignment columns · {preview.locked.map(label).join(', ')}</p>}
      <div className="filterbar">
        <Select label="Update mode" value={mode} onChange={setMode} disabled={busy} options={[
          { label: 'Fill missing fields only', value: 'fill_missing' }, { label: 'Update existing fields with uploaded values', value: 'overwrite' },
        ]} />
        {employees && <Select label="Default role when blank" value={defaultRole} onChange={setDefaultRole} disabled={busy}
          options={[{ label: 'Leave blank', value: '' }, 'Brand Enhancement', 'PMT', 'Calibration']} />}
        <label><input type="checkbox" checked={geocode} disabled={busy} onChange={event => setGeocode(event.target.checked)} /> Fill missing coordinates and addresses</label>
        {!employees && Object.keys(preview.assignments).some(key => key.startsWith('assigned_')) &&
          <label><input type="checkbox" checked={createEmployees} disabled={busy}
            onChange={event => setCreateEmployees(event.target.checked)} /> Create employees for unmatched assignment names</label>}
        {!employees && Object.keys(mapping).some(key => mapping[key] && (key.startsWith('assigned_') || key.endsWith('_team'))) &&
          <label><input type="checkbox" checked={clearBlanks} disabled={busy || mappingChanged}
            onChange={event => setClearBlanks(event.target.checked)} /> Clear existing assignments where mapped assignment cells are blank</label>}

        {!employees && replace && (conflicts ? <p role="alert">Resolve ownership conflicts or turn off replacement to import eligible stores.</p> : !preview.replacement ? <p role="alert">Correct invalid store numbers and update the preview before replacing the list.</p> : <section aria-label="Active stores absent from workbook">
          <h3>{preview.replacement.total} active stores absent from this workbook</h3>
          <p><strong>{preview.active_stores} → {preview.replacement.active_after} active stores after replacement</strong></p>
          <p>Replacement deactivates these stores and clears their assignments. Scheduled records and history stay in this workspace. This count excludes status or assignment changes on uploaded rows.</p>
          <div className="import-counts">{Object.entries(preview.replacement.counts).map(([service,count]) =>
            <span key={service}><b>{count}</b>{service} assignments cleared</span>)}</div>
          {preview.replacement.total > 25 && <p>Showing the first 25 affected stores.</p>}
          {!!preview.replacement.total && <Button disabled={busy || mappingChanged}
            onClick={() => scan(preview.sheet, mapping, 'replacement')}>Download all affected stores</Button>}
          <PreviewTable rows={preview.replacement.rows} />
          <label><input type="checkbox" checked={confirmReplace} disabled={busy || mappingChanged} onChange={event => setConfirmReplace(event.target.checked)} />
            Confirm deactivating active stores absent from this workbook and clearing their assignments</label>
        </section>)}
        <Button explain="Import reviewed records" variant="primary" disabled={busy || blocked || !!pending || !!receipt || !!result || !preview.identity_mapped || mappingChanged || (replace && (!confirmReplace || !preview.replacement))}
          onClick={() => scan(preview.sheet, mapping, undefined, true)}>Import {record}s</Button>
      </div>

    </>}
  </Panel>
}
