import React,{useContext,useEffect,useLayoutEffect,useRef,useState} from 'react'
import {createPortal} from 'react-dom'
import L from 'leaflet'
import {useEnabled} from './availability'
import {PreferenceOwner,preference,remember,MapWorkspace} from './preferences'
import {Pending,useResource} from './live'
import {Button} from './ui'

const icon=L.divIcon({className:'warehouse-pin',iconSize:[32,32],iconAnchor:[-8,38],
  html:'<svg width="32" height="32" viewBox="0 0 32 32" fill="#743898" stroke="white" stroke-width="2"><path d="M2 11L16 2L30 11V30H2Z"/><path d="M8 30V14H24V30M8 19H24M8 24H24"/></svg>'})
const located=r=>Number.isFinite(r.latitude)&&Number.isFinite(r.longitude)
const title=r=>'Warehouse '+r.number+' · '+r.name
function BusinessLinks({row}) {
  return <>
    {row.phone && <a href={'tel:'+row.phone}>{row.phone}</a>}
    {row.email && <a href={'mailto:'+row.email}>{row.email}</a>}
  </>
}

function WarehouseInfo({row,popup}) {
  const [notice,setNotice]=useState('')
  const address=[row.address,row.city,row.state,row.zip].filter(Boolean).join(', ')
  const coverage=[row.area,row.services.join(', ') || 'All services',row.start && 'From '+row.start,
    row.end && 'Through '+row.end,row.hours].filter(Boolean).join(' · ')
  useLayoutEffect(()=>{popup?.update()},[popup,notice])
  return <div className="warehouse-info">
    {popup && <strong>{title(row)}</strong>}
    {address && <div>{address} <Button type="button" onClick={async()=>{
      try {await navigator.clipboard.writeText(address);setNotice('Address copied')}
      catch {setNotice('Select the address to copy it manually.')}
    }}>Copy address</Button> <span role="status">{notice}</span></div>}
    <div>{coverage}</div>
    <BusinessLinks row={row}/>
    {row.links.filter(link=>link.active).map(link=><div key={link.id}>
      {link.roles.join(' / ')} · {link.name} <BusinessLinks row={link}/>
    </div>)}
  </div>
}

export default function WarehouseLayer({mapRef}) {
  const owner=useContext(PreferenceOwner)
  const {workspace,onExpired}=useContext(MapWorkspace)||{}
  const enabled=useEnabled()
  const [show,toggle]=useState(()=>!!preference(owner,'showWarehouses'))
  const [rev,refresh]=useState(0)
  const visible=workspace && enabled('Employees')
  const {data,error}=useResource(visible && show?'workspaces/'+workspace+'/support?map=1&rev='+rev:null,onExpired)
  const [selected,select]=useState(null)
  const markers=useRef(new Map())
  useEffect(()=>{
    const map=mapRef.current
    if(!map||!visible||!show||!data)return
    const layer=L.layerGroup().addTo(map)
    for(const r of data.rows.filter(located)){
      const popup=document.createElement('div')
      const marker=L.marker([r.latitude,r.longitude],{icon,title:title(r),alt:title(r),zIndexOffset:800})
        .bindPopup(popup,{className:'warehouse-popup',autoPanPadding:[12,12],maxWidth:245,maxHeight:230})
        .on('popupopen',event=>select({row:r,node:popup,popup:event.popup}))
        .on('popupclose',()=>select(current=>current?.node===popup?null:current))
        .addTo(layer)
      markers.current.set(r.id,marker)
    }
    return ()=>{layer.remove();markers.current.clear()}
  },[mapRef,visible,show,data])
  if(!visible)return null
  return <>
    {selected && show && data?.rows.includes(selected.row) &&
      createPortal(<WarehouseInfo key={selected.row.id} row={selected.row} popup={selected.popup}/>,selected.node)}
    <label className="checkbox-row"><input type="checkbox" checked={show} onChange={e=>{
      remember(owner,'showWarehouses',e.target.checked);toggle(e.target.checked);refresh(v=>v+1)
    }}/>Show warehouses</label>
    {show && (!data?<Pending error={error}/>:<details>
      <summary>🟪 Warehouses · {data.rows.length}</summary>
      {data.rows.map(r=><div key={r.id}>{located(r)?<Button type="button" onClick={()=>{
        mapRef.current.panTo([r.latitude,r.longitude]);markers.current.get(r.id)?.openPopup()
      }}>{title(r)}</Button>:title(r)+' · No coordinates'}<WarehouseInfo row={r}/></div>)}
    </details>)}
  </>
}
