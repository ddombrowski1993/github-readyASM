import assert from 'node:assert/strict'
import test from 'node:test'
import {assignmentLayer} from '../prototype/src/assignmentLayer.js'

test('BET boundaries use resolved colors and the primary color follows each team',()=>{
  const stores=[1,2].map(id=>({bet_team_id:id,bet_team:'Team '+id,eligible:true}))
  const areas=['#007d57','#2563eb','#9b46d5'].map((display_color,i)=>({
    id:i+1,team_id:i===1?2:1,area_type:'Brand Enhancement',color:'#007d57',display_color
  }))
  const data={stores,areas,betColors:{1:'#007d57',2:'#2563eb'}}
  const layer=assignmentLayer(data,'bet','Brand Enhancement')
  assert.deepEqual(layer.areas.map(a=>a.color),areas.map(a=>a.display_color))
  assert.deepEqual(stores.map(layer.color),['#007d57','#2563eb'])
  assert.equal(layer.technicians.length,2)
})

test('Technician, supporting team and boundary colors stay distinct by identity',()=>{
  const stores=Array.from({length:45},(_,i)=>({id:i+1,pmt_id:i+1,pmt:i<2?'Same Name':'Member '+i,
    pmt_team_id:200+i,bet_team_id:1,bet_team:'BET West',eligible:true}))
  const areas=stores.map((row,index)=>({id:index+1,area_type:'PMT',team_id:row.pmt_team_id,color:'#ffffff'}))
  areas.push({id:55,area_type:'PMT',color:'#ffffff'},{id:56,area_type:'PMT',color:'#ffffff'})
  const result=assignmentLayer({stores,areas},'pmt','PMT')
  assert.equal(result.technicians.length,45)
  assert.equal(new Set(result.technicians.map(t=>t.label)).size,45)
  assert.equal(new Set(result.areas.map(a=>a.color)).size,47)
  for (const row of stores) assert.equal(result.areas[row.id-1].color,result.color(row))
  const reordered=assignmentLayer({stores:[...stores].reverse(),areas},'pmt','PMT')
  assert.deepEqual(reordered.areas,result.areas)
  assert.equal(assignmentLayer({stores,areas},'bet','Brand Enhancement').technicians.length,1)
  assert.equal(assignmentLayer({stores,areas},'calibration','Calibration').technicians.length,0)
  assert(areas.every(row=>row.color==='#ffffff'))
})

test('A large territory layer never reuses a rounded color or an existing outline',()=>{
  const stores=Array.from({length:1200},(_,i)=>({id:i+1, calibration_id:i+1, calibration:'Cal '+i, eligible:true}))
  const areas=stores.map(row=>({id:row.id, area_type:'Calibration', employee_id:row.id, employee_name:row.calibration}))
  areas.push({id:1500,area_type:'Calibration',color:'#2563eb'})
  const layer=assignmentLayer({stores,areas},'calibration','Calibration')
  const colors=new Set(layer.areas.map(area=>area.color))
  assert.equal(colors.size,1201)
  for(const reserved of ['#ffffff','#000000','#717780']) assert(!colors.has(reserved))
  for(const row of stores) assert.equal(layer.areas[row.id-1].color,layer.color(row))
  assert.deepEqual(assignmentLayer({stores:stores.slice(0,45),areas:areas.slice(0,45)},'calibration','Calibration').areas,
    layer.areas.slice(0,45))
})

test('Scenario stores keep live owner colors and team-only boundaries when reassigned',()=>{
  const stores=[{id:1,pmt_id:1,pmt:'One',pmt_team_id:4,eligible:true},
    {id:2,pmt_id:2,pmt:'Two',eligible:true}]
  const areas=[{id:10,area_type:'PMT',team_id:4},{id:20,area_type:'PMT',color:'#9b46d5'}]
  const live={stores,areas}
  const layer=assignmentLayer(live,'pmt','PMT')
  const proposed=[{id:1,pmt_id:2,pmt:'Two',eligible:true},
    {id:2,pmt_id:'future',pmt:'Next',eligible:true}]
  const plan=assignmentLayer({stores:proposed,areas:[]},'pmt','PMT',live)
  assert.equal(plan.color(proposed[0]),layer.color(stores[1]))
  assert.deepEqual(plan.areas,layer.areas)
  assert.equal(plan.areas[0].owner,'1')
  assert.equal(new Set([...plan.areas.map(a=>a.color),...proposed.map(plan.color)]).size,4)
  assert.equal(plan.technicians.find(t=>t.value==='1').color,layer.color(stores[0]))
  assert.equal(plan.technicians.find(t=>t.value==='2').color,plan.color(proposed[0]))
})

import { savedRouteLayer } from '../prototype/src/savedRouteLayer.js'

test('Saved PMT routes use identity colors across missing locations, months and reordered data',()=>{
  const rows = Array.from({length:18},(_,index)=>({
    employee_id:index+1, technician:index<2?'Same name':'Employee '+index, schedule_date:'2030-01-01',
    schedule_item_id:index+1, sequence_number:1, longitude:-82, latitude:40+index/100,
  }))
  const extra = [
    {...rows[0],schedule_item_id:20,sequence_number:2,latitude:null},
    {...rows[0],schedule_item_id:21,sequence_number:3,latitude:41},
    {...rows[0],schedule_item_id:22,sequence_number:1,latitude:42,schedule_date:'2030-02-01'},
  ]
  const scope = [...rows,...extra]
  const located = row => Number.isFinite(row.latitude)
  const all = savedRouteLayer(scope,scope,true,located)
  assert.equal(new Set(all.legend.map(item=>item.color)).size,18)
  assert.equal(new Set(all.legend.map(item=>item.label)).size,18)
  assert.equal(all.stores.length,20)
  assert.equal(all.missing.length,1)
  assert.deepEqual(all.routes,[[[-82,41],[-82,42]]])
  assert.deepEqual(all.routeColors,[all.legend[0].color])
  for (const row of all.stores) assert.equal(row.color,all.legend[row.employee_id-1].color)
  const reverse = [...scope].reverse()
  assert.deepEqual(savedRouteLayer(reverse,reverse,false,located).legend,all.legend)
  const single = [rows[0],...extra]
  const split = savedRouteLayer(single,scope,false,located)
  assert.deepEqual(split.routes,[])
  const connected = savedRouteLayer(single,scope,true,located)
  assert.deepEqual(connected.stores,split.stores)
  assert.deepEqual(connected.routeColors,[split.legend[1].color])
  assert.deepEqual(savedRouteLayer([extra[2]],scope,false,located).legend,[split.legend[1]])
})
