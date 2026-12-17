import React from 'react'
import {Warehouse} from 'lucide-react'
import {Button} from './ui'
import {storeTypes,typeCodes} from './storeTypes'
import {useEnabled} from './availability'
import './assignmentLegend.css'

function Dot({color='#2563eb',shape='',ring,children}){
  return <span aria-hidden="true" className={'legend-dot '+shape+(ring?' key-ring':'')}
    style={{'--map-marker':color,'--map-halo':ring}}>{children}</span>
}

function Item({icon,children}){
  return <div className="key-item"><span aria-hidden="true">{icon}</span>{children}</div>
}

export default function AssignmentLegend({service,teams,technicians,areas,technicianColor,employee,setEmployee,
  drawing,types,clusters,completion}){
  const warehouses=useEnabled()('Employees')
  const sample=technicians[0]?.color || '#2563eb'
  const toggle=value=>setEmployee(employee===value?'':value)
  return <>
    <h3>Map legend</h3>
    <h4>{service} · {teams?'Teams':'Technicians'}</h4>
    <div className="map-legend" aria-label="Technician legend">
      {technicians.map(tech=><Button key={tech.value} aria-pressed={employee===tech.value} onClick={()=>toggle(tech.value)}>
        <i style={{background:tech.color}}/>{tech.label}
      </Button>)}
      <Button aria-pressed={employee==='unassigned'} onClick={()=>toggle('unassigned')}>
        <Dot shape="target" color="#000000"/>Unassigned
      </Button>
      {areas.filter(a=>!a.owner || a.color!==technicianColor(a.owner)).map(a=><span key={a.id}>
        <i style={{background:a.color}}/>{a.area_name} · Boundary only</span>)}
    </div>
    <small>Select a name to filter. Select it again to clear.</small>
    <h4>Map symbols</h4>
    <Item icon={<Dot color={sample}/>}>Assigned store</Item>
    <Item icon={<Dot shape="target" color="#000000"/>}>Eligible and unassigned</Item>
    <Item icon={<Dot shape="target" color="#717780"/>}>Excluded from service</Item>
    <Item icon={<Dot shape="diamond target" color="#717780"/>}>CODO store</Item>
    <Item icon={<Dot shape="is-selected" color={sample}/>}>Selected store</Item>
    <Item icon={<span className="key-boundary" style={{color:sample}}/>}>Territory boundary</Item>
    {!drawing && <Item icon={<span className="key-base">⌂</span>}>Technician home base</Item>}
    {!drawing && warehouses && <Item icon={<Warehouse size={26} fill="#743898" color="white"/>}>Warehouse</Item>}
    {clusters && <Item icon={<Dot shape="route-number key-cluster" color={sample}>5</Dot>}>Grouped stores · count</Item>}
    {types && <>
      <h4>Store types</h4>
      {storeTypes.map(type=><Item key={type} icon={<b>{typeCodes[type]}</b>}>{type}</Item>)}
      <small>Letters combine on a single store.</small>
    </>}
    {completion && <>
      <h4>Service completion</h4>
      {completion==='Overall Completion' && <Item icon={<Dot color={sample} ring="#eab308"/>}>One service complete</Item>}
      <Item icon={<Dot color={sample} ring="#16a34a"/>}>{completion==='Overall Completion'?'Both services complete':completion+' complete'}</Item>
    </>}
    {drawing && <>
      <h4>Assignment review</h4>
      <Item icon={<Dot color={sample} ring="#16a34a"/>}>Included</Item>
      <Item icon={<Dot color={sample} ring="#ef4444"/>}>Excluded from change</Item>
      <Item icon={<span className="key-boundary" style={{color:'#ff7a00'}}/>}>Drawing or stretched area</Item>
    </>}
  </>
}
