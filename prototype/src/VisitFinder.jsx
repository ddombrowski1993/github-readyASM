import React, {useContext,useMemo,useState} from 'react'
import L from 'leaflet'
import {Daily} from './everyday'
import {Button} from './ui'
import {useResource} from './live'
import {address,localNow} from './visitLookup'

// Only keep references. Verify ID and number against the current inventory on every use.
export const references=rows=>rows.filter(r=>r.store_id && !r.skipped).map(r=>[r.store_id,r.store_number])
export function resolveStores(stores,refs,existing) {
  const indexed=new Map(stores.map(s=>[s.store_id,s]))
  const found=[],missing=[]
  const seen=new Set(existing.map(s=>s.store_id))
  for(const [id,number] of refs){
    const row=indexed.get(id)
    if(!row || row.store_number!==number || row.latitude==null){missing.push(number);continue}
    if(!seen.has(id)){found.push(row);seen.add(id)}
  }
  return {found,missing}
}

function Finder({base,stores,start,existing,append,onExpired}) {
  const {prefs,save}=useContext(Daily)
  const [name,rename]=useState('')
  const [group,choose]=useState('')
  const [city,filter]=useState('')
  const [region,limit]=useState('')
  const [gap,days]=useState('')
  const [work,requireWork]=useState('')
  const [distance,radius]=useState('')
  const [near,center]=useState('start')
  const [page,show]=useState(1)
  const {data,error}=useResource(base+'/finder',onExpired)
  const info=useMemo(()=>new Map(data?.stores.map(r=>[r.store_id,r])),[data])
  const regions=useMemo(()=>[...new Set(data?.stores.flatMap(r=>['area','district','market'].filter(k=>r[k]).map(k=>k+' · '+r[k])))].sort(),[data])
  const groups=Array.isArray(prefs.storeGroups)?prefs.storeGroups:[]
  const selected=groups.find(r=>r.name===group)
  const saved=selected && resolveStores(stores,selected.refs,[])
  const current=references(existing)
  const choices=useMemo(()=>{
    const added=new Set(existing.map(r=>r.store_id))
    const anchors=(near==='start'?[start]:existing.filter(s=>!s.skipped)).filter(Boolean)
    const threshold=Date.parse(localNow().day)-(Number(gap)-1)*86400000
    return (saved?.found || stores).filter(s=>{
      const id=s.store_id
      const meta=info.get(id)
      if(added.has(id) || !meta || meta.store_number!==s.store_number)return false
      if(city.trim() && !(s.city||'').toLowerCase().includes(city.trim().toLowerCase()))return false
      if(region && !['area','district','market'].some(k=>k+' · '+meta[k]===region))return false
      if(gap && meta.last_visit && (gap==='never'||Date.parse(meta.last_visit)>=threshold))return false
      if(work==='equipment'?!data.equipment?.counts[id]:work && !meta[work])return false
      if(distance && (s.latitude==null || !anchors.some(a=>
        L.latLng(a.latitude,a.longitude).distanceTo([s.latitude,s.longitude])/1609.344<=Number(distance))))return false
      return true
    })
  },[existing,near,start,gap,saved,stores,info,city,region,work,data,distance])
  const valid=choices.filter(s=>s.latitude!=null)
  const fields={planned:'Open annual appointments',...(data?.stores.some(s=>'followup' in s)?{followup:'Open follow-ups'}:{}),
    ...(data?.equipment?{equipment:'Open equipment orders · '+data.equipment.day}:{})}
  return <div className="visit-stack" onChange={()=>show(1)}>
    {groups.length>0 && <div className="visit-fields">
      <label>Store group<select aria-label="Store group" value={group} onChange={e=>choose(e.target.value)}>
        <option value="">All stores</option>{groups.map(g=><option key={g.name}>{g.name}</option>)}</select></label>
      {selected && <Button onClick={()=>{
        if(window.confirm('Remove the saved group '+group+'?')){save({storeGroups:groups.filter(g=>g!==selected)});choose('')}
      }}>Delete group</Button>}
    </div>}
    {saved?.missing.length>0 && <p role="alert">Unavailable or missing coordinates · {saved.missing.join(', ')}</p>}
    <div className="visit-fields">
      <label>City contains<input type="search" value={city} onChange={e=>filter(e.target.value)}/></label>
      {regions.length>0 && <label>Area, district or market<select aria-label="Region" value={region} onChange={e=>limit(e.target.value)}>
        <option value="">All regions</option>{regions.map(r=><option key={r}>{r}</option>)}</select></label>}
      <label>Visit gap<select aria-label="Visit gap" value={gap} onChange={e=>days(e.target.value)}>
        <option value="">Any last check-in</option><option value="never">Never checked in by me</option>
        {[30,60,90].map(n=><option key={n} value={n}>No check-in in {n} days</option>)}</select></label>
      <label>Work to review<select aria-label="Work to review" value={work} onChange={e=>requireWork(e.target.value)}>
        <option value="">Any work</option>{Object.entries(fields).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
      <label>Within miles<input type="number" min="1" value={distance} placeholder="Any distance" onChange={e=>radius(e.target.value)}/></label>
      {distance && <label>Measure from<select aria-label="Measure from" value={near} onChange={e=>center(e.target.value)}>
        <option value="start">Starting point</option><option value="stops">Any selected stop</option></select></label>}
    </div>
    {distance && <small>Approximate straight-line distance. {near==='start'&&!start?'Confirm a start first.':
      near==='stops'&&!existing.length?'Add a stop first.':''}</small>}
    {error?<p role="alert">{error}</p>:!data?<p>Checking stores…</p>:<>
      <small>{choices.length} matches outside this route · {choices.length-valid.length} missing coordinates</small>
      {choices.slice(0,page*8).map(s=><div key={s.store_id} className="visit-row">
        <span className="visit-label"><strong>Store {s.store_number}</strong>{address(s)}
          <small>{s.latitude==null?'Missing coordinates':info.get(s.store_id)?.last_visit || 'No personal check-in'}</small></span>
        <Button disabled={s.latitude==null} onClick={()=>append([s])}>Add {s.store_number}</Button>
      </div>)}
      {choices.length>page*8 && <Button onClick={()=>show(page+1)}>Show more stores</Button>}
      {valid.length>0 && (valid.length+existing.length>100?<p>Narrow the list to stay within 100 stops.</p>:
        <Button onClick={()=>{if(window.confirm('Add '+valid.length+' matching stores with coordinates?'))append(valid)}}>
          Add all {valid.length} matches with coordinates</Button>)}
    </>}
    {!!current.length && <details><summary>Save current stores as a group</summary>
      <p>Keep these {current.length} store references on this device. Custom destinations and skipped stops are excluded.</p>
      <label>Group name<input maxLength={50} value={name} onChange={e=>rename(e.target.value)}/></label>
      <Button disabled={!name.trim()} onClick={()=>{
        const title=name.trim()
        if(groups.some(g=>g.name===title) && !window.confirm('Replace '+title+' with the current stores?'))return
        save({storeGroups:[...groups.filter(g=>g.name!==title),{name:title,refs:current}]})
        rename('');choose(title)
      }}>Save store group</Button>
    </details>}
  </div>
}

export function VisitFinder(props) {
  const [expanded,set]=useState(false)
  return <details className="visit-finder" onToggle={e=>set(e.currentTarget.open)}>
    <summary>Find stores for this trip</summary>
    {expanded && <Finder {...props}/>}
  </details>
}
