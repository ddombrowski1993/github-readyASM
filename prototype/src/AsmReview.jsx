import React, {useState} from 'react'
import {Button, Select} from './ui'
import {post} from './live'
import {Grid, Pager} from './workflows'
import './asmOwnership.css'

export const actions = { approve:'Approve request', reject:'Reject request', request:'Request transfer', transfer:'Transfer to Another ASM', pool:'Release to Unassigned Stores', local:'Remove From My Territory',
  accept:'Accept transfer', decline:'Decline transfer', claim:'Claim stores', cancel:'Cancel transfer',
  return:'Return to my territory', reverse:'Reverse transfer' }

export function TransferReview({ path, operation, batch, batches, owner, numbers, ids, recipients, onRefresh, onExpired, canSave }) {
  const [recipient, setRecipient] = useState('')
  const [retain, setRetain] = useState(false)
  const [reason,setReason] = useState('')
  const [preview, show] = useState(null)
  const [page, setPage] = useState(1)
  const [error, problem] = useState('')
  const [busy, wait] = useState(false)
  const [confirmed, confirm] = useState(false)
  const offer = operation==='transfer'
  const requesting = operation==='request'
  const deciding = ['reject','decline','cancel'].includes(operation)
  function clear() { show(null); confirm(false); problem(''); setPage(1) }
  async function send(save) {
    wait(true); problem('')
    try {
      const result = await post(path,{action:'handoff',operation,batch:batch?.id,batches,owner,numbers,ids,reason,recipient:Number(recipient),
        retain,confirm:save,review:preview?.review})
      if (save) onRefresh(result)
      else show(result)
    } catch (e) {
      clear()
      if(e.status===401) onExpired()
      else problem(e.message)
    } finally { wait(false) }
  }
  return <section className="asm-review" aria-label={actions[operation]}>
    <div className="filterbar">
      {offer && <Select label="Receiving ASM" disabled={busy} value={recipient} options={[{label:'Choose an authorized ASM',value:''},...recipients]}
        onChange={v=>{clear();setRecipient(v)}} />}
      {(requesting || offer || operation==='pool') && <label className="asm-reason">Transfer reason (optional)
        <input type="text" value={reason} disabled={busy} maxLength={500} onChange={e=>{clear();setReason(e.target.value)}}/>
      </label>}
      {['transfer','pool','accept','claim'].includes(operation) && batch?.retain!==false && !batches &&
        <label className="checkbox-row"><input type="checkbox" checked={retain} disabled={busy}
          onChange={e=>{clear();setRetain(e.target.checked)}}/>Retain matching service assignments</label>}
      {!preview && <Button variant="primary" disabled={busy || (offer && !recipient)} onClick={()=>send(false)}>Preview {actions[operation].toLowerCase()}</Button>}
    </div>
    {offer && !recipients.length && <p role="status">No other active ASM is enrolled in your group. Ask an administrator to verify membership.</p>}
    {offer && <p>Stores stay with you until the receiving ASM accepts. The totals below project acceptance.</p>}
    {requesting && <p>The current ASM must approve. No stores or technician assignments move when you request a transfer.</p>}
    {operation==='pool' && <p>These stores will leave your active list and remain available to your authorized ASM group until claimed. You can take them back while unclaimed.</p>}
    {error && <p role="alert">{error}</p>}
    {preview && <>
      {requesting && <b>Request from {preview.source} for {preview.target}</b>}
      {!requesting && !batches && !deciding && <div className="import-counts">
        <span>{preview.source}<b>{preview.before} → {preview.after} active stores</b></span>
        {preview.target && <span>{preview.target}<b>{preview.target_before} → {preview.target_after} active stores</b></span>}
      </div>}
      {!requesting && !deciding && <p>Schedules, GPS history and existing work stay in their original workspaces. Review upcoming stops and open work with the other ASM before confirming. Use Areas &amp; Maps for service changes. Only matching active assignments explicitly retained by both parties carry over.</p>}
      {deciding && <p>Ownership and schedules will stay unchanged.</p>}
      <Grid columns={{...(batches?{route:'Current → proposed'}:{}),store:'Store',address:'Address',
        ...(!requesting && !deciding?{assignments:'Service assignments',work:'Source review',receiving_work:'Receiving review',scheduled:'Source schedule rows',receiving:'Receiving schedule rows'}:{})}}
        rows={preview.rows.slice((page-1)*25,page*25)} />
      <Pager page={page} setPage={setPage} total={preview.rows.length} allowJump />
      {canSave ? <>
        <label className="checkbox-row"><input type="checkbox" checked={confirmed} disabled={busy} onChange={e=>confirm(e.target.checked)}/>
          I reviewed all {preview.rows.length} {preview.rows.length===1?'store':'stores'}{requesting || deciding?' in this request.':' and the assignment and schedule impacts.'}</label>
        <Button explain="Store handoff" variant="primary" disabled={busy || !confirmed} onClick={()=>send(true)}>Confirm {actions[operation].toLowerCase()}</Button>
      </> : <p>Close the store form or workbook before confirming.</p>}
    </>}
  </section>
}

function RequestGroup({items,workspace,onExpired,onRequested,disabled}) {
  const [selected,select] = useState([])
  const [sent,setSent] = useState([])
  const owner=items[0].request_from
  const available=items.map(r=>r.store_number).filter(n=>!sent.includes(n))
  return <fieldset className="asm-group" disabled={disabled}>
    <legend>{items[0].owner || 'Review separately'} · {items.length}</legend>
    {owner && available.length>1 && <label className="checkbox-row">
      <input type="checkbox" checked={selected.length===available.length}
        onChange={e=>select(e.target.checked?available:[])}/> Select all from this ASM</label>}
    <div className="asm-items">{items.map(r=><label key={r.store_number} className="checkbox-row">
      {owner && !sent.includes(r.store_number) && <input type="checkbox" checked={selected.includes(r.store_number)}
        onChange={e=>select(e.target.checked?[...selected,r.store_number]:selected.filter(n=>n!==r.store_number))}/>}
      <span><b>#{r.store_number}</b> {r.address} {!owner && r.owner} · {sent.includes(r.store_number)?'Transfer pending':r.reason}</span>
    </label>)}</div>
    {sent.length>0 && <p role="status">Requested {sent.length}. Track these stores in Pending Transfers.</p>}
    {selected.length>0 && <TransferReview key={selected.join(',')} operation="request" path={'workspaces/'+workspace+'/stores/territory'}
      owner={owner} numbers={selected} canSave={!disabled} onExpired={onExpired}
      onRefresh={()=>{setSent(current=>[...current,...selected]);select([]);onRequested()}}/>}
  </fieldset>
}

export function ImportOwnership({summary, ...props}) {
  const groups = new Map()
  for(const row of summary.conflicts) {
    if(!groups.has(row.request_from))groups.set(row.request_from,[])
    groups.get(row.request_from).push(row)
  }
  return <section className="asm-review" aria-label="Import ownership">
    <h3>ASM ownership review</h3>
    <div className="import-counts">
      <span><b>{summary.unclaimed}</b>Unclaimed</span>
      <span><b>{summary.existing}</b>Already in this area</span>
      <span><b>{summary.conflicts.length}</b>Ownership conflicts</span>
      <span><b>{summary.invalid}</b>Invalid numbers</span>
      <span><b>{summary.duplicates}</b>Duplicate rows</span>
    </div>
    {groups.size>0 && <p>Conflicts stay out of the import. Select stores from one ASM to request them together. Resolve conflicts before replacing the active list.</p>}
    {[...groups.values()].map(items=><RequestGroup key={items[0].request_from || 'review'} items={items} {...props}/>)}
  </section>
}
