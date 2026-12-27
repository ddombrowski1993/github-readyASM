import React, {useState} from 'react'
import GeographicMap from './GeographicMap'
import {Button} from './ui'
import {address, title, finished, keyFor} from './visitLookup'

const endpoint = '#7446af', complete = '#087653', upcoming = '#2563eb'
function routePoints(start, stops, end, restarts=[]) {
  const points = []
  if (start) points.push({...start,id:'start',number:end==='same'?'S/E':'S',
    markerLabel:end==='same'?'Start and finish':'Start',color:endpoint})
  stops.forEach((s,i)=>{
    points.push({...s,id:keyFor(s),number:i+1,color:finished(s)?complete:upcoming,
    markerLabel:(i+1)+' · '+title(s)+(finished(s)?' · Done':' · Upcoming')+(end==='last'&&i===stops.length-1?' · Finish':'')})
    const resume = restarts.find(r=>r.after===i+1)
    if (resume) points.push({...resume,id:'resume-'+i,number:'R',color:endpoint,markerLabel:'Resume · '+title(resume)})
  })
  if (end && typeof end==='object') points.push({...end,id:'end',number:'E',markerLabel:'Finish',color:endpoint})
  return points
}

export function useVisitFocus() {
  const [active,highlight] = useState(null)
  const [focusPoint,pan] = useState(null)
  function locate(row) {
    highlight(keyFor(row))
    pan({...row})
    requestAnimationFrame(()=>document.querySelector('.visit-map')?.scrollIntoView({block:'nearest'}))
  }
  return {active, highlight, locate, focusPoint}
}

export function VisitMap({start,end,stops,restarts,inventory,add,focus,fitKey,asm}) {
  const [show,toggle] = useState(true)
  const points = routePoints(start,stops,end,restarts)
  const ids = new Set(points.map(p=>p.id))
  const available = inventory?.filter(s=>s.latitude!=null && !ids.has(s.store_id)) || []
  const markers = show && inventory ? [...points,...available.map(s=>({...s,id:s.store_id,color:'#64748b'}))] : points
  const path = end==='same' && start && stops.length ? [...points,start] : points
  const legs = path.slice(1).map((s,i)=>[path[i],s].map(row=>[row.longitude,row.latitude]))
  function pick(id) {
    if (!ids.has(id)) add(available.find(s=>s.store_id===id))
    focus.highlight(id)
    const item = document.getElementById('visit-stop-'+id)
    if (item && !document.fullscreenElement && !document.querySelector('.geographic-map-expanded')) {
      item.scrollIntoView({block:'nearest'})
    }
  }
  return <div className="visit-map">
    {inventory && <div className="visit-actions">
      <label className="map-inventory"><input type="checkbox" checked={show} onChange={e=>toggle(e.target.checked)}/>
        Available stores ({available.length})</label>
      <small>{show?'Tap a gray store to add it.':'Showing your route only.'}</small>
    </div>}
    <GeographicMap stores={markers} title="Personal route map" routes={legs}
      fitKey={fitKey+'-'+show} clusterStores={!!inventory && show} numberFor={s=>s.number} colorFor={s=>s.color}
      describe={s=>[s.label,address(s),s.store_id && asm && 'ASM · '+asm,s.day]}
      selectOnMarker stopPopup onStore={pick} selected={focus.active==null?[]:[focus.active]} focusPoint={focus.focusPoint}
      routeColors={path.slice(1).map(s=>finished(s)?complete:upcoming)}/>
    <small className="visit-key"><span>Start / end</span><span>Upcoming</span><span>Completed</span>{!!restarts?.length && <b>R · Resume</b>}<em>Lines show stop order only.</em></small>
  </div>
}

export function RouteDownloads({route,base,stops}) {
  const url = '/api/'+base+'/route?id='+route.id+'&version='+route.version+'&format='
  async function download() {
    const {downloadMap} = await import('./assignmentMapExport')
    const points = routePoints(route.start,stops,route.end,route.restarts)
    const path = route.end==='same' ? [...points,points[0]] : points
    downloadMap({title:route.name+' · '+route.day+' · '+stops.length+' destinations · '+route.miles+' mi · ~'+route.minutes+' min · '+(route.road?'OSRM road estimates':'Straight-line estimates at '+route.speed+' mph')+' · Lines show stop order',
      filename:'personal_route_'+route.id+'.html',stores:points,color:s=>s.color,nameFor:s=>s.markerLabel,
      label:s=>s.color===endpoint?'Start / end':finished(s)?'Completed':'Upcoming',numberFor:s=>s.number,
      path:path.map(s=>[s.latitude,s.longitude]),details:s=>[s.label,address(s),s.day,
        s.miles!=null?s.miles+' mi · ~'+s.minutes+' min':'',
        (s.id==='end'||s.number==='S/E')?'Finish leg · '+route.return_miles+' mi · ~'+route.return_minutes+' min':'']})
  }
  return <div className="visit-actions">
    <a className="button secondary" href={url+'xlsx'}>Excel route</a>
    <a className="button secondary" href={url+'pdf'}>PDF route</a>
    <Button onClick={download}>HTML map</Button>
    <small>Includes private locations.</small>
  </div>
}
