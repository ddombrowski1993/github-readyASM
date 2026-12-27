import ScheduleDefaults from './ScheduleDefaults'
import {SectionHint} from './ContextHelp'
import { visitDate } from './pmtVisitDate'
import { scheduleReports } from './ScheduleExports'
import { focusSection, ScheduleSetup } from './ScheduleSteps'
import { useDraftGuard } from './draftGuard'
import { useEnabled } from './availability'
import { shade } from './assignmentLayer'
import React, { lazy, Suspense, useState } from 'react'
import PlanningScope from './PlanningScope'
import PmtExportReview from './PmtExportReview'
import PmtSequence, {TeamRouteReview} from './PmtSequence'
import { ArrowDown, ArrowUp, CalendarDays, GripVertical, MapPin } from 'lucide-react'
import { Grid, Pager } from './RecordTable'
import { api, Pending, post, StoreForm, useResource } from './live'
import { Button, Panel, SearchBox, Select } from './ui'

const GeographicMap = lazy(() => import('./GeographicMap'))
const PmtExportCenter = lazy(() => import('./PmtExportCenter'))
const PmtManage = lazy(() => import('./PmtManage'))
const PmtRotation = lazy(() => import('./PmtRotation'))
const PmtScheduleImport = lazy(() => import('./PmtScheduleImport'))
const PmtAssignmentImport = lazy(() => import('./PmtAssignmentImport'))
const PmtLocations = lazy(() => import('./PmtLocations'))
const publications = {
  'new-cycle': {
    label: 'Start a New Cycle', review: 'Review new cycle', save: 'Publish new cycle',
    description: 'Check all assignments and monthly targets. Preserve completed work and snapshot schedules before archiving unfinished overlaps.',
    confirm: 'Confirm publishing this cycle and archiving reviewed unfinished overlaps',
  },
  'add-missing': {
    label: 'Add Missing Stops', review: 'Review missing stops', save: 'Add missing stops',
    description: 'Add only missing technician, store and month combinations. Existing stops stay in place.',
    confirm: 'Confirm adding only the missing stops',
  },
  'replace-unfinished': {
    label: 'Replace Unfinished Stops', review: 'Review replacement', save: 'Replace unfinished stops',
    description: 'Snapshot earlier runs and supersede all unfinished stops for the draft technicians in this period, including stores omitted from the draft. Completed stops stay in place.',
    confirm: 'Confirm replacing all listed unfinished stops for these technicians',
  },
}
const currentMonth = () => new Date().toISOString().slice(0, 7)
const upcomingMonth = () => {
  const now = new Date()
  return new Date(Date.UTC(now.getFullYear(), now.getMonth() + (now.getDate() === 1 ? 0 : 1), 1)).toISOString().slice(0, 7)
}

export default function PmtPlanning({ role, ...props }) {
  return <PlanningScope role={role} service="PMT" onExpired={props.onExpired}>
    <WorkspacePlanning {...props} />
  </PlanningScope>
}

function WorkspacePlanning({ workspace, area, navigate, intent, initialRun = '', rememberRun, route, onExpired }) {
  const enabled = useEnabled()
  const endpoint = 'workspaces/' + workspace + '/pmt-planning'
  const [revision, setRevision] = useState(0)
  const [exportRevision, refreshExports] = useState(0)
  const [manage, setManage] = useState(Boolean(initialRun) && intent!=='download')
  const [rotation, setRotation] = useState(false)
  const [importing, setImporting] = useState(null)
  const [schedulePending, setSchedulePending] = useState(false)
  const [assigning, setAssigning] = useState(null)
  const [assignmentRevision, setAssignmentRevision] = useState(0)
  const [scheduleFile, setScheduleFile] = useState(null)
  const [temporary, setTemporary] = useState(null)
  const [published, setPublished] = useState('')
  const [priority,setPriority]=useState(false)
  const [downloads,setDownloads]=useState(intent==='download')
  React.useEffect(()=>{ if(published) focusSection('published-result') },[published])
  function savedPlan(id) {
    const run = String(id)
    setPublished(run)
    rememberRun(run)
    setRevision(value => value + 1)
  }
  const { data, error } = useResource(endpoint + '?rev=' + revision, onExpired, true)
  return <><h1>PMT Scheduler</h1>
    <nav className="directory-tabs" aria-label="PMT schedule sections">
      <Button onClick={()=>focusSection('create')}>Create Schedule</Button>
      {enabled('Schedule reconciliation') && <Button explain="Schedule reconciliation" onClick={()=>navigate('Schedule reconciliation',initialRun)}>Review Schedule Changes</Button>}
      {enabled('Published schedules') && <Button onClick={() => navigate('Published schedules', initialRun)}>Published schedules</Button>}
      {enabled('Carryover & Backlog') && <Button onClick={() => navigate('Carryover & Backlog')}>Carryover &amp; Backlog</Button>}
      {enabled('Published schedules') && <Button onClick={()=>downloads?focusSection('pmt-downloads'):setDownloads(true)}>Download Schedule</Button>}
    </nav>
    <details className="extra-tools" open={manage || !!assigning || !!importing || rotation}>
      <summary>Advanced tools · imports, published route editing and rotation<SectionHint title="Advanced tools"/></summary>
      <div className="help-actions"><Button onClick={() => {
        if (manage) rememberRun('')
        setManage(!manage)
      }}>{manage ? 'Close schedule manager' : 'Manage published routes'}</Button>
        {enabled('PMT assignment import') && <Button onClick={() => setAssigning(!assigning)}>{assigning ? 'Close assignments' : 'Import PMT assignments'}</Button>}
        {enabled('PMT schedule import') && <Button onClick={() => setImporting(!importing)}>{importing ? 'Close schedule import' : 'Import existing schedule'}</Button>}
        {enabled('Carryover & Backlog') && <Button onClick={() => setRotation(!rotation)}>{rotation ? 'Close rotation review' : 'Rotation gaps'}</Button>}
      </div>
    </details>
    {published && <div id="published-result" role="status" className="filterbar">
      <strong>Saved plan #{published}</strong>
      {enabled('Published schedules') && <Button variant="primary" onClick={() => navigate('Published schedules', published)}>Review and export saved plan</Button>}
      {enabled('Published schedules') && enabled('equipment') &&
        <Button onClick={() => navigate('Published schedules', published, {route:{progress:true}})}>Remaining work</Button>}
      {enabled('Schedule reconciliation') && <Button onClick={() => navigate('Schedule reconciliation', published)}>Reconcile saved plan</Button>}
      <Button onClick={() => setPublished('')}>Dismiss saved plan</Button>
    </div>}
    {enabled('Carryover & Backlog') && rotation && <Suspense fallback={<Pending />}><PmtRotation key={revision} workspace={workspace} endpoint={endpoint} onExpired={onExpired} /></Suspense>}
    {enabled('PMT assignment import') && assigning !== null && <div hidden={!assigning}><Suspense fallback={<Pending />}><PmtAssignmentImport key={workspace} workspace={workspace} onExpired={onExpired}
      onPlan={source => { setTemporary(source); setAssignmentRevision(value => value + 1) }}
      openSchedule={source => {
        if (schedulePending && !window.confirm('Replace the pending schedule workbook and its mappings with this assignment file?')) return
        setScheduleFile(previous => ({ ...source, revision: (previous?.revision || 0) + 1 })); setImporting(true); setAssigning(false)
      }}
      onSaved={() => { setTemporary(null); setRevision(value => value + 1); setAssignmentRevision(value => value + 1) }} /></Suspense></div>}
    {enabled('PMT schedule import') && importing !== null && <div hidden={!importing}><Suspense fallback={<Pending />}><PmtScheduleImport key={workspace + ':' + (scheduleFile?.revision || 0)}
      handoff={scheduleFile} onPending={setSchedulePending} workspace={workspace} onExpired={onExpired}
      onSaved={run => { savedPlan(run); setManage(true) }} /></Suspense></div>}
    {manage && <Suspense fallback={<Pending />}><PmtManage onPlanChanged={()=>refreshExports(value=>value+1)} key={revision} workspace={workspace} navigate={navigate}
      layers={data?.technicians || []} receivers={data?.receivers || []} initialRun={initialRun} route={route}
      rememberRun={rememberRun} onExpired={onExpired} /></Suspense>}
    {downloads && enabled('Published schedules') && <Suspense fallback={<Pending/>}>
      <PmtExportCenter focus key={[workspace,initialRun,revision,exportRevision,manage].join(':')} workspace={workspace}
        managing={manage} initialRun={initialRun} onExpired={onExpired}/>
    </Suspense>}
    {error && data && <p role="alert">{error}</p>}
    {enabled('PMT assignment import') && temporary ? <>
      <Panel title="Temporary assignment draft" subtitle="The workbook is used only while you stay on this page. Reloading clears the temporary draft.">
        <p>Planning from {temporary.file.name} · {temporary.source.sheet}. Check the proposed owners before saving assignments.</p>
        <Button onClick={() => setTemporary(null)}>Discard temporary draft</Button>
      </Panel>
      <DraftBuilder workspace={workspace} area={area} key={'temporary' + assignmentRevision} data={temporary.data} temporary={temporary}
        endpoint={endpoint} onExpired={onExpired} onPublished={savedPlan} refresh={() => setRevision(value => value + 1)} />
    </> : !data ? <Pending error={error} /> : data.technicians.length ? <>
      <DraftBuilder workspace={workspace} area={area} resumeRequested={intent==='resume'} key={'draft' + assignmentRevision} data={data} endpoint={endpoint} onExpired={onExpired}
        onPublished={savedPlan} refresh={() => setRevision(value => value + 1)} />
      {enabled('Carryover & Backlog') && <details className="extra-tools" onToggle={event=>{if(event.currentTarget.open)setPriority(true)}}><summary>Carryover priority route<SectionHint title="Carryover priority route"/></summary>{priority && <PriorityRoute key={'priority' + assignmentRevision} data={data} endpoint={endpoint}
        refresh={() => setRevision(value => value + 1)} onExpired={onExpired} />}</details>}
    </> : <Panel title="Technician assignments"><ScheduleSetup service="PMT" navigate={navigate}/></Panel>}
  </>
}

function monthIndex(value) {
  const [year, month] = value.split('-').map(Number)
  return year >= 1900 && year <= 9997 && month >= 1 && month <= 12 ? year * 12 + month : NaN
}

function CycleCapacity({ months, rows, missingRelease }) {
  if (!rows.length) return <p role="status">Include at least one technician to check capacity.</p>
  if (!(months >= 1 && months <= 12)) return <p role="alert">Choose a start and end month covering 1 to 12 months.</p>
  if (rows.some(row => !validTarget(row.monthly_target))) return <p role="alert">Enter whole monthly targets from 1 to 60.</p>
  const overflow = rows.reduce((sum, row) => sum + row.leftover_stores, 0)
  const released = rows.reduce((sum, row) => sum + row.assigned_stores, 0)
  return <section aria-label="Cycle capacity">
    <h3>Monthly targets</h3>
    <p className="thresholds">{months} {months === 1 ? 'month' : 'months'} · {released} released · {released - overflow} fit within technician targets</p>
    <Grid id="employee_id" rows={rows} columns={{ technician_name: 'Technician', assigned_stores: 'Released',
      monthly_target: 'Monthly target', total_cycle_capacity: 'Cycle capacity', leftover_stores: 'Over capacity' }} />
    {overflow > 0 && <p role="status">{overflow} released {overflow === 1 ? 'store exceeds' : 'stores exceed'} technician capacity. Increase the target or extend the cycle to include more stops.</p>}
    {missingRelease && <p role="alert">Release at least one store for each included technician.</p>}
  </section>
}

const validTarget = value => Number.isInteger(value) && value >= 1 && value <= 60

function CycleReview({draft, roster, start}) {
  const assigned = new Map(roster.map(person=>[person.id, person.stores?.length ?? 0]))
  const routes = new Map(draft.targets.map(row=>[row.employee_id, []]))
  for (const row of draft.draft) routes.get(row.employee_id).push(row)
  const rows = draft.targets.map(row=>{
    const stops = routes.get(row.employee_id).sort((a,b)=>a.month_start.localeCompare(b.month_start) || a.sequence_number-b.sequence_number)
    const remaining = row.assigned_stores - stops.length
    const span = stops.length ? monthIndex(stops.at(-1).month_start.slice(0,7)) - monthIndex(start) + 1 : 0
    return {...row, assigned:assigned.get(row.employee_id) ?? 0, scheduled:stops.length, remaining,
      carryover:stops.filter(stop=>stop.imported_carryover || stop.front_of_line_carryover).length,
      first:stops[0]?.store_number ?? 'None', last:stops.at(-1)?.store_number ?? 'None',
      duration:remaining ? 'Incomplete · '+remaining+' unscheduled' : span+' month'+(span===1?'':'s')}
  })
  return <section aria-label="Technician cycle review">
    <h3>Technician cycle review</h3>
    <p className="thresholds">Assigned reflects the starting roster. Released includes proposed transfers. Duration runs from the cycle start through the final scheduled month.</p>
    <Grid rows={rows} id="employee_id" columns={{technician_name:'Technician',assigned:'Assigned',assigned_stores:'Released',
      scheduled:'Scheduled',remaining:'Released remaining',monthly_target:'Target per month',carryover:'Scheduled carryover',
      first:'First store',last:'Final store',duration:'Duration'}}/>
  </section>
}

function StoreCorrection({workspace, area, store, onExpired, onClose}) {
  const dialog = React.useRef(null)
  const dirty = React.useRef(false)
  useDraftGuard(()=>dirty.current)
  React.useEffect(()=>{dialog.current.showModal()},[])
  function close(message) {
    if (dirty.current && !message && !window.confirm('Discard changes to the store and return to the draft?')) return
    dirty.current=false
    dialog.current.close()
    onClose(message)
  }
  return <dialog className="context-help store-correction" ref={dialog} aria-label="Fix missing store coordinates"
    onChangeCapture={()=>{dirty.current=true}} onCancel={event=>{event.preventDefault();close()}}>
    <p>Editing store {store.store_number} in {area}. Saving updates live inventory. Your draft stays open for review.</p>
    <StoreForm workspace={workspace} area={area} identifier={store.store_id} onExpired={onExpired}
      onClose={()=>close()} onSaved={close}/>
  </dialog>
}

function DraftBuilder({ workspace, area, data, endpoint, resumeRequested, onExpired, refresh, temporary, onPublished }) {
  const enabled = useEnabled()
  const [locations, setLocations] = useState(false)
  const [correction,setCorrection]=useState(null)
  const [changedStore,setChangedStore]=useState('')
  const [start, setStart] = useState(currentMonth)
  const [end, setEnd] = useState(currentMonth)
  const [mode, setMode] = useState(data.modes[0])
  const monthly = mode === 'Monthly store list only'
  const [dailyLimit, setDailyLimit] = useState(1)
  const [direction, setDirection] = useState(data.directions[0])
  const [directions, setDirections] = useState({})
  const [publication, setPublication] = useState('new-cycle')
  const choice = publications[publication]
  const [target, setTarget] = useState(10)
  const [useSaved, setUseSaved] = useState(()=>data.technicians.some(row=>row.saved_target!=null) && data.technicians.every(row=>row.saved_target==null || validTarget(row.saved_target)))
  const [disabled, setDisabled] = useState([])
  const [receiverIds, setReceiverIds] = useState([])
  const [stores, setStores] = useState({})
  const [overrides, setOverrides] = useState({})
  const [options, setOptions] = useState({ avoid_weekends: true, avoid_holidays: true, avoid_pto: true })
  const [draft, setDraft] = useState(null)
  const reviewAnchor = React.useRef(null)
  React.useEffect(()=>{
    if(draft && reviewAnchor.current) {
      reviewAnchor.current.focus({preventScroll:true})
      reviewAnchor.current.scrollIntoView({block:'start'})
    }
  },[!!draft])
  const [generating, setGenerating] = useState(false)
  const [review, setReview] = useState(null)
  React.useEffect(()=>{ if(review) focusSection('publication-review') },[review])
  const [edits, setEdits] = useState([])
  const [choices, setChoices] = useState([])
  const [teamPreview, setTeamPreview] = useState(null)
  const [pendingRoute, setPendingRoute] = useState(null)
  const [savedRoute, setSavedRoute] = useState(temporary ? null : data.saved_route)
  const [resumed, setResumed] = useState(false)
  const source = draft?.source_version || draft?.draft_version
  const ordering = choices.length ? {route_choices:choices,source_version:source} : {}
  const [editorOpen, setEditorOpen] = useState(false)
  const [editorDirty, setEditorDirty] = useState(false)
  useDraftGuard(()=>editorDirty || Boolean(draft && !resumed))
  React.useEffect(()=>{
    if(resumeRequested && savedRoute) resume()
  },[])
  // The manual editor operates on generated calendar slots, before saved sequences
  // are applied. Only offer destinations whose original order is still visible.
  const protectedIds = new Set(choices.filter(item=>item.mode!=='recommended' || item.locked?.length).map(item=>item.employee_id))
  const manualRows = draft?.draft.filter(row=>!protectedIds.has(row.employee_id)) ?? []
  const manualTargets = draft?.targets.filter(row=>!protectedIds.has(row.employee_id)) ?? []
  const [runName, setRunName] = useState('')
  const [publishConfirmed, setPublishConfirmed] = useState(false)
  const [confirmOwners, setConfirmOwners] = useState(false)
  const effectiveName = runName || ('PMT · ' + start + (end !== start ? ' to ' + end : ''))
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  React.useEffect(()=>{ if(problem) focusSection('planning-error') },[problem])
  const [notice, setNotice] = useState('')
  const [confirm, setConfirm] = useState(false)
  const selected = data.technicians.filter(row => !disabled.includes(row.id))
  const eligible = temporary ? [] : (data.receivers || [])
  const receivers = eligible.filter(row => receiverIds.includes(row.id))
  const canTransfer = !temporary && selected.length + receivers.length > 1
  function request(values) {
    if (!temporary) return { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(values) }
    const body = new FormData()
    body.append('plan', JSON.stringify({ ...values, source: temporary.source }))
    body.append('workbook', temporary.file, 'assignments.' + temporary.file.name.split('.').pop())
    return { method: 'POST', body }
  }
  const missingLocations = draft && !temporary && enabled('Stores') ? draft.unscheduled.filter(row=>
    row.store_id && row.Reason==='Store missing latitude/longitude') : []
  const activeTarget = row => Number(overrides[row.id] ?? (useSaved ? row.saved_target ?? target : target))
  const months = monthIndex(end) - monthIndex(start) + 1
  // Match pmt_monthly_target_summary until the server returns the authoritative draft.
  const capacity = draft?.targets ?? [...selected, ...receivers].map(row => {
    const released = (stores[row.id] ?? row.stores ?? []).length
    const monthly = activeTarget(row)
    return { employee_id: row.id, technician_name: row.name, assigned_stores: released,
      monthly_target: monthly, total_cycle_capacity: months * monthly, leftover_stores: Math.max(0, released - months * monthly) }
  })
  const targetsValid = selected.length > 0 && capacity.every(row => validTarget(row.monthly_target))
  const homeBased = [...selected, ...receivers].filter(row => data.home_routes.includes(directions[row.id] || direction))
  const missingHome = homeBased.filter(row => !row.has_home)
  const missingRelease = selected.some(row => !(stores[row.id] ?? row.stores).length)
  const ready = !missingHome.length && targetsValid && validTarget(Number(target)) && months >= 1 && months <= 12 && !missingRelease
  function invalidate() { setChangedStore(''); setTeamPreview(null); setEditorDirty(false); setChoices([]); setPendingRoute(null); setResumed(false); setDraft(null); setEdits([]); setEditorOpen(false); setReview(null); setPublishConfirmed(false); setConfirm(false); setNotice(''); setProblem('') }
  function draftParameters() {
    return {
      start, end, mode, direction, default_target: Number(target), use_saved: useSaved, ...options,
      daily_limit: Number(dailyLimit),
      receivers: receivers.map(row => ({
        id: row.id, direction: directions[row.id] || direction,
        ...(overrides[row.id] == null ? {} : { target: Number(overrides[row.id]) }),
      })),
      technicians: selected.map(row => ({
        id: row.id, direction: directions[row.id] || direction,
        ...(overrides[row.id] == null ? {} : { target: Number(overrides[row.id]) }),
        ...(stores[row.id] ? { stores: stores[row.id] } : {}),
      })),
    }
  }
  async function resume() {
    const inputs = savedRoute.inputs
    setBusy(true); setProblem('')
    try {
      const updated = await api(endpoint+'/draft',request(inputs))
      const people = [...inputs.technicians,...inputs.receivers]
      setLocations(false)
      setStart(inputs.start); setEnd(inputs.end); setMode(inputs.mode); setDirection(inputs.direction)
      setTarget(inputs.default_target); setUseSaved(inputs.use_saved); setDailyLimit(inputs.daily_limit)
      setOptions({avoid_weekends:inputs.avoid_weekends,avoid_holidays:inputs.avoid_holidays,avoid_pto:inputs.avoid_pto})
      setDisabled(data.technicians.filter(row=>!inputs.technicians.some(t=>t.id===row.id)).map(row=>row.id))
      setReceiverIds(inputs.receivers.map(t=>t.id))
      setOverrides(Object.fromEntries(people.map(t=>[t.id,t.target])))
      setDirections(Object.fromEntries(people.map(t=>[t.id,t.direction])))
      setStores(Object.fromEntries(inputs.technicians.map(t=>[t.id,t.stores])))
      setEdits(inputs.edits); setChoices(inputs.route_choices); setRunName(inputs.name)
      setDraft({...updated,source_version:inputs.source_version})
      setPendingRoute(savedRoute.pending || null)
      setReview(null); setResumed(true); setNotice('Saved draft restored and checked against current assignments.')
    } catch(error) {
      if (error.status===401) onExpired()
      else setProblem(error.message)
    } finally { setBusy(false) }
  }
  async function discardSaved() {
    if (!window.confirm('Discard your saved route draft for this workspace? Published schedules will be preserved.')) return
    setBusy(true)
    try {
      await post(endpoint+'/discard-route',{confirm:true,saved_version:savedRoute.version})
      setSavedRoute(null)
      if (resumed) invalidate()
    } catch(error) {
      if (error.status===401) onExpired()
      else setProblem(error.message)
    } finally {setBusy(false)}
  }
  async function previewOrder(proposal,signal) {
    try {
      return await api(endpoint+'/draft',{...request({...draftParameters(),edits,source_version:source,preview_route:proposal}),signal})
    } catch(error) {
      if(error.status===401) onExpired()
      throw error
    }
  }
  const scheduledIds = [...new Set(draft?.draft.map(row=>row.employee_id))]
  const reversed = scheduledIds.every(id=>choices.some(item=>item.employee_id===id && item.mode==='reverse'))
  async function previewTeam() {
    setProblem(''); setBusy(true); setReview(null); setPublishConfirmed(false); setNotice('')
    const next = scheduledIds.map(employee_id=>({employee_id, mode:reversed?'recommended':'reverse',
      locked:choices.find(item=>item.employee_id===employee_id)?.locked || []}))
    try {
      const result = await post(endpoint+'/draft',{...draftParameters(),edits,route_choices:next,source_version:source})
      setTeamPreview({...result,restore:reversed,next})
    } catch(error) {
      if(error.status===401) onExpired()
      else setProblem(error.message)
    } finally {setBusy(false)}
  }
  const unfinishedRoutes = resumed && savedRoute?.pending
    ? [savedRoute.pending, ...(savedRoute.other_pending || [])] : []
  function saveOrder(item, unfinished=false) {
    const next = unfinished ? choices : [...choices.filter(choice=>choice.employee_id!==item.employee_id),item]
    const outstanding = unfinishedRoutes.filter(route=>route.employee_id!==item.employee_id)
    if (unfinished) outstanding.unshift(item)
    return saveChoices(next, outstanding, undefined, unfinished ? undefined : item.employee_id)
  }
  async function saveChoices(next, [pending, ...other_pending], version, applied_employee) {
    const replace = !!savedRoute && !resumed
    if (replace && !window.confirm('Replace your earlier saved route draft for this workspace, including any unfinished technician orders?')) return
    setBusy(true); setProblem('')
    try {
      const updated = await post(endpoint+'/save-route',{...draftParameters(),name:effectiveName,edits,
        applied_employee, replace_saved:replace, ...(pending && {pending,other_pending}),...(version && {draft_version:version}),route_choices:next,source_version:source,saved_version:savedRoute?.version})
      setSavedRoute(updated.saved_route); setResumed(true); setChoices(next)
      setDraft({...updated,source_version:source})
      setTeamPreview(null)
      if (pending) {
        setPendingRoute(pending)
        setNotice('Custom order saved in progress. Finish and apply all saved sequences before publishing.')
        return
      }
      setPendingRoute(null)
      setNotice(next.length ? 'Route saved in your draft. Review the monthly stops before publishing.' : 'Draft saved. Resume it here or from Dashboard before publishing.')
    } catch(error) {
      if(error.status===401) onExpired()
      else setProblem(error.message)
    } finally {setBusy(false)}
  }
  const sequence = !enabled('PMT draft route editing') || temporary || editorOpen || editorDirty ? null : {
    choices:draft?.route_comparisons || [], pending:pendingRoute,
    unfinishedRoutes,
    persisted:unfinishedRoutes.some(route=>JSON.stringify(pendingRoute)===JSON.stringify(route)),
    begin:item=>{setReview(null);setPublishConfirmed(false);setPendingRoute(item);setNotice('')},
    save:saveOrder, preview:previewOrder, cancel:()=>resumed && savedRoute?.pending ? invalidate() : setPendingRoute(null), targets:capacity,
  }
  async function submit(event) {
    event.preventDefault()
    if (busy || !ready) return
    if (draft && (edits.length || choices.length) && !window.confirm('Generate a new preview without the current manual route changes? Saved drafts remain available until replaced.')) return
    invalidate()
    setBusy(true)
    setGenerating(true)
    try {
      setLocations(false)
      setDraft(await api(endpoint + '/draft', request(draftParameters())))
      setNotice('Draft generated. Review stops and unscheduled work before publishing.')
    } catch (error) {
      if (error.status === 401) onExpired()
      else setProblem(error.message)
    } finally { setBusy(false); setGenerating(false) }
  }
  async function publish(save) {
    setBusy(true); setProblem(''); setNotice('')
    try {
      const result = await api(endpoint + (save ? '/publish-' + publication : '/publish-review'), request({
        ...draftParameters(), ...ordering, ...(resumed && {saved_version:savedRoute?.version}), edits, publication, name: effectiveName, draft_version: draft.draft_version,
        ...(save ? { confirm: publishConfirmed, confirm_assignments: confirmOwners, signature: review.signature } : {}),
      }))
      if (save) {
        if (resumed) setSavedRoute(null)
        invalidate()
        if (review.owner_changes.length) { setStores({}); setReceiverIds([]) }
        onPublished(result.run_id)
        setNotice('Published PMT run #' + result.run_id + ' · ' + result.created + ' created · ' + result.skipped +
          ' duplicates skipped · ' + result.archived + ' archived · ' + result.completed_kept + ' completed stops preserved from the cycle.')
      } else {
        setReview(result)
        setConfirmOwners(false)
        setPublishConfirmed(false)
      }
    } catch (error) {
      setReview(null)
      setPublishConfirmed(false)
      if (error.status === 401) onExpired()
      else setProblem(error.message)
    } finally { setBusy(false) }
  }
  async function applyEdits(changes) {
    setBusy(true); setProblem(''); setReview(null); setPublishConfirmed(false)
    try {
      const source_version = draft.source_version || draft.draft_version
      const retained = choices.filter(item=>protectedIds.has(item.employee_id))
      const inputs = {...draftParameters(), source_version, edits:changes}
      const updated = resumed
        ? await post(endpoint+'/save-route',{...inputs, name:effectiveName, route_choices:retained, saved_version:savedRoute.version})
        : await api(endpoint+'/draft',request(inputs))
      if (resumed) setSavedRoute(updated.saved_route)
      setDraft({ ...updated, source_version })
      if (updated.owner_changes.length) setPublication('new-cycle')
      setEdits(changes)
      setChoices(retained)
      setEditorDirty(false)
      setEditorOpen(false)
      setNotice(resumed ? 'Draft changes applied and saved. Review before publishing.' : 'Draft changes applied. Review the updated stops before publishing.')
    } catch (error) {
      if (error.status === 401) onExpired()
      else setProblem(error.message)
    } finally { setBusy(false) }
  }
  async function downloadDraft(format, filters = {}) {
    setBusy(true); setProblem('')
    try {
      const response = await fetch('/api/' + endpoint + '/draft-' + format,
        request({ ...draftParameters(), ...ordering, edits, draft_version: draft.draft_version, ...filters }))
      if (response.status === 401) { onExpired(); return }
      if (!response.ok) {
        const body = await response.json().catch(() => ({}))
        throw new Error(body.error || 'Could not export the draft.')
      }
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url
      const extension = ({ pdf: 'pdf', map: 'html', 'route-csv': 'csv' })[format] || 'xlsx'
      link.download = 'pmt-draft' + (extension === format ? '' : '-' + format) +
        (filters.report_employee ? '-tech-' + filters.report_employee : '') + '.' + extension
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (error) {
      setProblem(error.message)
    } finally { setBusy(false) }
  }
  async function saveTargets() {
    setBusy(true); setProblem(''); setNotice('')
    try {
      const result = await post(endpoint + '/targets', {
        confirm, targets: selected.map(row => ({ id: row.id, version: row.version, target: activeTarget(row) })),
      })
      refresh()
      setConfirm(false)
      setNotice(result.saved + ' monthly targets saved to employee profiles.')
    } catch (error) {
      if (error.status === 401) onExpired()
      else setProblem(error.message)
    } finally { setBusy(false) }
  }
  const reports = scheduleReports(workspace,'pmtdraft',{
    recipe:draft && {...draftParameters(),...ordering,edits}, version:draft?.draft_version,start,end
  },['targets','draft','months','routes',draft?.unscheduled.length && 'unscheduled',draft?.owner_changes.length && 'owner_changes'],
  !!draft && !busy && !pendingRoute && !editorOpen && !editorDirty && !changedStore, temporary ? request : null)
  const showPublication = !!draft?.draft.length && !pendingRoute && !editorOpen && !editorDirty && !temporary?.changed
  return <Panel id="create" title="1. Configure your PMT schedule" help="Select the planning period and technicians, generate stops and review overflow. For example, reverse one route and compare estimated miles. A saved draft can flag competing work. Only confirmed publication changes the schedule." action={draft && <Button variant="primary" onClick={() => {
    reviewAnchor.current?.focus()
    reviewAnchor.current?.scrollIntoView({block:'start'})
  }}>Review draft schedule</Button>} subtitle="Choose months and check the included technicians. All assigned stores start released. Changes clear the preview.">
    {resumeRequested && !savedRoute && !draft && <p role="status">No saved route draft is available. Check current assignments before generating.</p>}
    {savedRoute && <div className="filterbar">
      <strong>Saved route draft · {savedRoute.inputs.start} – {savedRoute.inputs.end}</strong>
      {!draft && <Button disabled={busy} onClick={resume}>Resume saved draft</Button>}
      <Button disabled={busy || !!pendingRoute || editorDirty} onClick={discardSaved}>Discard saved draft</Button>
    </div>}
    {!temporary && <Button icon={MapPin} disabled={busy || !!pendingRoute || editorDirty} onClick={() => setLocations(!locations)}>
      {locations ? 'Close home locations' : 'Missing home locations'}
    </Button>}
    {editorDirty && <p role="status">Apply or discard the pending stop edits before changing the cycle or publishing.</p>}
    {locations && !editorDirty && <Suspense fallback={<Pending />}><PmtLocations endpoint={endpoint} onExpired={onExpired}
      onSaved={() => { invalidate(); refresh() }} busy={busy} setBusy={setBusy} /></Suspense>}
    <form onSubmit={submit}>
      <fieldset disabled={busy || !!pendingRoute || editorDirty} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
      <div className="inline-edit">
        <label>Start month<input type="month" value={start} required onChange={event => { setStart(event.target.value); if(event.target.value>end) setEnd(event.target.value); invalidate() }} /></label>
        <label>End month<input type="month" value={end} required onChange={event => { setEnd(event.target.value); invalidate() }} /></label>
        <label>Default monthly target<input type="number" min="1" max="60" value={target} required
          onChange={event => { setTarget(event.target.value); setUseSaved(false); invalidate() }} /></label>
        <label className="checkbox-row"><input type="checkbox" checked={useSaved}
          onChange={event => { setUseSaved(event.target.checked); invalidate() }} />Use saved technician targets</label>
        <small>Editing the default switches off saved targets for this draft. Individual overrides still apply.</small>
      </div>
      <details className="extra-tools">
        <summary>Advanced scheduling options · {direction} · {mode}
          {mode==='Workdays with a stop limit' && ' · '+dailyLimit+' per day'}
          {' · Skip '+(['weekends','holidays','PTO / call-off'].filter((_,i)=>[options.avoid_weekends,options.avoid_holidays,options.avoid_pto][i]).join(', ') || 'no dates')}
        <SectionHint title="Advanced scheduling options"/></summary>
      <ScheduleDefaults service="PMT" options={data} settings={{direction,mode,dailyLimit}} locked={!!draft}
        apply={next=>{setDirection(next.direction);setMode(next.mode);setDailyLimit(next.dailyLimit);invalidate()}}/>
      <div className="inline-edit">
        <Select label="Default route direction" value={direction} options={data.directions} onChange={value => { setDirection(value); invalidate() }} />
        <Select label="Schedule mode" value={mode} options={data.modes} onChange={value => { setMode(value); invalidate() }} />
        {mode === 'Workdays with a stop limit' && <label>Stores per workday<input type="number" min="1" max="60"
          required value={dailyLimit} onChange={event => { setDailyLimit(event.target.value); invalidate() }} /></label>}
      </div>
      <div className="inline-edit">
        {Object.entries({ avoid_weekends: 'Avoid weekends', avoid_holidays: 'Avoid holidays', avoid_pto: 'Avoid PTO / call-off' }).map(([key, label]) =>
          <label className="checkbox-row" key={key}><input type="checkbox" checked={options[key]}
            onChange={event => { setOptions({ ...options, [key]: event.target.checked }); invalidate() }} />{label}</label>)}
      </div>
      {!!homeBased.length && <p className="thresholds">Home-Based orders each month by distance from home for single-store days. Next-Closest starts from home and continues from the last store. Farthest release fills earlier months with distant stores first. Imported carryover keeps priority.</p>}
      </details>
      {!!missingHome.length && <p role="alert">Missing starting coordinates for {missingHome.map(row => row.name).join(', ')}. {temporary ? 'Check the workbook home sheet' : 'Open Missing home locations'} or choose a different route.</p>}
      <h3>Technicians and released stores · {selected.length} of {data.technicians.length} selected</h3>
      <p>Expand a technician to change who is included, override a monthly target or choose which assignments to release.
        {useSaved ? ' Saved targets apply unless overridden.' : ' The default applies unless overridden. Check Use saved technician targets to use individual profiles.'}
        {' '}Only Save monthly targets changes employee profiles. Changing setup clears the current preview.</p>
      <div className="planning-technicians">
      {data.technicians.map(row => <details key={row.id} className="help-section">
        <summary>{row.name} · {(stores[row.id] ?? row.stores).length} released · {disabled.includes(row.id) ? 'Excluded' : 'Included'} · {row.stores.length} assigned · {row.saved_target ?? 'None'} saved target · {activeTarget(row)} stores/month · {directions[row.id] || direction}</summary>
        <div className="inline-edit">
          <label className="checkbox-row"><input type="checkbox" checked={!disabled.includes(row.id)}
            onChange={event => { setDisabled(event.target.checked ? disabled.filter(id => id !== row.id) : [...disabled, row.id]); invalidate() }} />
            Include {row.name}</label>
          <Select label={'Route for ' + row.name} value={directions[row.id] || ''}
            options={[{ value: '', label: 'Use default · ' + direction }, ...data.directions]}
            onChange={value => { setDirections({ ...directions, [row.id]: value }); invalidate() }} />
          <label>Monthly override<input type="number" min="1" max="60" value={overrides[row.id] ?? ''}
            onChange={event => { setOverrides({ ...overrides, [row.id]: event.target.value || null }); invalidate() }} /></label>
          <Button type="button" onClick={() => { setStores({ ...stores, [row.id]: undefined }); invalidate() }}>Release all assigned stores</Button>
        </div>
        <div className="planning-store-list">{row.stores.map(store => <label key={store.store_id}>
          <input type="checkbox" checked={!stores[row.id] || stores[row.id].includes(store.store_id)} onChange={event => {
            const ids = stores[row.id] ?? row.stores.map(item => item.store_id)
            setStores({ ...stores, [row.id]: event.target.checked ? [...ids, store.store_id] : ids.filter(id => id !== store.store_id) })
            invalidate()
          }} /> {store.store_number} · {store.store_city}
        </label>)}</div>
      </details>)}
      </div>
      {!!eligible.length && <details className="help-section">
        <summary>Receive draft stops · {receivers.length} of {eligible.length} unassigned PMT technicians selected</summary>
        <p>Include a technician here, then generate the draft and choose Reassign draft stops.
          Targets here apply to this draft only. For home-based routes, set the technician’s coordinates in Employees first.</p>
        {eligible.map(row => <div className="inline-edit" key={row.id}>
          <label className="checkbox-row"><input type="checkbox" checked={receiverIds.includes(row.id)}
            onChange={event => {
              setReceiverIds(event.target.checked ? [...receiverIds, row.id] : receiverIds.filter(id => id !== row.id))
              invalidate()
            }} />Allow transfers to {row.name}</label>
          {receiverIds.includes(row.id) && <>
            <Select label={'Route for ' + row.name} value={directions[row.id] || ''}
              options={[{ value: '', label: 'Use default · ' + direction }, ...data.directions]}
              onChange={value => { setDirections({ ...directions, [row.id]: value }); invalidate() }} />
            <label>Monthly override for {row.name}<input type="number" min="1" max="60" placeholder={String(activeTarget(row))}
              value={overrides[row.id] ?? ''} onChange={event => {
                setOverrides({ ...overrides, [row.id]: event.target.value || null }); invalidate()
              }} /></label>
          </>}
        </div>)}
      </details>}
      <CycleCapacity months={months} rows={capacity} missingRelease={missingRelease} />
      <div className="inline-edit">
        <Button type="submit" variant="primary" icon={CalendarDays} disabled={busy || !ready}>{generating ? 'Generating draft…' : 'Generate draft'}</Button>
        {!temporary && <details className="extra-tools">
          <summary>Update employee targets<SectionHint title="Update employee targets"/></summary>
          <label className="checkbox-row"><input type="checkbox" checked={confirm} onChange={event => setConfirm(event.target.checked)} />Confirm saving targets to employee profiles</label>
          <Button type="button" disabled={busy || !targetsValid || !confirm} onClick={saveTargets}>Save monthly targets</Button>
        </details>}
      </div>
      </fieldset>
    </form>
    {problem && <p id="planning-error" className="field-error" role="alert">{problem}</p>}
    {notice && <p role="status">{notice}</p>}
    {draft && <>
      <div ref={reviewAnchor} tabIndex={-1} className="draft-summary" role="region" aria-label="Generated draft summary">
        <div className="draft-heading"><h3>2. Review draft · {start} – {end}</h3>{reports.action('draft')}</div>
        <div className="draft-totals">
        <span>{capacity.length} {capacity.length===1?'technician':'technicians'}</span>
        <span>{capacity.reduce((sum,row) => sum + row.assigned_stores,0)} released</span>
        <strong>{draft.draft.length} scheduled</strong><strong className={draft.unscheduled.length?'needs-review':''}>{draft.unscheduled.length} unscheduled</strong>
        <span>Monthly targets · {[...new Set(capacity.map(row => row.monthly_target))].join(', ')}</span>
        </div>
        <p>Draft preview · {resumed ? 'Saved draft #'+savedRoute?.version.slice(0,8) : 'Unsaved draft'} · Check coverage and stop order before publishing.</p>
        <div className="help-actions">
          {!!draft.unscheduled.length && !pendingRoute && <Button variant="primary" onClick={()=>focusSection('unscheduled-stores')}>Review unscheduled stores</Button>}
          {!!draft.draft.length && <Button variant={draft.unscheduled.length?'secondary':'primary'} onClick={()=>focusSection('proposed-stops')}>Review stops and map</Button>}
          {showPublication && <Button onClick={()=>focusSection('publication-options')}>Publication options</Button>}
          {sequence && !resumed && !pendingRoute && <Button disabled={busy} onClick={()=>saveChoices(choices,[],draft.draft_version)}>Save Draft for Later</Button>}
        </div>
      </div>
      {!!draft.conflicts?.length && <details className="task-help">
        <summary>{draft.conflicts.length} potential conflicts to review</summary>
        <p>Existing visits may be kept or superseded during publication review. Resolve competing drafts and evidence holds before publishing.</p>
        <ul>{draft.conflicts.map((issue,index)=><li key={index}>{issue}</li>)}</ul>
      </details>}
      {reports.heading('targets')}
      {!pendingRoute && <CycleReview draft={draft} roster={data.technicians} start={start}/>}
      {!pendingRoute && !!draft.routes.length && <>
        <div className="filterbar"><h3>Route comparison</h3>{reports.action('routes')}</div>
        <p className="thresholds">Estimated straight-line miles between stores, including links between months. Home travel is excluded. A single stop has no mileage to compare.</p>
        <Grid id="employee_id" rows={draft.routes} columns={{ technician: 'Technician', direction: 'Route choice',
          stops: 'Stops', within: 'Miles within months', miles: 'Full route miles', recommended: 'Recommended route miles' }} />
      </>}
      {sequence && !pendingRoute && scheduledIds.length>1 && <>
        <Button disabled={busy} onClick={previewTeam}>{reversed?'Restore All Original Routes':'Reverse All Routes'}</Button>
        {teamPreview && <TeamRouteReview monthly={monthly} preview={teamPreview} problem={problem} busy={busy}
          close={()=>{setTeamPreview(null);setProblem('')}}
          save={()=>saveChoices(teamPreview.next,[],teamPreview.draft_version)}/>}
      </>}
      {!!missingLocations.length && !pendingRoute && !editorOpen && <Select label="Fix missing store coordinates"
        disabled={busy} value="" options={[{label:'Choose an unscheduled store',value:''},
          ...missingLocations.map(row=>({value:String(row.store_id),label:'Store '+row['Store Number']}))]}
        onChange={value=>{
          const row=missingLocations.find(item=>String(item.store_id)===value)
          if(row) setCorrection({store_id:row.store_id,store_number:row['Store Number']})
        }}/>}
      {correction && enabled('Stores') && <StoreCorrection workspace={workspace} area={area} store={correction}
        onExpired={onExpired} onClose={message=>{
          setCorrection(null)
          if (message) {
            setReview(null); setPublishConfirmed(false); setChangedStore(message); refresh()
          }
        }}/>}
      {changedStore && <p role="alert">{changedStore}. The preview still shows the previous store data. Generate a new draft to include the change. Review your route choices again before publishing.</p>}
      {!!draft.draft.length && <h3 id="proposed-stops">Proposed stops and route map</h3>}
      {reports.heading('months')}
      {!!draft.draft.length && <SchedulePreview monthly={monthly} sequence={sequence}
        fixLocation={!temporary && enabled('Stores') && !pendingRoute && !editorOpen ? setCorrection : null} rows={draft.draft} overflow={draft.unscheduled} technicians={data.technicians} months={draft.months} dateField="schedule_date"
        orderField="sequence_number" technicianField="technician" download={downloadDraft} busy={busy || editorOpen || editorDirty}
        useRange={(first, last) => { setStart(first); setEnd(last); setRunName(''); invalidate() }} />}
      {!pendingRoute && <>
      {!!draft.unscheduled.length && <h3 id="unscheduled-stores">Unscheduled stores</h3>}
      {reports.heading('unscheduled')}
      {!!draft.unscheduled.length && <Grid id="store_id" rows={draft.unscheduled.map(row => ({ ...row,
        'Last Scheduled Month': row['Last Scheduled Month']?.slice(0, 7),
        'Last Completed Date': row['Last Completed Date']?.slice(0, 10),
      }))} columns={{
        Technician: 'Technician', 'Store Number': 'Store', City: 'City', Status: 'Status', Reason: 'Unscheduled reason',
        'Cycles Missed': 'Cycles missed', 'Last Scheduled Month': 'Last scheduled', 'Last Completed Date': 'Last completed',
        'Priority Score': 'Rotation priority',
      }} />}
      {!!protectedIds.size && <p>Reversed, custom and locked routes are protected from manual edits and transfers. Choose a technician and restore their original route before changing their dates or assignments. Clear any position locks in Custom Route.</p>}
      {!!manualRows.length && <Button disabled={busy} onClick={() => { setEditorOpen(!editorOpen); setReview(null); setPublishConfirmed(false) }}>
        {editorOpen ? 'Close draft editor' : monthly ? 'Edit draft months and stop order' : 'Edit draft dates and stop order'}
      </Button>}
      {!editorOpen && canTransfer && manualTargets.length > 1 && !!manualRows.length &&
        <Button disabled={busy} onClick={() => { setEditorOpen(true); setReview(null); setPublishConfirmed(false) }}>Reassign draft stops</Button>}
      {!!draft.owner_changes.length && !editorOpen && <>
        <div className="filterbar"><h3>Proposed PMT assignment changes</h3>{reports.action('owner_changes')}</div>
        <p>Only a new cycle can save these changes. Publishing changes current PMT ownership immediately, even for a future cycle. BET and Calibration stay unchanged.</p>
        <Grid id="id" rows={draft.owner_changes} columns={{ store: 'Store', from: 'Current technician', to: 'Proposed technician' }} />
      </>}
      {draft.export_review && !editorOpen && !editorDirty && <PmtExportReview review={draft.export_review} download={downloadDraft} busy={busy} />}
      {!!draft.draft.length && !editorOpen && !editorDirty && <div className="download-row">
        <Button disabled={busy} onClick={() => downloadDraft('routes')}>Draft routes Excel</Button>
        <Button disabled={busy} onClick={() => downloadDraft('options')}>Compare home and next-closest Excel</Button>
        <Button disabled={busy} onClick={() => downloadDraft('full')}>Full draft Excel</Button>
      </div>}
      {!!draft.unscheduled.length && <Button disabled={busy || editorOpen || editorDirty} onClick={() => downloadDraft('unscheduled')}>Unscheduled stores Excel</Button>}
      {reports.center}
      <Button disabled={busy} onClick={()=>{if (!editorDirty || window.confirm('Discard pending stop edits and clear this preview?')) invalidate()}}>Clear draft</Button>
      {(editorOpen || editorDirty) && <div hidden={!editorOpen}><DraftEditor monthly={monthly} rows={manualRows} busy={busy} apply={applyEdits} start={start} months={months} targets={manualTargets}
        allowTransfer={canTransfer && manualTargets.length > 1} prior={edits} setDirty={setEditorDirty}
        discard={()=>{setEditorDirty(false);setEditorOpen(false)}} /></div>}
      {temporary?.changed && <p className="help-notice">To publish changed assignments, save them in Import PMT assignments and rebuild from the saved roster first.</p>}
      {showPublication && <><div className="inline-edit">
        <h3 id="publication-options">3. Publish schedule</h3>
        <label>Schedule name <input disabled={busy} maxLength={220} value={effectiveName} onChange={event => {
          setRunName(event.target.value); setReview(null); setPublishConfirmed(false)
        }} /></label>
        <Select label="How do you want to publish?" disabled={busy || !!draft.owner_changes.length} value={publication}
          options={Object.entries(publications).map(([value, item]) => ({ value, label: item.label }))}
          onChange={value => { setPublication(value); setReview(null); setPublishConfirmed(false); setProblem('') }} />
        <Button variant={review?"secondary":"primary"} onClick={() => publish(false)} disabled={busy || !!changedStore}>{choice.review}</Button>
      </div><p className="thresholds">{choice.description}</p></>}
      {review && <Panel id="publication-review" title={choice.review} help="Compare the overlap actions before confirming. Add Missing Stops preserves existing work. Replace Unfinished Stops also supersedes omitted visits for the selected technicians and period. Start a New Cycle checks assignments and archives reviewed unfinished overlaps. For example, cancel and rescan if another technician already covers a proposed visit. Completed visits stay protected." subtitle={effectiveName + ' · ' + start + ' to ' + end}>
        {!!review.coverage.length && <Grid id="employee_id" columns={{ technician: 'Technician', assigned_stores: 'Assigned stores', draft_stops: 'Draft stops' }} rows={review.coverage} />}
        {!!review.issues.length && <Grid columns={{ technician: 'Technician', store_number: 'Store', problem: 'Fix before publishing' }} rows={review.issues} />}
        {review.draft.some(row => row.status === 'Completed') && <p role="alert">
          This draft records {review.draft.filter(row => row.status === 'Completed').length} completed stops. Confirm only if these visits took place.
        </p>}
        {!!review.overlaps.length && <Grid id="item_id" columns={{ saved_schedule: 'Saved schedule', run_id: 'Run ID', store_number: 'Store',
          technician: 'Technician', schedule_date: 'Date or month', status: 'Current status', action: 'On publish' }}
          rows={review.overlaps.map(row => ({ ...row, schedule_date: visitDate(row) }))} />}
        {review.blocked && <p role="alert">{review.blocked}</p>}
        {!review.blocked && !review.issues.length && <>
          {!!review.owner_changes.length && <label className="checkbox-row"><input type="checkbox" checked={confirmOwners}
            onChange={event => setConfirmOwners(event.target.checked)} />Confirm changing current PMT assignments for {review.owner_changes.length} stores</label>}
          <label className="checkbox-row"><input type="checkbox" checked={publishConfirmed} onChange={event => setPublishConfirmed(event.target.checked)} />
            {choice.confirm}</label>
          <Button variant="primary" disabled={busy || !publishConfirmed || (!!review.owner_changes.length && !confirmOwners)} onClick={() => publish(true)}>{choice.save}</Button>
        </>}
      </Panel>}
      </>}
    </>}
  </Panel>
}

function DraftEditor({ monthly, rows, busy, apply, start, months, targets, allowTransfer, prior, setDirty, discard }) {
  const [details, setDetails] = useState(false)
  const [destination, setDestination] = useState(null)
  function dropTarget(event, source) {
    const handle = document.elementFromPoint(event.clientX, event.clientY)?.closest('[data-draft-index]')
    if (!handle || handle.closest('form') !== event.currentTarget.closest('form')) return null
    const target = Number(handle.dataset.draftIndex)
    return target !== source && group(changes[source]) === group(changes[target]) ? target : null
  }
  const [search, setSearch] = useState('')
  const [person, setPerson] = useState('')
  const [period, setPeriod] = useState('')
  const [page, setPage] = useState(1)
  const periods = Array.from({ length: months }, (_, i) => {
    const offset = monthIndex(start) + i - 1
    return Math.floor(offset / 12) + '-' + String(offset % 12 + 1).padStart(2, '0')
  })
  const [original] = useState(() => rows.map(row => ({
    employee_id: row.original_employee_id ?? row.employee_id, target_employee_id: row.employee_id, store_id: row.store_id,
    planned_month: row.month_start.slice(0, 7),
    schedule_date: row.schedule_date.slice(0, 10), sequence_number: row.sequence_number,
    notes: row.notes || '', status: row.status, estimated_drive_time: row.estimated_drive_time || '',
  })))
  const [changes, setChanges] = useState(original)

  function update(index, field, value) {
    setChanges(current => current.map((row, position) => index === position ? { ...row, [field]: value } : row))
  }

  const group = row => row.target_employee_id + ':' + row.planned_month
  const order = (a, b) => a.sequence_number - b.sequence_number
  function move(index, month, position, owner = changes[index].target_employee_id) {
    const moving = changes[index]
    const into = group({ target_employee_id: owner, planned_month: month })
    const destination = changes.filter(row => row !== moving && group(row) === into).sort(order)
    destination.splice(position == null ? destination.length : position - 1, 0, moving)
    const source = changes.filter(row => row !== moving && group(row) === group(moving)).sort(order)
    const positions = new Map()
    for (const route of [source, destination]) route.forEach((row, i) => positions.set(row, i + 1))
    const [year, number] = month.split('-').map(Number)
    const day = Math.min(Number(moving.schedule_date.slice(8)) || 1, new Date(Date.UTC(year, number, 0)).getUTCDate())
    setChanges(changes.map(row => {
      if (!positions.has(row)) return row
      const revised = { ...row, sequence_number: positions.get(row) }
      if (row === moving) revised.target_employee_id = owner
      if (row === moving && month !== row.planned_month) {
        revised.planned_month = month
        revised.schedule_date = month + '-' + String(day).padStart(2, '0')
      }
      return revised
    }))
  }
  const sizes = new Map()
  changes.forEach(row => sizes.set(group(row), (sizes.get(group(row)) || 0) + 1))
  const sorted = changes.map((row, index) => ({ ...rows[index], ...row, index }))
    .sort((a, b) => group(a).localeCompare(group(b)) || order(a, b))
  const term = search.trim().toLowerCase()
  const matched = sorted.filter(row => (!person || String(row.target_employee_id) === person)
    && (!period || row.planned_month === period)
    && (!term || [row.store_number, row.address, row.city, row.state, row.zip].join(' ').toLowerCase().includes(term)))
  const currentPage = Math.min(page, Math.max(1, Math.ceil(matched.length / 25)))
  const positions = new Set()
  const invalid = sorted.filter(row => {
    const key = group(row) + ':' + row.sequence_number
    const duplicate = positions.has(key)
    positions.add(key)
    return duplicate || !Number.isInteger(row.sequence_number) || row.sequence_number < 1 ||
      row.sequence_number > sizes.get(group(row)) || row.schedule_date.slice(0, 7) !== row.planned_month
  })
  const modified = changes.filter((row, index) => Object.keys(row).some(key => row[key] !== original[index][key]))
  React.useEffect(()=>setDirty(modified.length>0),[modified.length,setDirty])
  const over = targets.flatMap(row => periods.filter(month => sizes.get(row.employee_id + ':' + month) > row.monthly_target)
    .map(month => row.technician_name + ' · ' + month + ' exceeds the target of ' + row.monthly_target))
  return <form onSubmit={event => {
    event.preventDefault()
    if (invalid.length || over.length || busy) return
    const edits = new Map(prior.map(row => [row.store_id, row]))
    modified.forEach(row => edits.set(row.store_id, row))
    apply([...edits.values()])
  }}>
    <p className="thresholds">Drag store numbers within a route or use the arrows. {monthly
      ? 'Moving to a different month adds the stop at the end. No day is booked.'
      : 'Moving to a different month appends the stop and keeps the day when possible. Review manual dates for time off and holidays.'} Drive time appears in draft exports only.</p>
    {allowTransfer && <p>Choose another included technician to propose a PMT transfer. It stays in this draft until separately confirmed at new-cycle publication.</p>}
    {over.map((text, i) => <p role="alert" key={i}>{text}. Move another stop before applying.</p>)}
    <fieldset disabled={busy} style={{ border: 0, padding: 0, minWidth: 0, margin: 0 }}>
    <div className="filterbar">
      <SearchBox placeholder="Find a draft store or address…" value={search} onChange={value => { setSearch(value); setPage(1) }} />
      <Select label="Edit technician" value={person} onChange={value => { setPerson(value); setPage(1) }}
        options={[{ value: '', label: 'All technicians' }, ...targets.map(row => ({ value: String(row.employee_id), label: row.technician_name }))]} />
      <Select label="Edit month" value={period} onChange={value => { setPeriod(value); setPage(1) }}
        options={[{ value: '', label: 'All months' }, ...periods]} />
      <Button type="button" onClick={() => { setSearch(''); setPerson(''); setPeriod(''); setPage(1) }}>Clear editor filters</Button>
      <Button type="button" aria-pressed={details} onClick={() => setDetails(!details)}>{details ? 'Hide route details' : 'Show route details'}</Button>
    </div>
    {details && <p className="thresholds">Locations and distances reflect the last applied draft. Apply your edits to recalculate the route.</p>}
    <p aria-live="polite">{matched.length} matching stops · {modified.length} changed across all pages. Applying includes hidden edits.</p>
    {!!invalid.length && <p role="alert">Check planned dates and unique stop positions for stores {invalid.map(row => row.store_number).join(', ')}.</p>}
    <Grid id="store_id" columns={{ technician: 'Technician', store: 'Store', month: 'Planned month', ...(!monthly && { date: 'Scheduled date' }),
      position: 'Stop order', status: 'Status', notes: 'Notes', estimate: 'Estimated drive time',
      ...(details ? { address: 'Address', city: 'City', state: 'State', zip: 'ZIP', distance_from_home: 'Miles from home',
        miles_from_previous_stop: 'Miles from previous stop', latitude: 'Latitude', longitude: 'Longitude',
        home_latitude: 'Home latitude', home_longitude: 'Home longitude', work_type: 'Service', ...(!monthly && { month_start: 'Month start' }),
        employee_id: 'Technician ID', store_id: 'Store ID' } : {}) }}
      rows={matched.slice((currentPage - 1) * 25, currentPage * 25).map(row => {
        const index = row.index
        return {
        ...rows[index], month_start: rows[index].month_start.slice(0, 10),
        technician: allowTransfer ? <select aria-label={'Technician for store ' + row.store_number} value={row.target_employee_id}
          onChange={event => move(index, row.planned_month, null, Number(event.target.value))}>
          {targets.map(tech => <option value={tech.employee_id} key={tech.employee_id}>{tech.technician_name}</option>)}
        </select> : row.technician,
        store: <span data-draft-index={index} className={'badge ' + (destination === index ? 'mint' : 'blue')}
          style={{ cursor: 'grab', touchAction: 'none', userSelect: 'none', minHeight: 40, paddingInline: 12 }}
          aria-label={'Drag store ' + row.store_number} onPointerDown={event => {
            if (!busy && event.isPrimary && event.button === 0) event.currentTarget.setPointerCapture(event.pointerId)
          }} onPointerMove={event => {
            if (event.currentTarget.hasPointerCapture(event.pointerId)) setDestination(dropTarget(event, index))
          }} onLostPointerCapture={() => setDestination(null)}
          onPointerUp={event => {
            if (busy || !event.currentTarget.hasPointerCapture(event.pointerId)) return
            const target = dropTarget(event, index)
            if (target != null) move(index, row.planned_month, changes[target].sequence_number)
            setDestination(null)
          }}><GripVertical size={16} />{row.store_number}</span>,
        month: <select aria-label={'Planned month for store ' + row.store_number} value={row.planned_month}
          onChange={event => move(index, event.target.value)}>{periods.map(value => <option key={value}>{value}</option>)}</select>,
        date: !monthly && <input required type="date" aria-label={'Date for store ' + row.store_number} value={changes[index].schedule_date}
          onChange={event => update(index, 'schedule_date', event.target.value)} />,
        position: <div className="inline-edit" style={{ flexWrap: 'nowrap', padding: 0 }}><input style={{ width: '5rem' }} required type="number" min="1" max={sizes.get(group(row))}
          aria-label={'Stop order for store ' + row.store_number} value={changes[index].sequence_number}
          onChange={event => update(index, 'sequence_number', Number(event.target.value))} />
          <Button type="button" icon={ArrowUp} disabled={changes[index].sequence_number <= 1}
            aria-label={'Move store ' + row.store_number + ' earlier'} onClick={() => move(index, row.planned_month, row.sequence_number - 1)} />
          <Button type="button" icon={ArrowDown} disabled={changes[index].sequence_number >= sizes.get(group(row))}
            aria-label={'Move store ' + row.store_number + ' later'} onClick={() => move(index, row.planned_month, row.sequence_number + 1)} /></div>,
        status: <select aria-label={'Status for store ' + row.store_number} value={changes[index].status}
          onChange={e => update(index, 'status', e.target.value)}>
          {['Scheduled', 'Needs Rescheduled', 'Rescheduled', 'Rain Delay', 'Not Completed', 'Completed'].map(value =>
            <option key={value}>{value}</option>)}</select>,
        notes: <input aria-label={'Notes for store ' + row.store_number} maxLength={8000} value={changes[index].notes}
          onChange={e => update(index, 'notes', e.target.value)} />,
        estimate: <input aria-label={'Estimated drive time for store ' + row.store_number} maxLength={100} value={changes[index].estimated_drive_time}
          onChange={e => update(index, 'estimated_drive_time', e.target.value)} />,
      }})} />
    {matched.length > 25 && <Pager page={currentPage} total={matched.length} setPage={setPage} />}
    <Button type="submit" variant="primary" disabled={busy || !!over.length || !!invalid.length}>Apply draft edits</Button>
    <Button type="button" onClick={()=>{if(!modified.length || window.confirm('Discard pending stop edits?')) discard()}}>Cancel edits</Button>
    </fieldset>
  </form>
}

export function CarryoverPlanner({ workspace, technician, onExpired, refresh }) {
  const endpoint = 'workspaces/' + workspace + '/pmt-planning'
  const { data, error } = useResource(endpoint, onExpired)
  if (!data) return <Pending error={error} />
  const technicians = data.technicians.filter(row => String(row.id) === technician)
  if (!technicians.length) return <p role="alert">This technician has no active PMT assignments.</p>
  return <PriorityRoute data={{ ...data, technicians }} endpoint={endpoint} onExpired={onExpired} refresh={refresh} />
}

function PriorityRoute({ data, endpoint, onExpired, refresh }) {
  const [employee, setEmployee] = useState(String(data.technicians[0].id))
  const [month, setMonth] = useState(upcomingMonth)
  const [direction, setDirection] = useState(data.priority_directions[0])
  const [edited, setEdited] = useState(null)
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [success, setSuccess] = useState('')
  const rows = edited || preview?.route || []
  const priorityStops = rows.filter(row => row.Priority).length
  function reset() {
    setPreview(null); setEdited(null); setConfirm(false); setError(''); setSuccess('')
  }
  function canMove(from, to) {
    return !busy && from !== to && !!rows[from] && !!rows[to] && rows[from].Priority === rows[to].Priority
  }
  function move(from, to) {
    if (!canMove(from, to)) return
    const next = rows.slice()
    next.splice(to, 0, next.splice(from, 1)[0])
    setEdited(next); setConfirm(false); setError('')
  }
  async function apply() {
    setBusy(true); setError(''); setSuccess('')
    try {
      const result = await post(endpoint + '/apply-priority', {
        employee: Number(employee), start: month, direction, review: preview.review, confirm,
        order: preview.route.map(row => row.store_id),
      })
      setSuccess(result.saved + ' stops saved to ' + preview.run_name + ' · #' + preview.run_id + '.')
      refresh()
      setPreview(null)
      setConfirm(false)
    } catch (error) {
      if (error.status === 401) onExpired()
      else setError(error.message)
    } finally { setBusy(false) }
  }
  async function build(order) {
    setBusy(true); setError(''); setConfirm(false); setSuccess('')
    try {
      setPreview(await post(endpoint + '/priority', { employee: Number(employee), start: month, direction, order }))
      setEdited(null)
    }
    catch (error) {
      if (error.status === 401) onExpired()
      else setError(error.message)
    } finally { setBusy(false) }
  }
  return <Panel title="Carryover priority route" subtitle="Preview prior-cycle carryover ahead of the rest of the technician’s eligible territory.">
    <form className="inline-edit" onSubmit={event => { event.preventDefault(); build() }}>
      <Select label="Priority technician" value={employee} options={data.technicians.map(row => ({ value: String(row.id), label: row.name }))}
        disabled={busy} onChange={value => { setEmployee(value); reset() }} />
      <label>Priority start month<input disabled={busy} type="month" value={month} required onChange={event => { setMonth(event.target.value); reset() }} /></label>
      <Select label="Priority direction" disabled={busy} value={direction} options={data.priority_directions} onChange={value => { setDirection(value); reset() }} />
      <Button type="submit" disabled={busy || !!edited} variant="primary">Preview priority route</Button>
    </form>
    {error && <p role="alert">{error}</p>}
    {success && <p role="status">{success}</p>}
    {preview && <>
      <p className="thresholds">{preview.run_name} · #{preview.run_id} · {preview.status} · {preview.assigned} assigned · {preview.monthly_target} stores/month · {preview.priority_count} priority stores · {preview.already_handled} already handled</p>
      <div className="import-counts">
        <span><b>{priorityStops}</b>Priority stops</span><span><b>{rows.length - priorityStops}</b>Normal stops</span>
        <span><b>{preview.overflow.length}</b>Overflow</span>
        {!edited && <><span><b>{preview.added}</b>Added</span><span><b>{preview.moved}</b>Moved</span>
          <span><b>{preview.unchanged}</b>Unchanged</span></>}
      </div>
      <details><summary>Current future schedule and store coverage</summary>
        <Grid columns={{store_number:'Store',schedule_date:'Current date',sequence_number:'Stop',status:'Status'}}
          rows={preview.current.map(row => ({ ...row, schedule_date: visitDate(row) }))} />
        {!!preview.handled.length && <><h3>Completed or earlier upcoming</h3>
          <Grid columns={{store_number:'Store',store_city:'City'}} rows={preview.handled} /></>}
      </details>
      {!!rows.length && <details>
        <summary>Reorder priority route</summary>
        <p>Drag a stop or use the arrows within its group. Priority stops stay first.</p>
        <ol className="priority-stops">{rows.map((row, i) => <li key={row.store_id} draggable={!busy}
          onDragStart={e => e.dataTransfer.setData('application/x-priority-stop', String(i))}
          onDragOver={e => e.preventDefault()} onDrop={e => {
            e.preventDefault()
            const value = e.dataTransfer.getData('application/x-priority-stop')
            if (value) move(Number(value), i)
          }}>
          <GripVertical size={16} aria-hidden="true" />
          <span className={'badge ' + (row.Priority ? 'orange' : 'mint')}>{row.Priority ? 'Priority' : 'Normal'}</span>
          <div><strong>{i+1}. Store {row.store_number}</strong><p>{row.Reason}</p></div>
          <div className="help-actions">{[-1,1].map(step => <Button key={step}
            icon={step < 0 ? ArrowUp : ArrowDown} disabled={!canMove(i,i+step)} onClick={() => move(i,i+step)}
            aria-label={'Move store ' + row.store_number + (step < 0 ? ' up' : ' down')} />)}</div>
        </li>)}</ol>
      </details>}
      {edited ? <div className="filterbar">
        <Button variant="primary" disabled={busy} onClick={() => build(edited.map(row => row.store_id))}>Recalculate priority route</Button>
        <Button disabled={busy} onClick={() => { setEdited(null); setError('') }}>Discard order changes</Button>
      </div> : <>
      {!!preview.issues.length && <p role="alert">{preview.issues.join(' · ')}</p>}
      <div className="filterbar">{Object.entries(preview.months).map(([name,count]) =>
        <span key={name} className="badge blue">{name} · {count} stops</span>)}</div>
      <SchedulePreview rows={preview.route} dateField="Proposed Date" orderField="Proposed Stop" technicianField="technician_name" />
      {!!preview.overflow.length && <Grid id="store_id" rows={preview.overflow} columns={{ store_number: 'Store', store_city: 'City', Reason: 'Overflow reason' }} />}
      {!!preview.route.length && !preview.issues.length && <div className="inline-edit">
        <label className="checkbox-row"><input type="checkbox" checked={confirm} onChange={event => setConfirm(event.target.checked)} />
          Confirm replacing this technician’s listed visits in this release cycle with the reviewed stop order</label>
        <Button explain="Apply priority route" variant="primary" onClick={apply} disabled={busy || !confirm}>Apply priority route to {preview.status === 'Published' ? 'published' : 'active'} schedule</Button>
      </div>}
      </>}
    </>}
  </Panel>
}

function SchedulePreview({ monthly, sequence, fixLocation, rows, overflow = [], technicians = [], dateField, orderField, technicianField, months, download, useRange, busy }) {
  const [show, setShow] = useState(false)
  const [technician, setTechnician] = useState(() => String(sequence?.pending?.employee_id ?? ''))
  const [first, setFirst] = useState('')
  const [last, setLast] = useState('')
  const [highlight, setHighlight] = useState(null)
  const [hidden, setHidden] = useState([])
  const [showRemaining, setShowRemaining] = useState(false)
  const [showBases, setShowBases] = useState(false)
  const owner = row => String(row.employee_id ?? row[technicianField])
  const names = new Map(rows.map(row => [owner(row), row[technicianField]]))
  const selectedOwner = sequence?.pending ? String(sequence.pending.employee_id) : names.has(technician) ? technician : ''
  const [routeTools,setRouteTools]=useState(!!sequence?.pending)
  function chooseOwner(id) {
    setTechnician(id); setFirst(''); setLast(''); setHidden([]); setHighlight(null)
    if (!sequence?.pending) return
    const employee_id = Number(id)
    const saved = sequence.unfinishedRoutes.find(item=>item.employee_id===employee_id)
    const stops = rows.filter(row=>owner(row)===id).sort((a,b)=>
      a.month_start.localeCompare(b.month_start) || a[orderField]-b[orderField])
    sequence.begin(saved || {employee_id, mode:'custom', stores:stops.map(row=>row.store_id),
      locked:sequence.choices.find(item=>item.employee_id===employee_id)?.locked || []})
  }
  const scoped = rows.filter(row => !selectedOwner || owner(row) === selectedOwner)
  if (months) scoped.sort((a,b) => a.month_start.localeCompare(b.month_start) || a[orderField] - b[orderField])
  const monthOf = row => (row.month_start || row[dateField])?.slice(0, 7)
  const dates = [...new Set(scoped.map(monthOf))].filter(Boolean).sort()
  const start = dates.includes(first) ? first : dates[0]
  const end = dates.includes(last) && last >= start ? last : dates.at(-1)
  const inRange = month => month >= start && month <= end
  const positions = new Map()
  const visible = scoped.filter(row => !months || inRange(monthOf(row))).map(row => {
    const key = owner(row)
    positions.set(key, (positions.get(key) || 0) + 1)
    return { ...row, routeOrder: positions.get(key) }
  })
  const monthRows = (months || []).filter(row => (!selectedOwner || owner(row) === selectedOwner) && inRange(row.month))
  const within = monthRows.reduce((sum, row) => sum + row.within, 0)
  const previous = new Set()
  let full = within
  for (const row of monthRows) {
    if (previous.has(row.employee_id)) full += row.bridge
    previous.add(row.employee_id)
  }
  const byMonth = months && selectedOwner && start !== end
  const keys = byMonth ? dates : [...names.keys()]
  const paint = row => row.overflow ? '#717780' : shade(keys.indexOf(byMonth ? monthOf(row) : owner(row)))
  const located = row => Number.isFinite(row.latitude) && Number.isFinite(row.longitude)
    && Math.abs(row.latitude) <= 90 && Math.abs(row.longitude) <= 180
  const shown = visible.filter(row => !byMonth || !hidden.includes(monthOf(row)))
  const missing = shown.filter(row => !located(row))
  const inventory = new Map(technicians.flatMap(person => person.stores.map(store => [store.store_id,store])))
  const remaining = overflow.filter(row => !selectedOwner || owner(row) === selectedOwner).map(row => ({
    ...inventory.get(row.store_id), store_id:row.store_id, store_number:row['Store Number'],
    technician:row.Technician, overflow:true, status:row.Reason
  }))
  const bases = new Map()
  const routes = []
  const routeColors = []
  const prior = new Map()
  for (const row of shown) {
    const key = owner(row)
    const previous = prior.get(key)
    if (previous && located(previous) && located(row) && previous.routeOrder + 1 === row.routeOrder) {
      routes.push([[previous.longitude,previous.latitude],[row.longitude,row.latitude]])
      routeColors.push(paint(row))
    }
    prior.set(key,row)
    if (showBases && !bases.has(key)) bases.set(key, {
      name:names.get(key), latitude:row.home_latitude, longitude:row.home_longitude
    })
  }
  const points = [...shown, ...(showRemaining ? remaining : [])].map(row => ({ ...row,id:row.store_id }))
  function select(id) {
    setHighlight(id)
    setShow(true)
    const stop = visible.find(row=>row.store_id===id)
    if (stop) setHidden(current=>current.filter(month=>month!==monthOf(stop)))
  }
  const filters = { map_employee: Number(selectedOwner), map_start: start, map_end: end }
  return <>
    <div className="map-selection">
      <Select label="Preview technician" disabled={!!sequence?.pending && (busy || !sequence.persisted)}
        value={selectedOwner} options={[
          ...(!sequence?.pending ? [{ label: 'All technicians', value: '' }] : []),
          ...Array.from(names, ([value, name]) => ({ value, label:name +
            (sequence?.unfinishedRoutes.some(item=>String(item.employee_id)===value) ? ' · In progress' : '') }))]}
        onChange={chooseOwner} />
      {sequence?.pending && names.size>1 && <p>{sequence.persisted
        ? 'Select another technician to work on their custom route. Your current order is saved.'
        : 'Save or apply your order before switching technicians.'}</p>}
      {months && !sequence?.pending && <>
        <Select label="Route start month" value={start} options={dates} onChange={value => {
          setFirst(value)
          if (value > end) setLast(value)
        }} />
        <Select label="Route end month" value={end} options={dates.filter(month => month >= start)} onChange={setLast} />
        <Button disabled={busy} onClick={() => useRange(start, end)}>Use range for next draft</Button>
      </>}
      {!sequence?.pending && <Button icon={MapPin} onClick={() => setShow(!show)}>{show ? 'Hide draft map' : 'Show draft map'}</Button>}
    </div>
    {sequence && selectedOwner && <details className="extra-tools" open={routeTools || !!sequence.pending} onToggle={event=>setRouteTools(event.currentTarget.open)}><summary>Advanced route editing · reverse, restore or customize<SectionHint title="Advanced route editing"/></summary>
      <PmtSequence monthly={monthly} key={selectedOwner} rows={scoped} owner={selectedOwner} {...sequence} busy={busy}
      target={sequence.targets.find(row=>String(row.employee_id)===selectedOwner)?.monthly_target}
      choice={sequence.choices.find(row=>String(row.employee_id)===selectedOwner)}/></details>}
    {sequence && !selectedOwner && <p>Choose a technician to review the full cycle, reverse the route or set a custom order.</p>}
    {!sequence?.pending && <>
    {months && <>
      <p>{visible.length} {visible.length===1?'stop':'stops'} · {previous.size} {previous.size===1?'technician':'technicians'} · {within.toFixed(1)} miles within months · {full.toFixed(1)} full route miles</p>
      <details><summary>Monthly routes and store order</summary>
        <Grid columns={{ month: 'Month', technician: 'Technician', direction: 'Route method', stops: 'Stops', within: 'Miles within month', stores: 'Store order' }}
          rows={monthRows.map(row => ({ ...row, within: row.within.toFixed(1) }))} />
      </details>
      <div className="filterbar" role="group" aria-label="Month summary">
        <b>Review one month</b>
        {dates.map(month => <Button key={month} aria-pressed={month === start && month === end}
          onClick={() => { setFirst(month); setLast(month) }}>{month}</Button>)}
        <Button onClick={() => { setFirst(''); setLast('') }}>Full range</Button>
      </div>
      {start === end && <Grid columns={{ technician: 'Technician', stops: 'Stores this month', stores: 'Store order' }}
        rows={monthRows} id="employee_id" />}
      {selectedOwner ? <div className="download-row">
        <Button disabled={busy} onClick={() => download('map', filters)}>Route map HTML</Button>
        <Button disabled={busy} onClick={() => download('route-csv', filters)}>Selected route CSV</Button>
      </div> : <p className="thresholds">Choose a technician to download their route map and stop list.</p>}
    </>}
    {show && <Suspense fallback={<Pending />}>
      <p role="status">{shown.length - missing.length} mapped · {missing.length} without usable coordinates · {visible.length - shown.length} hidden · {visible.length} scheduled in range</p>
      {!!missing.length && <p>Unmapped stores · {missing.map(row=>row.store_number).join(', ')}</p>}
      {fixLocation && !!missing.length && <Select label="Fix missing coordinates for a scheduled store" disabled={busy} value=""
        options={[{label:'Choose a store',value:''},...missing.map(row=>({value:String(row.store_id),label:'Store '+row.store_number}))]}
        onChange={value=>value && fixLocation(missing.find(row=>String(row.store_id)===value))}/>}
      <div className="map-legend">
        {keys.filter(key => !byMonth || inRange(key)).map(key => <label key={key} className="checkbox-row">
          {byMonth && <input type="checkbox" checked={!hidden.includes(key)}
            onChange={e => setHidden(e.target.checked ? hidden.filter(m=>m!==key) : [...hidden,key])} />}
          <i style={{background:shade(keys.indexOf(key))}} />{byMonth ? key : names.get(key)}
        </label>)}
        {months && <label className="checkbox-row"><input type="checkbox" checked={showBases} onChange={e=>setShowBases(e.target.checked)} />Show technician bases</label>}
        {!!remaining.length && <label className="checkbox-row"><input type="checkbox" checked={showRemaining} onChange={e=>setShowRemaining(e.target.checked)} />
          Released but unscheduled · {remaining.filter(located).length} of {remaining.length} mappable</label>}
      </div>
      <p className="thresholds">Dashed lines show proposed stop order, not driving directions. Follow increasing numbers from first to final stop. Visibility affects only the map.</p>
      <GeographicMap title="PMT draft route map" stores={points}
        fitKey={[selectedOwner, start, end, showRemaining].join(':')} routes={routes} routeColors={routeColors}
        colorFor={paint} numberFor={row => row.routeOrder} bases={[...bases.values()]} selected={highlight == null ? [] : [highlight]}
        onStore={months ? setHighlight : undefined}
        selectOnMarker={!!months} stopPopup={!!months}
        haloFor={row => !months && row.Priority && '#c2410c'}
        describe={row => [row[technicianField], row.overflow ? 'Released · Unscheduled' : 'Route stop ' + row.routeOrder,
          row.routeOrder===1 && 'First stop', !row.overflow && row.routeOrder===positions.get(owner(row)) && 'Final stop',
          months && !row.overflow && row.month + ' · Monthly stop ' + row[orderField], monthly ? monthOf(row) : visitDate(row, dateField),
          row.address || row.store_address, row.city || row.store_city, row.state || row.store_state, row.status,
          (row.imported_carryover || row.front_of_line_carryover) && 'Carryover', !months && row.Reason].filter(Boolean)} />
    </Suspense>}
    {months ? <DraftStops monthly={monthly} highlight={highlight} select={select} key={[selectedOwner, start, end].join(':')} rows={visible} /> :
      <Grid id="store_id" rows={visible.map(row => ({ ...row, [dateField]: visitDate(row, dateField),
        priorityLabel: row.Priority ? 'Priority' : 'Normal' }))}
        columns={{ routeOrder: 'Overall stop', store_number: 'Store', priorityLabel: 'Priority', Reason: 'Reason',
          [technicianField]: 'Technician', 'Proposed Month': 'Month', [dateField]: 'Date', [orderField]: 'Stop' }} />}
    </>}
  </>
}

function DraftStops({ monthly, rows, highlight, select }) {
  const [search, setSearch] = useState('')
  const [full, setFull] = useState(false)
  const [page, setPage] = useState(1)
  const q = search.trim().toLowerCase()
  React.useEffect(() => {
    const index = rows.findIndex(row => row.store_id === highlight)
    if (index >= 0) { setSearch(''); setPage(Math.floor(index / 25) + 1) }
  }, [highlight])
  const matches = !q ? rows : rows.filter(row =>
    [row.technician, row.store_number, row.address, row.city, row.state, row.zip, row.status, row.notes]
      .some(value => String(value ?? '').toLowerCase().includes(q)))
  const current = Math.min(page, Math.max(1, Math.ceil(matches.length / 25)))
  const stops = matches.slice((current - 1) * 25, current * 25)
  return <>
    <div className="filterbar">
      <SearchBox placeholder="Search draft stops…" value={search} onChange={value => { setSearch(value); setPage(1) }} />
      <Button aria-pressed={full} onClick={() => setFull(!full)}>{full ? 'Hide additional fields' : 'Show full draft fields'}</Button>
    </div>
    <p className="thresholds">Search filters this list only. Route numbers follow each technician across the selected months.</p>
    <Grid id="store_id" rows={stops.map(row => ({ ...row,
      routeOrder:<Button variant={highlight === row.store_id ? 'primary' : 'secondary'} aria-pressed={highlight === row.store_id}
        aria-label={'Highlight store ' + row.store_number} onClick={() => select(row.store_id)}>{row.routeOrder}</Button>,
      schedule_date: row.schedule_date?.slice(0, 10),
      month_start: row.month_start?.slice(0, 10), miles_from_previous_stop: row.miles_from_previous_stop?.toFixed(1),
    }))} columns={{ technician: 'Technician', routeOrder: 'Route stop', sequence_number: 'Monthly stop',
      store_number: 'Store', month: 'Month', ...(!monthly && { schedule_date: 'Date' }), address: 'Address', city: 'City', state: 'State',
      distance_from_home: 'Miles from home', miles_from_previous_stop: 'Miles from previous stop',
      estimated_drive_time: 'Estimated drive time', status: 'Status', notes: 'Notes',
      ...(full ? { route_direction: 'Route method', work_type: 'Service', zip: 'ZIP', latitude: 'Latitude',
        longitude: 'Longitude', home_latitude: 'Home latitude', home_longitude: 'Home longitude',
        ...(!monthly && { month_start: 'Month start' }), employee_id: 'Employee ID', store_id: 'Store ID' } : {}) }} />
    <Pager page={current} setPage={setPage} total={matches.length} allowJump />
  </>
}
