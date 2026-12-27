import React, {useContext,useEffect,useState} from 'react'
import {Daily} from './everyday'
import {Button} from './ui'
import {PreferenceOwner,MapWorkspace,preference,remember} from './preferences'
import {references,resolveStores} from './VisitFinder'

// Device recovery is opt-in for a new plan. Do not put location details or notes in browser storage.
export function useRecovery(stops,enabled) {
  const {prefs,save}=useContext(Daily)
  const owner=useContext(PreferenceOwner)
  const {workspace}=useContext(MapWorkspace)
  const key='trip-list/'+workspace
  const [pending,set]=useState(()=>enabled && prefs.recovery && preference(owner,key))
  const [failure,warn]=useState(false)
  const clear=()=>{warn(!remember(owner,key,null));set(null)}
  useEffect(()=>{
    if(!enabled || !prefs.recovery || pending)return
    const ids=references(stops)
    warn(!remember(owner,key,ids.length?ids:null))
  },[enabled,owner,key,prefs.recovery,pending,stops])
  return {pending,clear,failure,toggle:()=>{
    if(prefs.recovery)clear()
    save({recovery:!prefs.recovery})
  }}
}

export function Recover({recovery,stores,stops,append}) {
  const {found,missing}=resolveStores(stores,recovery.pending,stops)
  return <div className="visit-warning">
    <strong>Unsaved store list on this device</strong>
    {missing.length>0 && <p>Unavailable or missing coordinates · {missing.join(', ')}</p>}
    {found.length>0 && <Button onClick={()=>{if(append(found))recovery.clear()}}>Restore {found.length} stores</Button>}
    <Button onClick={()=>{if(window.confirm('Discard the saved store list?'))recovery.clear()}}>Discard list</Button>
  </div>
}

export function RouteDefaults({data,mode,recovery}) {
  const {prefs,save}=useContext(Daily)
  return <details><summary>My route defaults</summary>
    <div className="visit-stack">
      <label>Usual starting point<select aria-label="Usual starting point" value={prefs.place || ''} onChange={e=>save({place:e.target.value})}>
        <option value="">Most recently saved</option>
        {data.places.map(row=><option value={row.id} key={row.id}>{row.place.label}</option>)}
      </select></label>
      <label className="visit-option"><input type="checkbox" checked={prefs.method===mode}
        onChange={e=>save({method:e.target.checked?mode:null})}/>Use this route preference for new trips</label>
      <label className="visit-option"><input type="checkbox" checked={!!prefs.recovery}
        onChange={recovery.toggle}/>Remember unfinished store lists on this device</label>
      <small>New trips only. Keeps store numbers and IDs in order. Save your route to keep addresses, locks and other changes.</small>
    </div>
  </details>
}
