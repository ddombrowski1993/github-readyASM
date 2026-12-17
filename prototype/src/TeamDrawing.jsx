import React, { useEffect, useState } from 'react'
import { Pending, post } from './live'
import { Button, Select } from './ui'
import { Grid, MapDownload, Pager } from './workflows'
import GeographicMap from './GeographicMap'
import BetDestination from './BetDestination'

export default function TeamDrawing({ path, layer, stores, areas, colorFor, targetFor, codeFor, legend, describe, onExpired, onSaved }) {
  const [teams,setTeams] = useState(null)
  const [roster,setRoster] = useState(null)
  const [inside,setInside] = useState([])
  const [team,setTeam] = useState('')
  const [target,setTarget] = useState(Math.max(1,Math.min(20, stores.length)))
  const [limit,setLimit] = useState(true)
  const [move,setMove] = useState(false)
  const [stretch,setStretch] = useState([0,0,0,0])
  const [drawing,setDrawing] = useState(null)
  const [extras,setExtras] = useState([])
  const [review,setReview] = useState(null)
  const [page,setPage] = useState(1)
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState('')
  const endpoint = path+'/auto'
  useEffect(()=>{
    let active = true
    post(endpoint,{action:'options',layer,members:layer==='bet'}).then(data=>{if(active){setRoster(data.roster);setTeams(data.teams)}})
      .catch(e=>{if(active)e.status===401 ? onExpired() : setError(e.message)})
    return ()=>{active=false}
  },[endpoint,layer,onExpired])

  function reset() {setReview(null);setError('');setPage(1)}
  async function submit(action,save=false,shape=drawing,extraIds=extras){
    setBusy(true)
    setError('')
    const draft = {action,layer,team:Number(team)}
    if(action==='drawing') Object.assign(draft,shape,{visible:stores.map(s=>s.id),versions:stores.map(s=>s.updated_at),extras:extraIds,move,
      count:limit ? Number(target) : null, stretch:stretch.map(Number)})
    try {
      const result = await post(endpoint,{...draft,apply:save,confirm:save,signature:review?.signature})
      if(save) onSaved(action==='drawing' ? 'Saved the boundary and '+result.saved+' store assignments.' :
        'Cleared the saved outline. Store assignments are unchanged.')
      else {setReview({...result,action}); setPage(1)}
    } catch(e) {
      setReview(null)
      if(e.status===401) onExpired()
      else setError(e.message)
    } finally { setBusy(false) }
  }

  if(!teams) return <Pending error={error}/>
  if(!teams.length && layer!=='bet') return <p>Create an active team for this service before drawing a team area.</p>
  const clearing=review?.action==='erase-outline'
  const included=new Set(review?.ids)
  const blocked=Object.values(review?.reasons||{}).filter(reason=>reason==='Moving disabled').length
  const capped=Object.values(review?.reasons||{}).filter(reason=>reason==='Outside target').length
  const rows=stores.filter(s=>review?.reasons[s.id]).map(s=>({
    id:s.id,store:s.store_number,city:s.city,current:[s[layer],s[layer+'_team']].filter(Boolean).join(' · ')||'Unassigned',
    proposed:included.has(s.id)? [layer==='bet'?s.bet:review.technician|| (layer==='calibration'?s.calibration:null),review.team].filter(Boolean).join(' · '):'Unchanged',
    decision:review.reasons[s.id]
  }))
  const overlays=[...areas]
  if(drawing){
    const {points,radius}=drawing
    overlays.push({area_name:'Drawing',color:'#2563eb',...(radius?{center:[points[0][1],points[0][0]],radius}:
      {geometry:{type:'Polygon',coordinates:[[...points,points[0]]]}})})
  }
  if(review?.bounds){
    const [s,n,w,e]=review.bounds
    overlays.push({area_name:'Stretched selection',color:'#ff7a00',geometry:{type:'Polygon',
      coordinates:[[[w,s],[w,n],[e,n],[e,s],[w,s]]]}})
  }
  const haloFor=s=>review?.reasons[s.id] ? included.has(s.id)?'#16a34a':'#ef4444':null
  const details=s=>[...describe(s),review?.reasons[s.id]].filter(Boolean)
  const controls=<>
    <p>Choose a destination team and draw around the stores. Stores inside are selected automatically. Review the drawing before saving. Changing map filters starts a new draft.</p>
    <div className="filterbar">
      {layer==='bet'?<BetDestination drawing path={path} teams={teams} roster={roster} value={team}
        change={v=>{reset();setTeam(v)}} disabled={busy} onExpired={onExpired}/>:
        <Select label="Destination team" value={team} disabled={busy} onChange={v=>{reset();setTeam(v)}}
          options={[{value:'',label:'Select a team'},...teams.map(t=>({value:String(t.id),label:t.name}))]}/>}
      <label className="checkbox-row"><input type="checkbox" checked={limit} disabled={busy}
        onChange={e=>{reset();setLimit(e.target.checked)}}/> Limit to target count</label>
      {limit && <label className="select-control">Stores to assign<input type="number" min="1" value={target}
        disabled={busy} onChange={e=>{reset();setTarget(e.target.value)}}/></label>}
      <label className="checkbox-row"><input type="checkbox" checked={move} disabled={busy}
        onChange={e=>{reset();setMove(e.target.checked)}}/> Allow moves from other teams in this service</label>
    </div>
    <details><summary>Stretch boundary by miles</summary><p>The orange box expands the selection. Only the blue outline is saved.</p>
      <div className="filterbar">{['North','South','East','West'].map((direction,i)=>
        <label className="select-control" key={direction}>{direction} miles<input type="number" min="0" max="250"
          value={stretch[i]} disabled={busy} onChange={e=>{reset();setStretch(stretch.map((v,j)=>i===j?e.target.value:v))}}/></label>)}</div>
    </details>
  </>
  return <div aria-busy={busy}>
    <GeographicMap title="Team assignment drawing" stores={stores} areas={overlays} focusStores fitKey={layer}
      autoSelect selectionHeader={controls} onStartSelection={reset}
      colorFor={colorFor} targetFor={targetFor} codeFor={codeFor} describe={details} haloFor={haloFor} legend={legend}
      selectionCount={new Set([...inside,...extras]).size}
      onSelection={busy?undefined:(ids,points,radius)=>{reset();setInside(ids);setDrawing({points,radius});setExtras([])}}
      selected={[...inside,...extras]} selectOnMarker onStore={drawing&&!busy?id=>{
        reset();setExtras(ids=>ids.includes(id)?ids.filter(v=>v!==id):[...ids,id])
      }:undefined}>
    {({drawing:editing,outline,finishSelection})=>{
      const reason=!team?'Choose a Destination team above. For a new one-person team, finish linking the employee first.'
        : editing&&!outline?'Finish the shape above to review the stores inside.'
        : !editing&&!drawing?'Draw a circle, rectangle or polygon to review.'
        : limit&&(!Number.isInteger(Number(target))||Number(target)<1)?'Enter a positive whole number for Stores to assign or turn off Limit to target count.':''
      return <>
    {reason && !busy && !clearing && <p className="thresholds">{reason}</p>}
    <div className="map-selection">
      {drawing && !editing && <><strong>{extras.length} extra stores</strong>
        <Button disabled={busy} onClick={()=>{reset();setDrawing(null);setInside([]);setExtras([])}}>Clear draft drawing</Button></>}
      <Button variant="primary" disabled={busy||!!reason} onClick={()=>{
        if(!editing) return submit('drawing')
        // React batches the new selection. Preview this exact outline, never the previous draft.
        const [,points,radius]=outline
        finishSelection()
        submit('drawing',false,{points,radius},[])
      }}>Review drawn stores</Button>
      {!editing && <Button disabled={busy||!team} onClick={()=>submit('erase-outline')}>Review clearing saved outline</Button>}
    </div>
    {error && <p role="alert">{error}</p>}
    {review && <div>
      <h3>{review.team}</h3>
      {clearing ? <p>Remove only this team's outline. All store assignments will remain in place.</p>:<>
        <p role="status">{review.ids.length} included in green · {rows.length-review.ids.length} excluded in red · {review.added} added by stretch</p>
        {blocked>0 && <p>{blocked} already assigned to another team. To transfer those stores, check <b>Allow moves from other teams in this service</b> and review again.</p>}
        {capped>0 && <p>{capped} outside the target. Increase <b>Stores to assign</b> or turn off <b>Limit to target count</b> and review again.</p>}
        {!rows.length && <p>No visible stores inside the drawing. Check your map filters and the outline.</p>}
        {!!rows.length && !included.size && !blocked && !capped && <p>No eligible stores. Check the service classification of the selected stores.</p>}
        <p>{review.replaces?'Replace the saved boundary':'Create a boundary'} and assign included stores. Other stores stay assigned.</p>
        <MapDownload title={review.team+' assignment preview'} filename={layer+'_drawing.html'} stores={stores}
          areas={overlays.map(a=>a.radius?{...a,geometry:review.geometry}:a)} color={colorFor} haloFor={haloFor}
          label={s=>review.reasons[s.id]||'Outside selection'} details={details} selected={extras}>Download drawing preview</MapDownload>
        <Grid rows={rows.slice((page-1)*25,page*25)} id="id" columns={{store:'Store',city:'City',current:'Current',proposed:'Proposed',decision:'Selection'}}/>
        <Pager page={page} setPage={setPage} total={rows.length}/>
      </>}
      <Button variant={clearing?'secondary':'confirm-boundary'} disabled={busy||(!clearing&&!review.ids.length)} onClick={()=>submit(review.action,true)}>
        {clearing?'Confirm clearing outline':'Confirm boundary and assignments'}</Button>
      <Button variant="cancel-boundary" disabled={busy} onClick={reset}>Cancel review</Button>
    </div>}
    </>
    }}
    </GeographicMap>
  </div>
}
