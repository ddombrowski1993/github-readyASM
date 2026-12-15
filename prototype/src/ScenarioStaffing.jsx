import React, { useState } from 'react'
import { useEnabled } from './availability'
import { Button, SearchBox, Select } from './ui'
import { Grid, Pager } from './workflows'
import SectionActions from './SectionActions'

const options = [{value:'coverage',label:'Fewest store changes'}, {value:'capacity',label:'Balance available capacity'},
  {value:'distance',label:'Reduce straight-line miles'}]

function Locks({ title, items, value, change }) {
  return <details><summary>{title} · {value.length}</summary>
    <div style={{maxHeight:210,overflow:'auto'}}>
      {items.map(({id,name}) => <label className="checkbox-row" key={id}>
        <input type="checkbox" checked={value.includes(id)}
          onChange={e => change(e.target.checked ? [...value,id] : value.filter(k => k !== id))} />{name}
      </label>)}
    </div>
  </details>
}

function SelectedImpact({preview,selected,layer}) {
  const chosen = new Set(selected)
  const rows = preview.distribution.map(r => ({...r,planned:r.before,plannedOrders:r.prior_orders}))
  const byId = new Map(rows.map(r => [r.id,r]))
  let uncovered = preview.unassigned
  let visits = 0
  for(const move of preview.moves) {
    if(!chosen.has(move.id)) continue
    if(move.source == null) uncovered--
    if(move.visits != null) visits += move.visits
    for(const [id,delta] of [[move.source,-1],[move.target,1]]) {
      const row = byId.get(id)
      if(!row) continue
      row.planned += delta
      if(row.plannedOrders != null && move.orders != null) row.plannedOrders += delta * move.orders
    }
  }
  for(const row of rows) {
    row.shortfall = row.capacity == null ? null : Math.max(0,row.planned-row.capacity)
  }
  return <>
    <p role="status">With {chosen.size} selected · {uncovered} uncovered {uncovered===1?'store':'stores'}
      {preview.moves.some(m => m.visits != null) && ' · '+visits+' published '+(visits===1?'visit':'visits')+' affected'}
    </p>
    <Grid id="id" rows={rows} columns={{name:'Recipient',before:'Current proposal',planned:'With selection',
      capacity:'Available stores',shortfall:'Selected shortfall',after:'With all moves',
      ...(layer==='pmt' && {workdays:'Available workdays',period_days:'Period workdays'}),
      ...(preview.source && {prior_orders:'Known open before',plannedOrders:'Known open with selection',orders:'Known open with all moves'})}} />
  </>
}

function StoreChanges({stores,recipient,date,run}) {
  const [direction,setDirection] = useState('gain')
  const [search,find] = useState('')
  const [selected,choose] = useState([])
  const [page,turn] = useState(1)
  const losing = direction==='lose'
  const owned = stores.filter(row=>row.target===recipient.id).length
  const candidates = stores.filter(row=>(row.target===recipient.id)===losing)
  const matches = candidates.filter(row=>[row.store,row.city,row.address,row.after]
    .some(value=>String(value||'').toLowerCase().includes(search.trim().toLowerCase())))
  const picked = new Set(selected)
  const count = owned + (losing ? -selected.length : selected.length)
  return <details>
    <summary>Test gained or lost stores</summary>
    <p>Use existing stores in this scenario. A gain transfers them to this recipient. A loss leaves them uncovered for redistribution.
      The effective date applies to the entire staffing plan. Live ownership and published visits stay unchanged.</p>
    <div className="filterbar">
      <Select label="Store change" value={direction} onChange={value=>{setDirection(value);choose([]);find('');turn(1)}}
        options={[{value:'gain',label:'Gain stores'},{value:'lose',label:'Lose stores'}]}/>
      <SearchBox placeholder="Find stores in this simulation" value={search} onChange={value=>{find(value);turn(1)}}/>
    </div>
    <p role="status">{recipient.display_name || recipient.name} · {owned} → {count} {count===1?'store':'stores'} · {selected.length} selected across all pages</p>
    {matches.length ? <Grid id="id" rows={matches.slice((page-1)*25,page*25)}
      columns={{store:'Store',city:'City',after:'Current proposal'}}
      action={row=><label className="checkbox-row"><input type="checkbox" checked={picked.has(row.id)}
        onChange={()=>choose(picked.has(row.id)?selected.filter(id=>id!==row.id):[...selected,row.id])}/>
        {losing?'Lose':'Gain'} store {row.store}</label>}/> : <p>No matching stores.</p>}
    {matches.length>25 && <Pager total={matches.length} page={page} setPage={turn} allowJump/>}
    {!!selected.length && <p>Selected stores · {candidates.filter(row=>picked.has(row.id)).map(row=>row.store).join(', ')}</p>}
    <div className="filterbar">
      <Button disabled={!date || !selected.length} onClick={()=>run({
        action:'store-change',person:recipient.id,date,direction,stores:selected
      })}>Save simulated store changes</Button>
      <Button disabled={!selected.length} onClick={()=>choose([])}>Clear simulated selection</Button>
    </div>
  </details>
}

export default function ScenarioStaffing({data,layer,run}) {
  const enabled = useEnabled()
  const [tool,choose] = useState('')
  const [person,setPerson] = useState('')
  const [date,setDate] = useState(data.staffing.date || data.date || new Date().toISOString().slice(0,10))
  const [count,setCount] = useState('')
  const [criteria,setCriteria] = useState({objective:'coverage',stores:[],people:[],regions:[]})
  const [preview,show] = useState(null)
  const [selected,select] = useState([])
  const [page,setPage] = useState(1)
  const unresolved = preview?.unresolved.reduce((total,r) => total+(r.needed ?? 1),0)
  const recipient = data.recipients.find(r => String(r.id) === person)
  const names = data.recipients.map(r => ({id:r.id,name:r.display_name || r.name}))
  const limits = names.filter(r => data.staffing.limits[r.id] != null)
    .map(r => r.name+' · '+data.staffing.limits[r.id]+(data.staffing.limits[r.id]===1?' store':' stores')).join(', ')
  const states = [...new Set(data.stores.map(r => r.state).filter(Boolean))].sort()
  const uncovered = data.stores.filter(r => r.target == null)
  function update(values) {
    setCriteria({...criteria,...values})
    show(null); select([]); setPage(1)
  }
  async function calculate() {
    update({})
    show(await run({action:'balance',date,...criteria}))
  }
  return <SectionActions title="Scenario staffing and coverage" status={uncovered.length+' uncovered stores'}
    help="Test a staffing change here before publishing assignments. Set capacity to zero to remove a technician from this proposal. For example, redistribute only two of five uncovered stores and save the rest for later. Staff records and schedules stay unchanged.">
    <div className="filterbar">
      <Button aria-pressed={tool==='staff'} onClick={() => choose('staff')}>Simulate staffing changes</Button>
      <Button aria-pressed={tool==='balance'} onClick={() => choose('balance')}>Balance territories</Button>
      {data.can_undo && <Button onClick={() => run({action:'undo-planning'})}>Undo last planning change</Button>}
    </div>
    {data.staffing.date && <p>Planning effective from {data.staffing.date}{limits && ' · '+limits}</p>}
    {uncovered.length > 0 && <details><summary>Uncovered stores · {uncovered.length}</summary>
      <p>{uncovered.map(r => r.store).join(', ')}</p>
    </details>}
    {tool && <label>Planning effective date <input type="date" value={date} onChange={e => {setDate(e.target.value); update({})}} /></label>}
    {tool === 'staff' && <>
      <p>Enter planned stores through the end of this half-year. {layer==='pmt' && 'Enter the limit before deductions for approved leave and hire dates.'} Zero removes the recipient and uncovers their scenario stores. Use Planning profiles below to add a future hire.</p>
      <div className="filterbar">
        <Select label="Simulated recipient" value={person} onChange={id => {setPerson(id);setCount('')}}
          options={[{value:'',label:'Choose recipient'},...names.map(r => ({value:String(r.id),label:r.name}))]}/>
        <label>Available stores <input type="number" min="0" max="10000" value={count} onChange={e => setCount(e.target.value)} /></label>
        <Button variant="primary" disabled={!date || !recipient || count===''} onClick={() => run({
          action:'staffing',person:recipient.id,limit:Number(count),date
        })}>Save staffing simulation</Button>
      </div>
      {!recipient ? <p>Choose a recipient to test gained or lost stores.</p> : data.staffing.removed.includes(recipient.id)
        ? <p>Restore capacity before moving stores to this recipient.</p>
        : <StoreChanges key={person} stores={data.stores} recipient={recipient} date={date} run={run}/>}
    </>}
    {tool==='balance' && <>
      <p>{layer==='pmt' && 'Estimated PMT slots use each month’s share of available weekdays, excluding company holidays, approved leave, days before hire and dates booked for another service. A staffing limit replaces monthly targets and scales with available days in the selected period. Totals round down.'} Travel uses straight-line base distance.</p>
      <Select label="Balancing objective" value={criteria.objective} onChange={objective => update({objective})}
        options={layer==='pmt' && enabled('equipment') ? [...options,{value:'orders',label:'Balance open orders'}] : options} />
      <Locks title="Lock people or teams" items={names} value={criteria.people} change={people => update({people})} />
      <Locks title="Lock stores" items={data.stores.map(r => ({id:r.id,name:r.store}))} value={criteria.stores} change={stores => update({stores})} />
      <Locks title="Lock states" items={states.map(name => ({id:name,name}))} value={criteria.regions} change={regions => update({regions})} />
      <Button disabled={!date} variant="primary" onClick={calculate}>Balance remaining work</Button>
      {preview && <>
        <h4>{preview.moves.length} proposed moves · {unresolved} unresolved</h4>
        <p>{preview.start} through {preview.end} · {preview.source ? preview.source.file+' as of '+preview.source.date+' · '+preview.missing+' stores without reliable order counts' : 'Order counts unavailable'}</p>
        <SelectedImpact preview={preview} selected={selected} layer={layer}/>
        {!!preview.unresolved.length && <details><summary>Review unresolved stores after all moves</summary>
          <Grid rows={preview.unresolved} columns={{store:'Store',reason:'Reason'}} />
        </details>}
        <Grid id="id" rows={preview.moves.slice((page-1)*25,page*25)} columns={{store:'Store',before:'From',after:'To',
          reason:'Reason',orders:'Open orders',visits:'Published visits in period',prior:'Previous miles',miles:'Proposed miles'}}
          action={row => <label className="checkbox-row"><input type="checkbox" checked={selected.includes(row.id)}
            onChange={e => select(e.target.checked ? [...selected,row.id] : selected.filter(k => k!==row.id))}/>Accept store {row.store}</label>} />
        {preview.moves.length > 25 && <Pager total={preview.moves.length} page={page} setPage={setPage} />}
        <p>Unchecked suggestions are discarded. Only selected assignments will change in this scenario.</p>
        <Button variant="primary" disabled={!selected.length} onClick={() => run({
          action:'accept-balance',date,...criteria,selected,signature:preview.signature
        })}>Save {selected.length} selected moves</Button>
      </>}
    </>}
  </SectionActions>
}
