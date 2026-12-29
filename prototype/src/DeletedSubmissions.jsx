import PermanentDelete from './PermanentDelete'
import React, {useState} from 'react'
import {Trash2, RotateCcw} from 'lucide-react'
import './deletedSubmissions.css'

export function RemoveSubmission({label, remove, turnover=false}) {
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  async function submit() {
    const effect = turnover
      ? 'Coordinator access to this survey will be revoked.'
      : 'Any assignment with no other submissions will reopen.'
    if (!window.confirm('Delete '+label+'? This removes it from results and exports. '+effect+
        ' You can restore it from Deleted submissions.')) return
    wait(true)
    fail('')
    try { await remove() }
    catch(e) { fail(e.message) }
    finally { wait(false) }
  }
  return <div className="submission-remove">
    <button type="button" disabled={busy} onClick={submit}><Trash2 size={16}/>Delete submission</button>
    {error && <p role="alert">{error}</p>}
  </div>
}

export default function DeletedSubmissions({load, restore, purge}) {
  const [items, set] = useState(null)
  const [offset, page] = useState(0)
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  async function read(start, item) {
    fail('')
    wait(true)
    try {
      if (item) {
        await restore(item)
        set(null)
      }
      const results = await load(start)
      page(start)
      set(results)
    } catch(e) { fail(e.message) }
    finally { wait(false) }
  }
  return <div className="submission-trash">
    <button type="button" disabled={busy} aria-expanded={!!items} onClick={()=>{
      if(items) {set(null);fail('')} else read(0)
    }}><Trash2 size={16}/>Deleted submissions</button>
    {error && <p role="alert">{error}</p>}
    {items && <div>
      {!items.length && <p>No deleted submissions.</p>}
      {items.slice(0,20).map(item=>{
        const store = item.store_number || item.store
        const label = [store && 'Store '+store, item.asm || item.respondent,
          new Date(item.completed_at || item.submitted_at).toLocaleString(),
          item.attempt && 'Attempt '+item.attempt].filter(Boolean).join(' · ')
        return <div key={(item.workspace_id || "")+":"+item.id+":"+(item.version || item.revision)}>
          <span>{label}</span>
          <button type="button" disabled={busy} onClick={()=>{
            if(window.confirm('Restore '+label+' to results and exports?')) read(0,item)
          }}><RotateCcw size={16}/>Restore</button>
          {purge && <PermanentDelete disabled={busy} target={item.id} title={label + ' · Ref ' + item.id.slice(-8)} remove={async confirmation=>{
            await purge(item,confirmation)
            await read(items.length===1 ? Math.max(0,offset-20) : offset)
          }}/>}
        </div>
      })}
      {offset>0 && <button disabled={busy} onClick={()=>read(offset-20)}>Previous</button>}
      {items.length>20 && <button disabled={busy} onClick={()=>read(offset+20)}>Next</button>}
    </div>}
  </div>
}
