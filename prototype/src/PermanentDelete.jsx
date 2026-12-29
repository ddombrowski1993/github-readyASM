import React, {useEffect, useRef, useState} from 'react'
import {Trash2} from 'lucide-react'
import './deletedSubmissions.css'

function Review({title, target, inspect, remove, close}) {
  const dialog = useRef(null)
  const [preview, show] = useState(null)
  const [confirmation, type] = useState('')
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  useEffect(() => {
    const el = dialog.current
    el.showModal()
    let active = true
    if (inspect) inspect().then(data => {if (active) show(data)}).catch(e => {if (active) fail(e.message)})
    return () => {active = false; el.close()}
  }, [])
  const ready = (!inspect || preview) && confirmation === 'DELETE' && !error && !busy
  async function submit(e) {
    e.preventDefault()
    if (!ready) return
    wait(true)
    try {
      await remove({target, confirm:confirmation, preview})
      close()
    } catch (err) {
      fail(err.message)
      wait(false)
    }
  }
  return <dialog className="purge-dialog" ref={dialog} aria-label="Review permanent deletion"
    onCancel={event=>{event.preventDefault(); if (!busy) close()}}>
    <form onSubmit={submit}>
      <h2>Delete {inspect ? 'archived form' : 'submission'} permanently?</h2>
      <strong>{title}</strong>
      {inspect && !preview && !error && <p role="status">Checking archive…</p>}
      {preview && <>
        <p>All versions, responses, saved edits, assignments, links and sharing settings will be erased. Independent copies stay intact.</p>
        <dl>{Object.entries({
          'Versions':preview.versions, 'Assignments':preview.assignments,
          'Submissions':preview.submitted, 'Deleted submissions':preview.deleted,
          'Response drafts':preview.drafts, 'Response links':preview.links,
          'Attachments':preview.files, 'Attachment size':new Intl.NumberFormat(undefined,{maximumFractionDigits:2}).format(preview.bytes/1048576)+' MB'
        }).map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value.toLocaleString()}</dd></div>)}</dl>
      </>}
      {!inspect && <p>This erases the submission, including its answers, notes, saved edits and attachments. The questionnaire stays available.</p>}
      {error ? <p role="alert">{error}</p> : (!inspect || preview) && <>
        <label>This cannot be undone. Type <b>DELETE</b> to confirm.
          <input value={confirmation} onChange={e=>type(e.target.value)} autoComplete="off" disabled={busy}/>
        </label>
      </>}
      <footer>
        <button type="button" disabled={busy} onClick={close}>{error?'Close':'Cancel'}</button>
        {!error && <button type="submit" disabled={!ready}>{busy?'Deleting…':'Confirm deletion'}</button>}
      </footer>
    </form>
  </dialog>
}

export default function PermanentDelete(props) {
  const [open, set] = useState(false)
  return <>
    <button type="button" className="purge-action" disabled={props.disabled} onClick={()=>set(true)}>
      <Trash2 size={16} aria-hidden="true"/>Delete permanently
    </button>
    {open && <Review {...props} close={()=>set(false)}/>}
  </>
}
