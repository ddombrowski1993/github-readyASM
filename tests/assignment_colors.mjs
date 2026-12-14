import assert from 'node:assert/strict'
import test from 'node:test'
import {assignmentLayer} from '../prototype/src/assignmentLayer.js'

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
