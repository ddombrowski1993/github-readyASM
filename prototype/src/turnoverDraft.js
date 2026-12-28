import {useCallback, useEffect, useRef, useState} from 'react'
import {api} from './live'
import {useDraftGuard} from './draftGuard'
import {localNow} from './visitLookup'

export const applies = (q,a) => !q.when || a[q.when[0]] === q.when[1]
export function answered(q, a) {
  const v = a[q.id]
  if (q.type === 'store') return /^[0-9]{5}$/.test(v)
  if (q.type === 'quantity') return Number.isInteger(v) && v >= 0
  return Boolean(v?.trim())
}
export function progress(questions, answers) {
  const active = questions.filter(q=>q.required!==false && applies(q, answers))
  const done = active.filter(q=>answered(q, answers)).length
  return {done, total:active.length, left:active.length-done, active}
}
export const blank = (asm, number='') => ({
  id:crypto.randomUUID(), version:0, survey_type:'', survey_date:localNow().day, asm, section:0,
  answers:number ? {1:number} : {}, notes:{}, store_id:null, city:'', state:''
})
export function payload(row) {
  const {id,template_version,section,survey_type,survey_date,store_id,city,state,answers,notes} = row
  return {id,template_version,section,survey_type,survey_date,store_id,city,state,answers,notes}
}

// One writer per editor. An unconfirmed request retains the exact body and key
// until acknowledged. Later edits are coalesced and sent against its receipt.
export function useWriter(path, initial, onComplete, preview=false) {
  const [row,setRow] = useState(initial)
  const [state,show] = useState({label:initial.version?'Saved':'New draft'})
  const current = useRef({row, version:row.version, seq:0, ack:0, mounted:true, blocked:!row.version})
  const c = current.current
  const finish = useRef(onComplete)
  finish.current = onComplete
  useDraftGuard(()=>!preview && (c.seq!==c.ack || Boolean(c.pending || c.completing)))

  const send = useCallback(async function flush() {
    clearTimeout(c.timer)
    if (preview || !c.mounted || c.inFlight || c.conflict || c.unlink || c.blocked || c.done) return
    if (!c.pending && c.seq===c.ack && !c.completing) return
    if (!navigator.onLine) {
      show({label:'Waiting for connection',retry:true,locked:c.completing})
      return
    }
    if (!c.pending) c.pending = {
      seq:c.seq, body:JSON.stringify({...payload(c.row), action:c.completing?'complete':'save',
        version:c.version, request_id:crypto.randomUUID()})
    }
    c.inFlight = true
    show({label:'Saving…',locked:c.completing})
    const controller = new AbortController()
    const timeout = setTimeout(()=>controller.abort(),30000)
    try {
      const receipt = await api(path,{method:'POST',headers:{'Content-Type':'application/json'},
        body:c.pending.body, signal:controller.signal})
      if (!c.mounted) return
      if (receipt.id!==c.row.id || !Number.isInteger(receipt.version)) throw new Error()
      c.version = receipt.version
      c.ack = c.pending.seq
      c.pending = null
      if (receipt.status==='completed') {
        c.done = true
        c.completing = false
        finish.current(receipt)
      } else if (c.blocked) show({label:'Unsaved changes'})
      else if (c.ack!==c.seq || c.completing) c.timer=setTimeout(flush,0)
      else show({label:'Saved'})
    } catch (e) {
      if (!c.mounted) return
      const rejected = e.status>=400 && e.status<500 && ![408,429].includes(e.status)
      if (rejected) {
        c.pending=null
        c.completing=false
        c.conflict=e.status===409
        c.unlink=e.status===422 && c.row.store_id!=null
      }
      show({label:rejected || navigator.onLine?'Unable to save':'Waiting for connection',
        retry:!c.conflict && !c.unlink && (!rejected || c.ack!==c.seq),
        locked:c.completing, conflict:c.conflict, unlink:c.unlink,
        message:c.conflict ? 'This survey changed elsewhere. Your edits are still here. Compare them before reloading.'
          : rejected ? e.message : 'Keep this page open. Retry to confirm your changes.'})
    } finally {
      clearTimeout(timeout)
      c.inFlight=false
    }
  },[path,c,preview])
  useEffect(()=>{
    if (preview) return
    c.mounted=true
    const hide = ()=>{ if (document.hidden) send() }
    const offline = ()=>{ if(!c.conflict && !c.unlink && c.ack!==c.seq) show({label:'Waiting for connection',retry:true,locked:c.completing}) }
    window.addEventListener('online',send)
    window.addEventListener('offline',offline)
    document.addEventListener('visibilitychange',hide)
    return ()=>{
      c.mounted=false
      clearTimeout(c.timer)
      window.removeEventListener('online',send)
      window.removeEventListener('offline',offline)
      document.removeEventListener('visibilitychange',hide)
    }
  },[send,c,preview])
  const change = useCallback((patch,blocked)=>{
    if (c.completing || c.done) return
    c.row={...c.row,...(typeof patch==='function'?patch(c.row):patch)}
    c.seq++
    setRow(c.row)
    if (preview) return
    if (blocked!==undefined) c.blocked=blocked
    // A partial inspection can be saved even before the number is known.
    // Hold metadata alone to avoid an empty draft while choosing a prior survey.
    if (!c.version && (c.row.answers[1]||'').length<5 && (c.row.section>0 ||
      Object.keys(c.row.notes).length || Object.keys(c.row.answers).some(id=>id!=='1'))) c.blocked=false
    clearTimeout(c.timer)
    if(c.conflict) return
    c.unlink=false
    if(c.blocked) show({label:'Unsaved changes'})
    else {
      show({label:navigator.onLine?'Saving…':'Waiting for connection'})
      c.timer=setTimeout(send,550)
    }
  },[c,send,preview])
  function complete() {
    if(c.completing || c.done || c.blocked || c.conflict) return
    c.completing=true
    show({label:'Saving…',locked:true})
    send()
  }
  return {row,change,c,state,send,complete}
}
