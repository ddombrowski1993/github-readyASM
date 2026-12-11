import React, { useState } from 'react'
import { api } from './live'
import { Button, Panel, Select } from './ui'

const labels = { zip: 'ZIP', assigned_pmt: 'Assigned PMT', assigned_brand: 'Assigned Brand Enhancement',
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

export default function StoreImport({ workspace, onExpired, onClose }) {
  const base = 'workspaces/' + workspace + '/store-import'
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const [mapping, setMapping] = useState({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const mappingChanged = preview && preview.fields.some(field => (mapping[field] || '') !== (preview.mapping[field] || ''))

  async function scan(sheet = '', columns = {}, format) {
    if (!file || busy) return
    setBusy(true)
    setError('')
    const path = base + '/preview?' + new URLSearchParams({ name: file.name, sheet, mapping: JSON.stringify(columns), ...(format && { format }) })
    const options = { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file }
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
        link.download = 'store_import_review.' + format
        link.click()
        setTimeout(() => URL.revokeObjectURL(url), 1000)
      } else {
        const result = await api(path, options)
        setPreview(result)
        setMapping(result.mapping)
      }
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally {
      setBusy(false)
    }
  }

  return <Panel title="Store workbook review" action={<Button onClick={onClose}>Close workbook review</Button>}>
    <p>Check the sheet, columns, and rows before importing. Saving this workbook still uses the legacy interface.</p>
    <div className="filterbar">
      <label className="select-control">Store workbook<input type="file" accept=".csv,.xlsx,.xls,.xlsm" disabled={busy}
        onChange={event => { setFile(event.target.files[0] || null); setPreview(null); setMapping({}); setError('') }} /></label>
      <Button variant="primary" disabled={!file || busy} onClick={() => scan()}>{busy ? 'Reading workbook…' : 'Scan workbook'}</Button>
      <a className="button secondary" href={'/api/' + base + '/template'}>Download store template</a>
    </div>
    {error && <p role="alert">{error}</p>}
    {preview && <>
      <div className="filterbar"><Select label="Detected store sheet" value={preview.sheet} disabled={busy}
        options={preview.sheets.filter(sheet => sheet.usable).map(sheet => sheet.name)} onChange={sheet => scan(sheet)} />
        <span>Header row {preview.header_row}</span></div>
      {preview.sheets.filter(sheet => sheet.warning).map(sheet => <p key={sheet.name}>{sheet.name} · {sheet.warning}</p>)}
      <details><summary>Advanced column mapping</summary>
        <div className="filterbar">{preview.fields.map(field => <Select key={field} label={label(field)}
          value={mapping[field] || ''} disabled={busy || preview.locked.includes(field)}
          options={[{ label: 'Skip this field', value: '' }, ...preview.columns]}
          onChange={value => setMapping(current => ({ ...current, [field]: value }))} />)}</div>
        <Button disabled={busy || !mappingChanged} onClick={() => scan(preview.sheet, mapping)}>Update preview</Button>
      </details>
      {!preview.mapping.store_number && <p role="alert">Select the Store number column in Advanced column mapping.</p>}
      <div className="import-counts">
        <span><b>{preview.summary.rows}</b>Workbook rows</span>
        <span><b>{preview.summary.ready}</b>Ready for import</span>
        <span><b>{preview.summary.needs_review}</b>Validation findings</span>
      </div>
      <PreviewTable rows={preview.rows} />
      {preview.review.length > 0 && <>
        <h3>Rows needing review</h3>
        <div className="filterbar">{['xlsx', 'csv'].map(format => <Button key={format} disabled={busy || mappingChanged}
          onClick={() => scan(preview.sheet, mapping, format)}>Download review {format === 'xlsx' ? 'Excel' : 'CSV'}</Button>)}</div>
        <PreviewTable rows={preview.review} />
      </>}
    </>}
  </Panel>
}
