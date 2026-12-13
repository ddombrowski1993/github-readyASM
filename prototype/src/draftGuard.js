import {useEffect, useRef} from 'react'

// Route changes inside the React shell do not dispatch beforeunload. Ask once
// for all mounted drafts, including temporarily collapsed forms.
const drafts = new Set()

export function mayLeavePage() {
  return ![...drafts].some(dirty=>dirty()) || window.confirm('Discard unsaved changes and leave this page?')
}

export function useDraftGuard(dirty) {
  const current = useRef(dirty)
  current.current = dirty
  useEffect(()=>{
    const pending = ()=>current.current()
    function warn(event) {
      if (pending()) {event.preventDefault(); event.returnValue=true}
    }
    drafts.add(pending)
    window.addEventListener('beforeunload',warn)
    return ()=>{
      drafts.delete(pending)
      window.removeEventListener('beforeunload',warn)
    }
  },[])
}
