import React, { useState } from 'react'
import { Button, Select, SearchBox } from './ui'
import { post, useResource, Pending } from './live'
import { Grid, Pager } from './workflows'
import SectionActions from './SectionActions'

const focusAlert = node => node?.focus()
const maxVisits = 500
const visitDate = (day,monthly) => monthly ? day.slice(0,7)+' · Month only' : day
const columns = {id:'Visit',run:'Run',cycle:'Cycle',store:'Store',technician:'Scheduled PMT',original:'Original date',date:'Scheduled date',replacement:'Current owner',
  state:'Decision',open:'Open orders',releases:'Release',orders:'Order numbers',reason:'Reason',evidence:'Equipment evidence',other:'Other visits'}
const states = ['Completed','Already scheduled','Needs reassignment','Possible duplicate','Missing evidence',
  'Conflicting dates','Capacity exceeded','Protected','Deferred','Earlier unfinished','Ready to schedule']

function evidenceLabel(row) {
  const ids = row.matching_sources.map(id=>'#'+id).join(', ')
  const status = row.final_periods === null ? 'Final status unavailable' :
    row.final_periods.length ? 'Final for '+row.final_periods.join(', ') : 'Provisional'
  return [row.coverage!=='Matched' && row.coverage, ids, row.source_date && 'As of '+row.source_date,
    row.linked_report && 'Linked '+row.linked_report.cycle+' report #'+row.linked_report.id+' as of '+row.linked_report.date,
    row.source && status, ...row.unverified.map(o=>o.wo+' · '+o.status+' · Last seen '+o.date+' in report #'+o.source)
  ].filter(Boolean).join(' · ')
}

function EvidenceCoverage({ reports, rows }) {
  const cycles = new Set(reports.map(s=>s.cycle))
  const unavailable = [...new Set(rows.map(r=>r.evidence_cycle))].filter(c=>!cycles.has(c))
  const matched = rows.filter(r=>r.coverage==='Matched').length
  return <details>
    <summary>Equipment evidence · {matched} of {rows.length} reviewed visits matched</summary>
    <p>Full scan across all filters. Each scope uses its latest validated report by coverage date. Earlier reports can identify missing orders. Report start dates are unavailable.</p>
    {!!unavailable.length && <p>No validated report for {unavailable.join(', ')}.</p>}
    {reports.some(s=>s.incomplete) && <p role="alert">Report row counts differ from validation. Check the affected reports before moving unmatched visits in those cycles.</p>}
    {!!reports.length && <Grid id="id" rows={reports.map(s=>({...s,
      uploaded:s.uploaded ? new Date(s.uploaded).toLocaleString() : 'Unavailable',
      history:s.prior_count ? s.prior_count+' earlier' : 'No earlier reports',
      check:s.mismatches.map(m=>'Report #'+m.id+' as of '+m.date+' · Found '+m.observed+' of '+m.expected+' expected rows').join(' · ') || 'Row counts match'
    }))} columns={{id:'Report',cycle:'Cycle',label:'Area',scope:'Scope',date:'As of',file:'File',uploaded:'Uploaded',
      count:'Reported rows',history:'History used',check:'Validation'}}/>}
    <p>Multiple reports for one store need review. A missing order or an unmatched store cannot establish completion.</p>
  </details>
}

function downloadHandoff(run,effective,changes) {
  const rows = [['Published PMT changes','Effective','Visit','Store','Action','From','To','Scheduled','Revised date','Stop','Release','Open at review','Evidence','Evidence details','Receiving run','Receiving visit','Receiving schedule status',
    'Original date','Old stop','From PMT ID','To PMT ID','Snapshot run','Snapshot visit']]
  for (const r of changes) rows.push([run,effective,r.id,r.store,r.action,r.technician,r.replacement,visitDate(r.date,r.month_only),
    r.retained_date ? visitDate(r.retained_date,r.retained_month_only) : visitDate(r.date,r.month_only),r.proposed_stop,r.releases.join(', '),r.orders.join(', '),r.source,evidenceLabel(r),r.receiving_run,r.receiving_visit,r.receiving_status,
    visitDate(r.original,r.month_only),r.stop,r.departing,r.owner,r.snapshotRun,r.snapshotVisit])
  const quote = value => '"'+String(value??'').replace(/^(?=\s*[=+@-])/,"'").replaceAll('"','""')+'"'
  const csv = rows.map(row=>row.map(quote).join(',')).join('\r\n')
  save(new Blob(['\uFEFF',csv],{type:'text/csv;charset=utf-8'}),'PMT-changes-'+run+'-'+effective+'.csv')
}

function save(blob,name) {
  const link=document.createElement('a')
  link.href=URL.createObjectURL(blob)
  link.download=name
  link.click()
  setTimeout(()=>URL.revokeObjectURL(link.href),30000)
}

function receivingDecision(row, protectedIds) {
  // Protections can be changed locally between scans. Preserve other safety decisions.
  if (row.state !== 'Ready to schedule' && !row.ready_reason) return row
  const reason = row.ready_reason || row.reason
  return protectedIds.has(row.owner)
    ? {...row, state:'Protected', reason:'Receiving technician protected in this review · '+reason}
    : {...row, state:'Ready to schedule', reason}
}

function followUpRows(rows) {
  return rows.filter(row => !row.action && row.state !== 'Completed' &&
    (row.state !== 'Already scheduled' || row.survivor)).map(row => {
    let state = row.state
    let reason = row.reason
    if (row.survivor) {
      state = 'Duplicate still scheduled'
      reason = 'Verify coverage before withdrawing the departing technician’s stop.'
    } else if (state === 'Ready to schedule') {
      state = row.open == null ? 'Future planning' : 'Move not selected'
      const next = 'The store has a different owner. The published visit still needs reassignment.'
      reason = row.open == null ? row.reason + ' · ' + next : next
    }
    return {...row,state,reason}
  })
}

function FollowUp({ rows }) {
  const [page,setPage] = useState(1)
  const [state,setState] = useState('')
  const [query,setQuery] = useState('')
  if (!rows.length) return null
  const counts = new Map()
  for (const row of rows) counts.set(row.state,(counts.get(row.state)||0)+1)
  const matches = rows.filter(r=>(!state || state===r.state) && String(r.store).includes(query.trim()))
  return <details>
    <summary>Visits needing follow-up · {rows.length}</summary>
    <p>These visits from the full scan stay on their original schedules. The changes file excludes them. Scan again before making further changes.</p>
    <div className="filterbar">
      <Select label="Follow-up reason" value={state} onChange={value=>{setState(value);setPage(1)}}
        options={[{value:'',label:'All reasons · '+rows.length},...[...counts].map(([value,n])=>({value,label:value+' · '+n}))]}/>
      <SearchBox placeholder="Find follow-up store…" value={query} onChange={value=>{setQuery(value);setPage(1)}}/>
    </div>
    <Grid id="id" rows={matches.slice((page-1)*25,page*25).map(r=>({...r,
      original:visitDate(r.original,r.month_only),date:visitDate(r.date,r.month_only),
      replacement:r.replacement || 'Unassigned',evidence:evidenceLabel(r),orders:r.orders.join(', ') || 'None confirmed',
      releases:r.releases.join(', '),other:r.other.join(' · ')
    }))} columns={{store:'Store',state:'Status',reason:'Reason',technician:'Scheduled PMT',replacement:'Current owner',
      original:'Original date',date:'Scheduled date',orders:'Open orders',releases:'Release',evidence:'Equipment evidence',
      run:'Run',id:'Visit',other:'Other visits'}}/>
    {matches.length>25 && <Pager total={matches.length} page={page} setPage={setPage} allowJump/>}
  </details>
}

export function DepartureHandoff({ run, effective, changes, followUp, navigate }) {
  const routes = new Map(changes.map(row => [row.receiving_run + '/' + row.owner, row]))
  return <>
    <div className="filterbar">
      {[...routes].map(([key,row]) => {
        const label = 'Run #' + row.receiving_run + ' · ' + row.replacement + ' · PMT #' + row.owner
        if (row.receiving_status !== 'published') return <span key={key}>{label} · Review the {row.receiving_status} schedule separately.</span>
        return <Button key={key} onClick={() => navigate('Published schedules', String(row.receiving_run),
          {route:{progress:true,employee:String(row.owner)}})}>
          {routes.size === 1 && String(row.receiving_run) === String(run) ? 'Review updated route' : 'Review updated route · ' + label}
        </Button>
      })}
      <Button onClick={()=>downloadHandoff(run,effective,changes)}>Download changes only</Button>
    </div>
    <FollowUp rows={followUp}/>
    {changes[0]?.snapshotRun && <p>Before these changes · Schedule snapshot #{changes[0].snapshotRun}. The changes file lists each archived visit.</p>}
    Handoff reflects the confirmed revision. Check the updated route before dispatch.
  </>
}

export default function DepartureReview({ workspace, run, effective, initial, reviewRange, navigate, onExpired, refreshed }) {
  const [expanded,setExpanded] = useState(!!initial)
  const [employee,setEmployee] = useState(initial || '')
  const [earlier,setEarlier] = useState(false)
  const [selected,updateSelection] = useState([])
  const [capacity,setCapacity] = useState(null)
  function setSelected(ids) {
    updateSelection(ids)
    setCapacity(null)
  }
  const [result,setResult] = useState(null)
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState('')
  const [confirmed,setConfirmed] = useState(false)
  const [filter,setFilter] = useState('')
  const [search,setSearch] = useState('')
  const [owner,setOwner] = useState('')
  const [range,setRange] = useState(reviewRange || {})
  const validRange = !range.start || !range.end || range.start<=range.end
  const [month,setMonth] = useState('')
  const [plan,setPlan] = useState('')
  const [protectedIds,protect] = useState([])
  const [hide,setHide] = useState(false)
  const [page,setPage] = useState(1)
  const root = 'workspaces/' + workspace
  const staff = useResource(expanded ? root + '/pmt-history/' + run : null,onExpired)
  const preview = result?.changes.length > 0
  function changeProtection(ids) {
    protect(ids); setPage(1); setCapacity(null)
  }
  function reset() {
    setOwner('');setMonth('');setPlan('');setFilter('');setHide(false);setSearch('')
    setSelected([]); setResult(null); setConfirmed(false); setPage(1); setError('')
  }
  async function review(ids,mode='preview') {
    const apply = mode==='apply'
    const download = mode==='download'
    if (busy) return
    setBusy(true); setError('')
    try {
      const duplicates = new Set(result?.rows.filter(row=>row.survivor).map(row=>row.id))
      const withdraw = ids.filter(id => duplicates.has(id))
      const path = root + '/pmt-reconciliation/' + run + '/departure'
      const scope = {employee:Number(employee), effective, earlier, protected:protectedIds,
        selected:ids.filter(id => !duplicates.has(id)), withdraw}
      if (download) {
        const response = await fetch('/api/'+path,{
          method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({...scope,export:true,signature:result.signature}),
        })
        if (response.status===401) {onExpired();return}
        if (!response.ok) {
          const body=await response.json().catch(()=>({}))
          const problem = new Error(body.error || 'Could not download the comparison.')
          problem.status = response.status
          throw problem
        }
        save(await response.blob(),'PMT-preview-'+run+'-'+effective+'.xlsx')
        return
      }
      const data = await post(path,{...scope,...(apply ? {confirm:true,signature:result.signature} : {explain_capacity:true})})
      if (data.blocked) {
        setCapacity(data)
        return
      }
      if (apply) {
        const changes = result.changes.map(row => ({...row,
          snapshotRun:data.snapshot?.run, snapshotVisit:data.snapshot?.visits[row.id]}))
        refreshed(data.moved,data.withdrawn,changes,effective,followUp)
        setResult(null); setSelected([])
      } else {
        setResult(data); setSelected(ids); setPage(1)
      }
    } catch (problem) {
      if (problem.status === 401) onExpired()
      if (!download || [403,404,409].includes(problem.status)) {
        setResult(null); setSelected([]); setPage(1)
      }
      setError(problem.message)
    } finally {setBusy(false); setConfirmed(false)}
  }
  const protectedOwners = new Set(protectedIds)
  const rows = (result?.rows || []).map(row=>receivingDecision(row, protectedOwners))
  const followUp = preview ? followUpRows(rows) : []
  const cutoff = effective.slice(0,7)
  function inMonth(row) {
    const original = row.original.slice(0,7)
    if (month==='before') return original < cutoff
    if (month==='current') return original === cutoff
    if (month==='after') return original > cutoff
    return !month || month === original
  }
  function inRange(row) {
    const precision = row.month_only ? 7 : 10
    const when = row.date.slice(0,precision)
    return (!range.start || when>=range.start.slice(0,precision)) && (!range.end || when<=range.end.slice(0,precision))
  }
  const scoped = rows.filter(row => inRange(row)
    && inMonth(row) && (!owner || String(row.owner)===owner)
    && (!plan || String(row.run)===plan) && String(row.store).includes(search.trim()))
  const filtered = scoped.filter(row => !filter || filter === row.state)
  const covered = new Set(filtered.filter(r => ['Completed','Already scheduled'].includes(r.state)))
  const shown = hide ? filtered.filter(row=>!covered.has(row)) : filtered
  const visibleIds = new Set(shown.map(r=>r.id))
  const hiddenSelected = selected.filter(id=>!visibleIds.has(id)).length
  const people = [...new Map(rows.filter(r=>r.owner).map(r=>[r.owner,r.replacement]))]
  const pageRows = shown.slice((page-1)*25,page*25)
  const eligible = row => row.state==='Ready to schedule'
  const selectedIds = new Set(selected)
  const pageMoves = pageRows.filter(row=>eligible(row) && !selectedIds.has(row.id))
  const remaining = maxVisits - selected.length
  const options = (name,values) => [{value:'',label:'All '+name},...[...new Set(values)].sort().map(v=>({value:v,label:v}))]
  return <>
    <Button aria-expanded={expanded} disabled={busy} onClick={() => setExpanded(!expanded)}>Reassign remaining work</Button>
    {expanded && <SectionActions title="Reassign remaining work" status={'Run #' + run + ' · Effective ' + effective}
      help="Use this after updating store ownership. Scan the departing technician’s full run. Select ready visits to move. For confirmed duplicate work, check both visits and their orders before selecting Withdraw duplicate. For example, a partly completed store keeps its date and only open orders appear on its updated route. Use Download visit comparison in the preview to check the proposed changes and unresolved visits. Only Apply selected changes revises the schedule. Assignments and other stops stay unchanged.">
      {staff.data ? <div className="filterbar">
        <Select label="Departing technician" value={employee} disabled={busy}
          options={[{value:'',label:'Choose a technician'},...staff.data.technicians.map(t => ({value:String(t.employee_id),label:t.technician}))]}
          onChange={id => {reset();protect([]);setEmployee(id)}}/>
        <label className="checkbox-row"><input type="checkbox" disabled={busy} checked={earlier}
          onChange={e => {reset();setEarlier(e.target.checked)}}/>Check earlier months</label>
        <Button variant={selected.length ? 'secondary':'primary'} disabled={busy || !employee || !validRange} onClick={() => review([])}>Scan remaining work</Button>
      </div> : <Pending error={staff.error}/>}
      {earlier && <p>Includes earlier published and imported PMT visits this year and the previous half-year cycle. Earlier runs are read-only here. Archived revisions are excluded.</p>}
      <div className="filterbar">
        <label className="select-control">Visits from<input type="date" value={range.start||''} onChange={e=>{setRange({...range,start:e.target.value});setPage(1)}}/></label>
        <label className="select-control">Visits through<input type="date" value={range.end||''} onChange={e=>{setRange({...range,end:e.target.value});setPage(1)}}/></label>
        <Button onClick={()=>{setRange({});setPage(1)}}>Show all visit dates</Button>
      </div>
      {rows.some(r=>r.month_only) && <p>Month-only visits appear whenever the date range includes part of their month. They have no confirmed visit day.</p>}
      {!validRange && <p role="alert">Choose an end date on or after the start date.</p>}
      {error && <p role="alert" tabIndex={-1} ref={focusAlert}>{error}</p>}
      {result && <>
        <EvidenceCoverage reports={result.coverage} rows={rows}/>
        {result.backlog && <Backlog rows={result.backlog} navigate={navigate}/>}
        <div className="filterbar">
          {['',...states].map(state => <Button key={state} disabled={busy} aria-pressed={filter===state}
            onClick={() => {setFilter(state);setHide(false);setPage(1)}}>{state || 'All visits'} · {state ? scoped.filter(row => row.state === state).length : scoped.length}</Button>)}
        </div>
        <div className="filterbar">
          <Select label="Current PMT owner" value={owner} onChange={v=>{setOwner(v);setPage(1)}}
            options={[{value:'',label:'All owners'},...people.map(([id,name])=>({value:String(id),label:name}))]}/>
          <Select label="Original month" value={month} onChange={v=>{setMonth(v);setPage(1)}} options={[
            {value:'',label:'All months'}, {value:'before',label:'Before '+cutoff},
            {value:'current',label:'Effective month · '+cutoff}, {value:'after',label:'After '+cutoff},
            ...options('months',rows.map(r=>r.original.slice(0,7))).slice(1)]}/>
          <Select label="Matching run" value={plan} onChange={v=>{setPlan(v);setPage(1)}} options={options('runs',rows.map(r=>String(r.run)))}/>
          <SearchBox placeholder="Find store number…" value={search} onChange={value => {setSearch(value);setPage(1)}}/>
          <Button onClick={() => {setHide(!hide);setPage(1)}}>{hide ? 'Show excluded' : 'Hide work already covered'} · {covered.size}</Button>
        </div>
        {!preview && <details><summary>Protect receiving technicians · {protectedIds.length}</summary>
          <p>Protecting someone removes their moves and duplicate withdrawals from this selection, including other pages.</p>
          {protectedIds.length>=500 && <p role="status">500 receiving technicians protected. Clear a protection before adding another.</p>}
          {protectedIds.length>0 && <Button disabled={busy} onClick={()=>changeProtection([])}>Clear receiving protections</Button>}
          {people.map(([id,name])=><label className="checkbox-row" key={id}><input type="checkbox" checked={protectedIds.includes(id)}
            disabled={busy || (!protectedIds.includes(id) && protectedIds.length>=500)} onChange={e=>{
              changeProtection(e.target.checked?[...protectedIds,id]:protectedIds.filter(v=>v!==id))
              const affected = new Set(rows.filter(r=>r.owner===id).map(r=>r.id))
              setSelected(selected.filter(v=>!affected.has(v)))
            }}/>{name} · #{id}</label>)}</details>}
        <p>{shown.length} shown · {selected.length} selected across all pages. Filters leave the full cycle checks in place.</p>
        {!preview && selected.length>0 && <div className="filterbar">
          <Button disabled={busy} onClick={()=>setSelected([])}>Clear all selected visits</Button>
          {remaining===0 ? <span role="status">500 visits selected. Deselect a visit to choose another or preview this batch.</span> :
            pageMoves.length>remaining && <span role="status">Choose up to {remaining} more individually. The whole page would exceed 500 visits.</span>}
        </div>}
        {hiddenSelected>0 && <p role="status">{hiddenSelected} selected {hiddenSelected===1?'visit':'visits'} outside these filters · Included in preview.
          <Button disabled={busy} onClick={()=>{setFilter('');setRange({});setMonth('');setPlan('');setOwner('');setHide(false);setSearch('');setPage(1)}}>Show all reviewed visits</Button>
        </p>}
        <Grid columns={columns} id="id" rows={pageRows.map(row => ({
          ...row,evidence:evidenceLabel(row),date:visitDate(row.date,row.month_only),original:visitDate(row.original,row.month_only),releases:row.releases.join(', '),orders:row.orders.join(', '), other:row.other.join(' · '),
        }))} action={row => eligible(row) || (row.survivor && !protectedIds.includes(row.owner)) ? <label className="checkbox-row"> <input type="checkbox" disabled={busy || preview || (!remaining && !selectedIds.has(row.id))}
          aria-label={(row.survivor ? 'Withdraw duplicate for store ' : 'Move visit for store ') + row.store} checked={selectedIds.has(row.id)}
          onChange={event => setSelected(event.target.checked ? [...selected,row.id] : selected.filter(id => id!==row.id))}/>{row.survivor ? 'Withdraw duplicate' : 'Move visit'}</label> : row.earlier ? 'Earlier run · review only' : 'Protected'}/>
        {shown.length > 25 && <Pager total={shown.length} page={page} setPage={setPage} allowJump/>}
        {capacity && <section aria-label="Capacity review">
          <h4>Capacity review · {capacity.fits.length} of {selected.length} changes fit</h4>
          <p role="alert">Nothing was saved. The check follows scheduled date and stop order. Change your selection above or preview only the changes that fit.</p>
          <Grid id="id" rows={capacity.blocked.map(r=>({...r,date:visitDate(r.date,r.month_only)}))}
            columns={{store:'Store',date:'Scheduled date',replacement:'Receiving PMT',reason:'Why it cannot fit'}}/>
          {!!capacity.fits.length && <Button variant="primary" disabled={busy || !validRange}
            onClick={()=>review(capacity.fits.map(r=>r.id))}>Preview only the {capacity.fits.length} that fit</Button>}
        </section>}
        {!preview && <Button disabled={busy || !pageMoves.length || pageMoves.length>remaining}
          onClick={()=>setSelected([...selected,...pageMoves.map(r=>r.id)])}>Select ready moves on this page</Button>}
        {!preview ? <Button variant={capacity?'secondary':'primary'} disabled={busy || !validRange || !selected.length} onClick={() => review(selected)}>Preview {selected.length} selected visits</Button> : <>
          <h4>Proposed changes · {result.changes.length}</h4>
          <Button disabled={busy} onClick={()=>review(selected,'download')}>Download visit comparison</Button>
          <p>The Excel preview includes all reviewed visits across filters and pages. Downloading leaves the published schedule unchanged.</p>
          <FollowUp rows={followUp}/>
          <Grid rows={result.impact.map(r=>({...r,technician:r.technician+' · #'+r.employee,
            prior_miles:r.prior_miles??'Unavailable',miles:r.miles??'Unavailable',change:r.change??'Unavailable'}))}
            columns={{technician:'Technician',month:'Month',before:'Run before',after:'Run after',all_before:'All PMT before',all_after:'All PMT after',target:'Monthly target',
              prior_miles:'Miles before',miles:'Miles after',change:'Change in miles'}}/>
          <p>Distances connect consecutive stores in this run by straight line, within each day or monthly list. Missing coordinates leave the estimate unavailable. Home trips and road travel are excluded.</p>
          <p>{result.rows.length-result.changes.length} reviewed visits excluded · {result.untouched.length} untouched technicians in this run{result.untouched.length?' · '+result.untouched.join(', '):''}</p>
          <Grid id="id" rows={result.changes.map(row => ({...row,evidence:evidenceLabel(row),date:visitDate(row.date,row.month_only),
            receiving_date:row.survivor ? visitDate(row.retained_date,row.retained_month_only) : visitDate(row.date,row.month_only),
            orders:row.orders.join(', '), other:row.other.join(' · ')}))} columns={{action:'Action',id:'Visit',store:'Store',technician:'From',replacement:'To',date:'Scheduled date',
            receiving_run:'Receiving run',receiving_visit:'Receiving visit',receiving_date:'Receiving date',orders:'Outstanding orders',evidence:'Equipment evidence',other:'Keep existing stop',
            stop:'Original stop',proposed_stop:'New stop',before:'Receiver before',after:'Receiver after',target:'Monthly target'}}/>
          {result.changes.some(row => row.survivor) && <p role="alert">Confirm that the retained visits cover every listed order. Withdrawal marks the original visit superseded. Leave split visits and separate returns out of this selection.</p>}
          <p>Applying saves a snapshot and revises this published schedule. Ownership and other visits remain unchanged.</p>
          <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)}/>Confirm these remaining visits</label>
          <div className="filterbar">
            <Button disabled={busy} onClick={() => review([])}>Cancel moves</Button>
            <Button variant="primary" disabled={!confirmed || busy || !validRange} onClick={() => review(selected,'apply')}>Apply selected changes</Button>
          </div>
        </>}
      </>}
    </SectionActions>}
  </>
}

function Backlog({rows,navigate}) {
  const [page,setPage]=useState(1)
  const [query,find]=useState('')
  const matches=rows.filter(r=>String(r.store).includes(query.trim()))
  return <details>
    <summary>Review open backlog · {rows.length} store and cycle groups</summary>
    <p>Includes open records through the effective date for this technician and their scheduled stores.
      Each group lists its original records. Reported orders and visits are possible matches.
      This list adds no visits to the move count.</p>
    <SearchBox placeholder="Find backlog store…" value={query} onChange={v=>{find(v);setPage(1)}}/>
    {matches.slice((page-1)*25,page*25).map(r=><details key={r.id}>
      <summary>Store {r.store} · {r.cycle} · {r.progress} · {r.references.length} records</summary>
      <p>Current owner · {r.owner || 'Unassigned'}</p>
      <p>Reported open orders · {r.orders.join(', ') || 'None confirmed'}</p>
      <p>Scheduled visits · {r.visits.join(' / ') || 'None found in scan'}</p>
      <Grid id="id" rows={r.references} columns={{id:'Backlog ID',month:'Original month',run:'Run',technician:'Backlog PMT',status:'Status',reason:'Reason'}}/>
    </details>)}
    {matches.length>25 && <Pager total={matches.length} page={page} setPage={setPage}/>}
    <Button onClick={()=>navigate('Carryover & Backlog')}>Open Carryover &amp; Backlog</Button>
  </details>
}
