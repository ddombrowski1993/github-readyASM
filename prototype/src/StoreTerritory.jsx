import React, { useMemo, useState } from 'react'
import GeographicMap, { located } from './GeographicMap'
import { Pending, post, useResource } from './live'
import { Button, Panel, SearchBox, Select } from './ui'
import { Grid, Pager } from './workflows'

function metroGroups(stores) {
  const groups = new Map()
  for (const row of stores) {
    if (!row.metro) continue
    if (!groups.has(row.metro)) groups.set(row.metro, { name:row.metro, ids:[], center:[0,0] })
    const group = groups.get(row.metro)
    group.ids.push(row.id)
    group.center[0] += row.latitude
    group.center[1] += row.longitude
  }
  return [...groups.values()].map(g => ({ ...g, center:g.center.map(n => n/g.ids.length) }))
    .sort((a,b) => b.ids.length-a.ids.length || a.name.localeCompare(b.name))
}

const describe = row => [row.store_name, row.address, row.city, row.metro].filter(Boolean)
const color = () => '#215c99'
const columns = { store_number:'Store', city:'City', address:'Address', metro:'Planning area' }

const actions = { transfer:'Transfer to Another ASM', pool:'Release to Unassigned Stores', local:'Remove From My Territory',
  accept:'Accept transfer', decline:'Decline transfer', claim:'Claim stores', cancel:'Cancel transfer',
  return:'Return to my territory', reverse:'Reverse transfer' }
const views = {own:'My Stores', all:'All Authorized ASM Stores', available:'Unassigned Stores',
  pending:'Pending Transfers', inactive:'Inactive Stores', history:'Transfer history'}
const matchesQuery = (r,q) => [r.store_number,r.store_name,r.address,r.city,r.state,r.owner,r.metro || 'Unmapped']
  .join(' ').toLowerCase().includes(q.trim().toLowerCase())

function TransferReview({ path, operation, batch, ids, recipients, onRefresh, onExpired, canSave }) {
  const [recipient, setRecipient] = useState('')
  const [retain, setRetain] = useState(batch?.retain ?? true)
  const [preview, show] = useState(null)
  const [page, setPage] = useState(1)
  const [error, problem] = useState('')
  const [busy, wait] = useState(false)
  const [confirmed, confirm] = useState(false)
  const offer = operation==='transfer'
  function clear() { show(null); confirm(false); problem(''); setPage(1) }
  async function send(save) {
    wait(true); problem('')
    try {
      const result = await post(path,{action:'handoff',operation,batch:batch?.id,ids,recipient:Number(recipient),
        retain,confirm:save,review:preview?.review})
      if (save) onRefresh(result)
      else show(result)
    } catch (e) {
      clear()
      if(e.status===401) onExpired()
      else problem(e.message)
    } finally { wait(false) }
  }
  return <>
    <div className="filterbar">
      {offer && <Select label="Receiving ASM" value={recipient} options={[{label:'Choose an authorized ASM',value:''},...recipients]}
        onChange={v=>{clear();setRecipient(v)}} />}
      {['transfer','pool','accept','claim'].includes(operation) && batch?.retain!==false &&
        <label className="checkbox-row"><input type="checkbox" checked={retain} disabled={busy}
          onChange={e=>{clear();setRetain(e.target.checked)}}/>Retain matching service assignments</label>}
      {!preview && <Button variant="primary" disabled={busy || (offer && !recipient)} onClick={()=>send(false)}>Preview {actions[operation].toLowerCase()}</Button>}
    </div>
    {offer && <p>Stores stay with you until the receiving ASM accepts. The totals below project acceptance.</p>}
    {operation==='pool' && <p>These stores will leave your active list and remain available to your authorized ASM group until claimed. You can take them back while unclaimed.</p>}
    {error && <p role="alert">{error}</p>}
    {preview && <>
      <div className="import-counts">
        <span>{preview.source}<b>{preview.before} → {preview.after} active stores</b></span>
        {preview.target && <span>{preview.target}<b>{preview.target_before} → {preview.target_after} active stores</b></span>}
      </div>
      <p>Schedules, GPS history and existing work stay in their original workspaces. Schedule counts include historical records. Matches require an active employee with the same employee number and role, or an active team with the same name and type.</p>
      <Grid columns={{store:'Store',assignments:'Service assignments',scheduled:'Source schedule rows',receiving:'Receiving schedule rows'}}
        rows={preview.rows.slice((page-1)*25,page*25)} />
      <Pager page={page} setPage={setPage} total={preview.rows.length} allowJump />
      {canSave ? <>
        <label className="checkbox-row"><input type="checkbox" checked={confirmed} disabled={busy} onChange={e=>confirm(e.target.checked)}/>
          I reviewed all {preview.rows.length} stores and the assignment and schedule impacts.</label>
        <Button explain="Store handoff" variant="primary" disabled={busy || !confirmed} onClick={()=>send(true)}>Confirm {actions[operation].toLowerCase()}</Button>
      </> : <p>Close the store form or workbook before confirming.</p>}
    </>}
  </>
}

function StoreView({ view, path, sharing, ...props }) {
  const lists = ['all','inactive'].includes(view)
  const result = useResource(lists ? path+'?view='+view : null,props.onExpired)
  const [query, search] = useState('')
  const [page,setPage] = useState(1)
  const [focus,setFocus] = useState('')
  const [operation,setOperation] = useState('')
  const [overview,setOverview] = useState(true)
  const batches = (sharing?.batches || []).filter(b=>view==='history' || b.state===view)
  const batch = batches.find(b=>b.id===focus)
  const rows = (lists ? result.data?.stores || [] : (batch?[batch]:batches).flatMap(b=>
    b.stores.map(r=>({...r,batch:b.id,id:b.id+'-'+r.store_number,owner:b.sender}))))
  const shown = rows.filter(r=>matchesQuery(r,query))
  const groups = metroGroups(shown)
  function filter(v) { search(v);setPage(1) }
  function selectBatch(id) { setOperation('');setFocus(id);filter('') }
  if(lists && !result.data) return <Pending error={result.error}/>
  return <Panel title={views[view]} className="territory-planner"
    subtitle={lists?'Read-only view. Search applies to the list and the map together.':'Select a handoff to review its complete store list and history. Actions apply to the entire handoff.'}>
    {!!result.data?.unavailable?.length && <p role="status">Unavailable areas · {result.data.unavailable.join(', ')}</p>}
    {!lists && !sharing?.enrolled && <p>Sharing requires an approved ASM group.</p>}
    {!lists && <div className="filterbar">
      <Select label="Handoff" value={focus} onChange={selectBatch} options={[{value:'',label:'All handoffs'},...batches.map(b=>({
        value:b.id,label:b.sender+' → '+(b.recipient || 'Pool')+' · '+b.stores.length+' stores · '+b.state+' · '+b.id.slice(0,8)}))]}/>
    </div>}
    {batch && <>
      {batch.events.map(e=><p key={e.at}>{new Date(e.at).toLocaleString()} · {e.actor} · {e.action}</p>)}
      <div className="filterbar">{batch.actions.map(op=><Button key={op} aria-pressed={op===operation} onClick={()=>setOperation(op)}>{actions[op]}</Button>)}</div>
      {operation && <TransferReview key={batch.id+operation} batch={batch} path={path} operation={operation} {...props}/>}
    </>}
    <div className="filterbar">
      <SearchBox value={query} placeholder="Search stores and areas" onChange={filter}/>
      <Button aria-pressed={overview} onClick={()=>setOverview(!overview)}>{overview?'Individual stores':'Metro bubbles'}</Button>
      <span>{shown.length} matching · {shown.filter(located).length} mapped</span>
    </div>
    {!!groups.length && <GeographicMap title={views[view]+' map'} stores={shown} describe={describe}
      bubbles={overview?groups:undefined} onBubble={ids=>{filter(shown.find(r=>r.id===ids[0]).metro);setOverview(false)}}
      fitKey={query+focus} />}
    <Grid columns={view==='inactive'?columns:{...columns,owner:'Area'}} id="id" rows={shown.slice((page-1)*25,page*25)}
      action={!lists && !batch ? r=><Button onClick={()=>selectBatch(r.batch)}>Open handoff</Button> : undefined}/>
    <Pager page={page} setPage={setPage} total={shown.length} allowJump/>
  </Panel>
}

export default function StoreTerritory({view,setView,...props}) {
  const path = 'workspaces/'+props.workspace+'/stores/territory'
  const sharing = useResource(props.own ? path+'?view=transfers' : null,props.onExpired)
  return <>
    {props.own && <div className="filterbar" role="group" aria-label="Territory views">
      {Object.entries(views).map(([key,label])=><Button key={key} variant={view===key?'primary':'secondary'}
        aria-pressed={view===key} onClick={()=>setView(key)}>{label}</Button>)}
    </div>}
    {sharing.error && <p role="alert">{sharing.error}</p>}
    {view==='own' ? <Planner {...props} sharing={sharing.data}/> :
      <StoreView key={view} view={view} path={path} sharing={sharing.data} {...props}/>}
  </>
}

function Planner({ sharing, workspace, own, name, onExpired, onRefresh, canSave }) {
  const path = 'workspaces/' + workspace + '/stores/territory'
  const { data, error } = useResource(path, onExpired)
  const [mode,setMode] = useState('local')
  const [chosen, choose] = useState(new Set())
  const [overview, setOverview] = useState(true)
  const [keep, setKeep] = useState(false)
  const [review, setReview] = useState(null)
  const [confirmed, confirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [query, search] = useState('')
  const [page, setPage] = useState(1)
  const matches = useMemo(() => (data?.stores || []).filter(r=>matchesQuery(r,query)),[data,query])
  const groups = useMemo(() => metroGroups(matches), [matches])
  if (!data) return <Pending error={error} />
  const rows = data.stores
  const missing = rows.filter(r => !located(r))
  const release = rows.filter(r => keep ? chosen.size > 0 && located(r) && !chosen.has(r.id) : chosen.has(r.id))
  function resetReview() {
    setReview(null); confirm(false); setProblem(''); setPage(1)
  }
  function select(ids, addOnly=false) {
    if (busy || review) return
    const next = new Set(chosen)
    const remove = !addOnly && ids.every(id => next.has(id))
    ids.forEach(id => remove ? next.delete(id) : next.add(id))
    choose(next)
    setProblem(ids.length ? '' : 'No stores inside that shape. Your selection is unchanged.')
  }
  async function request(action) {
    setBusy(true); setProblem('')
    const body = { action, ids:release.map(r=>r.id), version:data.version, review:review?.version, confirm:confirmed }
    try {
      if (action === 'download') {
        const response = await fetch('/api/'+path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)})
        if (response.status===401) return onExpired()
        if (!response.ok) throw new Error((await response.json()).error || 'Unable to download the handoff.')
        const a = document.createElement('a')
        a.href = URL.createObjectURL(await response.blob())
        a.download = 'store_handoff.xlsx'
        a.click()
        setTimeout(()=>URL.revokeObjectURL(a.href),30000)
      } else {
        const result = await post(path,body)
        if (action === 'apply') {
          onRefresh(result)
        } else {
          setReview(result); setPage(1); confirm(false)
        }
      }
    } catch (e) {
      if (e.status===401) onExpired()
      else setProblem(e.message)
    } finally { setBusy(false) }
  }
  return <Panel className="territory-planner" title={'Territory planner · ' + name}
    subtitle={own ? 'Plan changes to your active stores. Nothing changes until you confirm a release.' :
      'Planning only. Open your own workspace to release stores.'}>
    {!rows.length ? <p>No active stores here. Upload a store list to get started.</p> : <>
      {!review && <>
        <div className="filterbar" role="group" aria-label="Selection purpose">
          <Button aria-pressed={!keep} onClick={()=>setKeep(false)}>Select stores to release</Button>
          <Button aria-pressed={keep} onClick={()=>setKeep(true)}>Select stores to keep</Button>
          <Button disabled={!chosen.size} onClick={()=>{ choose(new Set()); setProblem('') }}>Clear selection</Button>
        </div>
        <p>Click metro bubbles to add their stores together. Click again to deselect. Draw selection adds stores inside a polygon. Overlaps count once.</p>
      </>}
      {!review && <div className="filterbar">
        <SearchBox placeholder="Find a store, city or metro" value={query} onChange={v=>{search(v);setPage(1)}} />
        <span>{matches.length} shown · Selection and totals include hidden stores.</span>
      </div>}
      <div className="territory-totals" role="status" aria-label="Territory totals">
        <span>Active now<b>{rows.length}</b></span><span>Selected<b>{chosen.size}</b></span>
        <span>Would release<b>{release.length}</b></span><span>Would keep<b>{rows.length-release.length}</b></span>
      </div>
      {!!missing.length && <p>{missing.length} unmapped stores stay in your area unless you select them individually in release mode.</p>}
      {own && !review && <div className="filterbar">
        <Select label="Ownership action" value={mode} onChange={v=>{resetReview();setMode(v)}}
          options={['transfer','pool','local'].map(value=>({value,label:actions[value]}))}/>
      </div>}
      {mode!=='local' && sharing && !sharing.enrolled && <p role="alert">{sharing.installed?'Ask an administrator to enroll your workspace in an ASM sharing group.':'Sharing requires the ASM transfer database migration.'}</p>}
      {problem && <p role="alert">{problem}</p>}
      <div className="filterbar">
        {!review && mode==='local' && <Button variant="primary" disabled={busy || !release.length} onClick={()=>request('review')}>Review release</Button>}
        {!!release.length && <Button disabled={busy} onClick={()=>request('download')}>Download handoff Excel</Button>}
        {review && <Button disabled={busy} onClick={resetReview}>Back to planning</Button>}
        <Button disabled={busy} onClick={()=>onRefresh()}>Reload map and clear selection</Button>
      </div>
      {mode!=='local' && !!release.length && sharing?.enrolled && <TransferReview key={mode+release.map(r=>r.id).join(',')}
        operation={mode} ids={release.map(r=>r.id)} recipients={sharing.recipients} path={path} onRefresh={onRefresh} onExpired={onExpired} canSave={canSave}/>}
      {review ? <>
        <h3>Review {review.total} stores leaving {name}</h3>
        <p>These stores become inactive in this workspace. Current assignments will be cleared. Existing schedules and history stay in place. Give the handoff workbook to the receiving ASM to import.</p>
        <div className="import-counts">{Object.entries(review.counts).map(([service,n])=>
          <span key={service}><b>{n}</b>{service} assignments cleared</span>)}</div>
        <Grid columns={{Store:'Store', Location:'Name', City:'City', 'Assignments cleared':'Assignments cleared','Scheduled records':'Schedule rows preserved'}} rows={review.rows.slice((page-1)*25,page*25)} />
        <Pager page={page} setPage={setPage} total={review.total} allowJump />
        {own && (canSave ? <>
          <label className="checkbox-row"><input type="checkbox" disabled={busy} checked={confirmed} onChange={e=>confirm(e.target.checked)} />
            Release {review.total} {review.total===1?'store':'stores'} from my active list and clear their assignments</label>
          <Button variant="primary" disabled={!confirmed || busy} onClick={()=>request('apply')}>Confirm release</Button>
        </> : <p>Close the open store form or workbook review before confirming.</p>)}
      </> : <>
        <div className="filterbar">
          <Button aria-pressed={overview} onClick={()=>setOverview(true)}>Metro bubbles</Button>
          <Button aria-pressed={!overview} onClick={()=>setOverview(false)}>Individual stores</Button>
          {!!missing.length && <Button onClick={()=>{search('Unmapped');setPage(1)}}>Find unmapped stores</Button>}
        </div>
        {overview && <><p>Approximate groups use the nearest planning hub. Beyond 75 miles, local store cities form additional groups. Akron and Canton count together.</p>
          <div className="filterbar" role="group" aria-label="Metro groups">{groups.map(group=>{
            const n=group.ids.filter(id=>chosen.has(id)).length
            return <Button key={group.name} aria-pressed={n===group.ids.length} onClick={()=>select(group.ids)}>
              {group.name} · {n && n!==group.ids.length ? n+'/' : ''}{group.ids.length}</Button>
          })}</div></>}
        {!!groups.length && <GeographicMap title="Store territory planning map" stores={matches} fitKey={query} describe={describe}
          bubbles={overview ? groups : undefined} onBubble={ids=>select(ids)} selected={[...chosen]} colorFor={color}
          selectOnMarker onStore={id=>select([id])} onSelection={ids=>{select(ids,true);setOverview(false)}} />}
        <h3>Fine-tune the selection</h3>
        <Grid columns={columns} rows={matches.slice((page-1)*25,page*25)} id="id"
          action={row=><Button aria-pressed={chosen.has(row.id)} onClick={()=>select([row.id])}>
            {chosen.has(row.id)?'Deselect':'Select'} {row.store_number}</Button>} />
        <Pager page={page} setPage={setPage} total={matches.length} allowJump />
      </>}
    </>}
  </Panel>
}
