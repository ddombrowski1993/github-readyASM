import React, {useState} from 'react'
import {api} from './live'
import {Panel, Button} from './ui'
import {Pager} from './workflows'

export default function StoreTypeImport({workspace, onExpired, onSaved}) {
  const [file,setFile] = useState(null)
  const [preview,setPreview] = useState(null)
  const [page,setPage] = useState(1)
  const [busy,setBusy] = useState(false)
  const [message,setMessage] = useState('')
  const [error,setError] = useState('')
  async function upload(input, apply=false) {
    if (!input || busy) return
    setFile(input)
    setBusy(true)
    setError('')
    setMessage('')
    setPage(1)
    setPreview(null)
    try {
      const params = new URLSearchParams({format:'types',name:input.name})
      if (apply) params.set('fingerprint',preview.fingerprint)
      const result = await api('workspaces/'+workspace+'/store-import/'+(apply?'apply':'preview')+'?'+params,
        {method:'POST',headers:{'Content-Type':'application/octet-stream'},body:input})
      if (apply) {
        setMessage('Store types saved · '+result.count+' updated · '+result.missing+' unknown skipped')
        onSaved()
      } else setPreview(result)
    } catch (e) {
      if (e.status===401) onExpired()
      else setError(e.message)
    } finally { setBusy(false) }
  }
  return <Panel title="Update store types" subtitle="Existing stores only · Service eligibility and assignments stay the same">
    <p>Use Store Number and one or more columns named Restaurant, Truck Stop or Turnpike. Use Yes to add, No to remove and blank to keep. Other columns are ignored. Include leading zeros as text.</p>
    <div className="filterbar">
      <a download href={'/api/workspaces/'+workspace+'/store-import/template?format=types'}>Download Excel template</a>
      <label className="store-type-drop" onDragOver={e=>e.preventDefault()} onDrop={e=>{
        e.preventDefault()
        if (e.dataTransfer.files.length===1) upload(e.dataTransfer.files[0])
        else if(!busy) { setError('Drop one file at a time.');setPreview(null) }
      }}>Drop or choose Excel (.xlsx, first sheet) or CSV
        <input type="file" aria-label="Store types workbook" accept=".xlsx,.csv" disabled={busy}
          onChange={e=>{upload(e.target.files[0]);e.target.value=''}}/>
      </label>
    </div>
    {busy && <p role="status">Working…</p>}
    {error && <p role="alert">{error}</p>}
    {message && <p role="status">{message}</p>}
    {preview && <>
      <p>{file.name} · {preview.count} to update · {preview.missing} unknown skipped · {preview.rows.length-preview.count-preview.missing} unchanged</p>
      <div className="table-wrap"><table><thead><tr><th>Store</th><th>Current types</th><th>After import</th><th>Result</th></tr></thead>
        <tbody>{preview.rows.slice((page-1)*25,page*25).map(row=><tr key={row.number}>
          <td>{row.number}</td><td>{row.before?.join(', ')||'—'}</td><td>{row.after?.join(', ')||'—'}</td><td>{row.status}</td>
        </tr>)}</tbody></table></div>
      <Pager page={page} total={preview.rows.length} setPage={setPage} allowJump/>
      <Button variant="primary" disabled={!preview.count} onClick={()=>upload(file,true)}>Apply store types</Button>
    </>}
  </Panel>
}
