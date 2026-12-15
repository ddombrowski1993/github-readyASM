import React,{useContext,useEffect,useRef,useState} from 'react'
import L from 'leaflet'
import {useEnabled} from './availability'
import {PreferenceOwner,preference,remember,MapWorkspace} from './preferences'
import {Pending,useResource} from './live'
import {Button} from './ui'

const icon=L.divIcon({className:'warehouse-pin',iconSize:[32,32],iconAnchor:[-8,38],
  html:'<svg width="32" height="32" viewBox="0 0 32 32" fill="#743898" stroke="white" stroke-width="2"><path d="M2 11L16 2L30 11V30H2Z"/><path d="M8 30V14H24V30M8 19H24M8 24H24"/></svg>'})
const located=r=>Number.isFinite(r.latitude)&&Number.isFinite(r.longitude)
const title=r=>'Warehouse '+r.number+' · '+r.name
const description=r=>[r.address,r.city,r.state,r.zip,r.area,r.services.join(', ') || 'All services',
  r.start && 'From '+r.start,r.end && 'Through '+r.end,r.phone,r.email,r.hours,...r.links.filter(l=>l.active)
  .map(l=>[l.roles.join(' / '),l.name,l.phone,l.email].filter(Boolean).join(' '))].filter(Boolean).join(' · ')

export default function WarehouseLayer({mapRef}) {
  const owner=useContext(PreferenceOwner)
  const {workspace,onExpired}=useContext(MapWorkspace)||{}
  const enabled=useEnabled()
  const [show,toggle]=useState(()=>!!preference(owner,'showWarehouses'))
  const [rev,refresh]=useState(0)
  const visible=workspace && enabled('Employees')
  const {data,error}=useResource(visible && show?'workspaces/'+workspace+'/support?map=1&rev='+rev:null,onExpired)
  const markers=useRef(new Map())
  useEffect(()=>{
    const map=mapRef.current
    if(!map||!visible||!show||!data)return
    const layer=L.layerGroup().addTo(map)
    for(const r of data.rows.filter(located)){
      const popup=document.createElement('div')
      const heading=document.createElement('strong')
      heading.textContent=title(r)
      popup.append(heading,document.createElement('br'),document.createTextNode(description(r)))
      const marker=L.marker([r.latitude,r.longitude],{icon,title:title(r),alt:title(r),zIndexOffset:800})
        .bindPopup(popup,{autoPan:false}).addTo(layer)
      markers.current.set(r.id,marker)
    }
    return ()=>{layer.remove();markers.current.clear()}
  },[mapRef,visible,show,data])
  if(!visible)return null
  return <>
    <label className="checkbox-row"><input type="checkbox" checked={show} onChange={e=>{
      remember(owner,'showWarehouses',e.target.checked);toggle(e.target.checked);refresh(v=>v+1)
    }}/>Show warehouses</label>
    {show && (!data?<Pending error={error}/>:<details>
      <summary>🟪 Warehouses · {data.rows.length}</summary>
      {data.rows.map(r=><div key={r.id}>{located(r)?<Button type="button" onClick={()=>{
        mapRef.current.panTo([r.latitude,r.longitude]);markers.current.get(r.id)?.openPopup()
      }}>{title(r)}</Button>:title(r)+' · No coordinates'}<p>{description(r)}</p></div>)}
    </details>)}
  </>
}
