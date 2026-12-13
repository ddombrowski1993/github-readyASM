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
