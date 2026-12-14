import React, { useState } from 'react'
import { Button, Select, SearchBox } from './ui'
import { post, useResource, Pending } from './live'
import { Grid, Pager } from './workflows'
import SectionActions from './SectionActions'

const columns = {id:'Visit',run:'Run',cycle:'Cycle',store:'Store',technician:'Scheduled PMT',original:'Original date',date:'Scheduled date',replacement:'Current owner',
  state:'Decision',open:'Open orders',releases:'Release',orders:'Order numbers',reason:'Reason',other:'Other visits'}
const states = ['Completed','Already scheduled','Needs reassignment','Possible duplicate','Missing evidence',
  'Conflicting dates','Capacity exceeded','Earlier unfinished','Ready to schedule']

export default function DepartureReview({ workspace, run, effective, initial, navigate, onExpired, refreshed }) {
  const [expanded,setExpanded] = useState(!!initial)
  const [employee,setEmployee] = useState(initial || '')
  const [earlier,setEarlier] = useState(false)
  const [selected,setSelected] = useState([])
  const [result,setResult] = useState(null)
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState('')
  const [confirmed,setConfirmed] = useState(false)
  const [filter,setFilter] = useState('')
  const [search,setSearch] = useState('')
  const [hide,setHide] = useState(false)
  const [page,setPage] = useState(1)
  const root = 'workspaces/' + workspace
  const staff = useResource(expanded ? root + '/pmt-history/' + run : null,onExpired)
  const preview = result?.changes.length > 0
  function reset() {
    setSelected([]); setResult(null); setConfirmed(false); setPage(1); setError('')
  }
  async function review(ids,apply=false) {
    if (busy) return
    setBusy(true); setError('')
    try {
      const withdraw = ids.filter(id => result?.rows.find(row => row.id === id)?.survivor)
      const data = await post(root + '/pmt-reconciliation/' + run + '/departure',{
        employee:Number(employee), effective, earlier, selected:ids.filter(id => !withdraw.includes(id)), withdraw,
        ...(apply && {confirm:true,signature:result.signature}),
      })
      if (apply) {
        refreshed(data.moved,new Set(result.changes.map(row => row.owner)),data.withdrawn)
        setResult(null); setSelected([])
      } else {
        setResult(data); setSelected(ids); setPage(1)
      }
    } catch (problem) {
      if (problem.status === 401) onExpired()
      reset(); setError(problem.message)
    } finally {setBusy(false); setConfirmed(false)}
  }
  const rows = result?.rows || []
  const covered = rows.filter(r => ['Completed','Already scheduled'].includes(r.state))
  const shown = rows.filter(row => (!filter || filter === row.state) && (!hide || !covered.includes(row))
    && String(row.store).includes(search.trim()))
  return <>
    <Button aria-expanded={expanded} disabled={busy} onClick={() => setExpanded(!expanded)}>Reassign remaining work</Button>
    {expanded && <SectionActions title="Reassign remaining work" status={'Run #' + run + ' · Effective ' + effective}
      help="Use this after updating store ownership. Scan the departing technician’s full run. Select ready visits to move. For confirmed duplicate work, check both visits and their orders before selecting Withdraw duplicate. For example, a partly completed store keeps its date and only open orders appear on its updated route. The revision leaves assignments and other stops unchanged.">
      {staff.data ? <div className="filterbar">
        <Select label="Departing technician" value={employee} disabled={busy}
          options={[{value:'',label:'Choose a technician'},...staff.data.technicians.map(t => ({value:String(t.employee_id),label:t.technician}))]}
          onChange={id => {reset();setEmployee(id)}}/>
        <label className="checkbox-row"><input type="checkbox" disabled={busy} checked={earlier}
          onChange={e => {reset();setEarlier(e.target.checked)}}/>Check earlier months</label>
        <Button variant={selected.length ? 'secondary':'primary'} disabled={busy || !employee} onClick={() => review([])}>Scan remaining work</Button>
      </div> : <Pending error={staff.error}/>}
      {earlier && <p>Includes earlier published and imported PMT visits this year and the previous half-year cycle. Earlier runs are read-only here. Archived revisions and backlog are outside this scan.</p>}
      {error && <p role="alert">{error}</p>}
      {result && <>
        <div className="filterbar">
          {['',...states].map(state => <Button key={state} disabled={busy} aria-pressed={filter===state}
            onClick={() => {setFilter(state);setHide(false);setPage(1)}}>{state || 'All visits'} · {state ? rows.filter(row => row.state === state).length : rows.length}</Button>)}
        </div>
        <div className="filterbar">
          <SearchBox placeholder="Find store number…" value={search} onChange={value => {setSearch(value);setPage(1)}}/>
          <Button onClick={() => {setHide(!hide);setPage(1)}}>{hide ? 'Show excluded' : 'Hide work already covered'} · {covered.length}</Button>
        </div>
        <Grid columns={columns} id="id" rows={shown.slice((page-1)*25,page*25).map(row => ({
          ...row,releases:row.releases.join(', '),orders:row.orders.join(', '), other:row.other.join(' · '),
        }))} action={row => row.state === 'Ready to schedule' || row.survivor ? <label className="checkbox-row"> <input type="checkbox" disabled={busy || preview}
          aria-label={(row.survivor ? 'Withdraw duplicate for store ' : 'Move visit for store ') + row.store} checked={selected.includes(row.id)}
          onChange={event => setSelected(event.target.checked ? [...selected,row.id] : selected.filter(id => id!==row.id))}/>{row.survivor ? 'Withdraw duplicate' : 'Move visit'}</label> : row.earlier ? 'Earlier run · review only' : 'Protected'}/>
        {shown.length > 25 && <Pager total={shown.length} page={page} setPage={setPage} allowJump/>}
        {!preview ? <Button variant="primary" disabled={busy || !selected.length} onClick={() => review(selected)}>Preview {selected.length} selected visits</Button> : <>
          <h4>Proposed changes · {result.changes.length}</h4>
          <Grid id="id" rows={result.changes.map(row => ({...row,orders:row.orders.join(', '), other:row.other.join(' · ')}))} columns={{action:'Action',id:'Visit',store:'Store',technician:'From',replacement:'To',date:'Original date',orders:'Outstanding orders',other:'Keep existing stop',
            stop:'Original stop',proposed_stop:'New stop',before:'Receiver before',after:'Receiver after',target:'Monthly target'}}/>
          {result.changes.some(row => row.survivor) && <p role="alert">Confirm that the retained visits cover every listed order. Withdrawal marks the original visit superseded. Leave split visits and separate returns out of this selection.</p>}
          <p>Applying saves a snapshot and revises this published schedule. Ownership and other visits remain unchanged. Travel estimate unavailable.</p>
          <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)}/>Confirm these remaining visits</label>
          <div className="filterbar">
            <Button disabled={busy} onClick={() => review([])}>Cancel moves</Button>
            <Button variant="primary" disabled={!confirmed || busy} onClick={() => review(selected,true)}>Apply selected changes</Button>
          </div>
        </>}
      </>}
    </SectionActions>}
  </>
}
