import {Breakdown,Insight,Measures,Tokens,count,percent,jumpTo} from './Analytics'
import OrderSummary,{OrderScope} from './OrderSummary'
import {usePageState} from './everyday'
import {storeTypes,typeCodes} from './storeTypes'
import {useBetHomes} from './BetHomes'
import BetDestination from './BetDestination'
import {metrics as metricTopics} from './contextTopics'
import {SectionHint} from './ContextHelp'
import EquipmentChanges from './EquipmentChanges'
import { scheduleReports } from './ScheduleExports'
import {ToolPage, ToolAction} from './ToolExports'
import { createPortal } from 'react-dom'
import {SectionActions, SectionCenter, SectionPage, ViewActions, exportFilters} from './SectionExports'
import { useDraftGuard } from './draftGuard'
import { useEnabled } from './availability'
import { assignmentLayer } from './assignmentLayer'
import AssignmentLegend from './AssignmentLegend'
import React, { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { ClipboardList, Download } from 'lucide-react'
import { Grid, Pager } from './RecordTable'
import { api, post, useResource, Pending } from './live'
import { Button, Panel, Progress, SavedNotice, SearchBox, Select, Stat } from './ui'

export { Grid, Pager }

const workOrderDetailColumns = {
  work_order_id: 'Work order', record_number: 'Record number', store_number: 'Store', pm_technician: 'PM technician',
  original_status: 'Source status', normalized_status: 'Status', priority: 'Priority', work_type: 'Source work type',
  work_type_group: 'Work type', category: 'Category', subcategory: 'Subcategory', line_of_service: 'Line of service',
  short_description: 'Description', duration_display: 'Duration', duration_status: 'Duration status', closed_by: 'Closed by',
  created_at_source: 'Created',
}

export function useReportOrder(setPage) {
  const [order, setOrder] = useState('')
  return { order, onOrder: value => { setOrder(value); setPage(1) } }
}

function useSearch(initial='') {
  const [text, setText] = useState(initial)
  const [search, setSearch] = useState(initial)
  useEffect(() => {
    const timer = setTimeout(() => setSearch(text), 250)
    return () => clearTimeout(timer)
  }, [text])
  return [text, setText, search]
}

const GeographicMap = lazy(() => import('./GeographicMap'))
const BetMapCompletion = lazy(() => import('./BetServices').then(module => ({default:module.Completion})))
const EquipmentTrend = lazy(() => import('./EquipmentTrend'))
const FinalEquipmentReview = lazy(() => import('./FinalEquipmentReview'))
const RemainingWork = lazy(() => import('./RemainingWork'))
const PmtSavedMap = lazy(() => import('./PmtSavedMap'))
const TerritoryRebalance = lazy(() => import('./TerritoryRebalance'))
const TerritoryScenarios = lazy(()=>import('./TerritoryScenarios'))
const serviceLabels = { pmt: 'PMT', bet: 'Brand Enhancement', calibration: 'Calibration' }

function exportSelection(rows, service) {
  const csvValue = raw => {
    let value = String(raw ?? '')
    if (/^[\s]*[=+@-]/.test(value)) value = "'" + value
    return '"' + value.replaceAll('"', '""') + '"'
  }
  const csv = [['Store', 'Name', 'Address', 'City', 'State', serviceLabels[service]],
    ...rows.map(row => [row.store_number, row.store_name, row.address, row.city, row.state, (row[service] ?? row[service + "_team"])])]
    .map(row => row.map(csvValue).join(',')).join('\r\n')
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = 'selected-stores-' + service + '.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function MapDownload({ children, ...options }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function save() {
    setBusy(true)
    setError('')
    try {
      const { downloadMap } = await import('./assignmentMapExport')
      downloadMap(options)
    } catch {
      setError('Unable to prepare this map. Check the connection and try again.')
    } finally { setBusy(false) }
  }
  return <><Button icon={Download} disabled={busy || options.disabled || !options.stores.length} onClick={save}>
    {busy ? 'Preparing map…' : children}
  </Button>{error && <span role="alert">{error}</span>}</>
}

function AssignmentSummary({ path, service, onExpired }) {
  const [page, setPage] = useState(1)
  const [missing, setMissing] = useState(false)
  const [query, setQuery] = useState('')
  const [rank, setRank] = useState(1)
  const { data, error } = useResource(path, onExpired)
  const gaps = useResource(missing ? path + '&page=' + page : null, onExpired)
  if (!data) return <Pending error={error} />
  const team = service === 'bet'
  const coverage = data.coverage.filter(row => row['Assigned To'].toLowerCase().includes(query.trim().toLowerCase()))
  const columns = Object.fromEntries(Object.keys(coverage[0] || {}).map(name => [name, name]))
  return <Panel action={<ToolAction name="summary"/>} title={serviceLabels[service] + ' assignment summary'}
    subtitle={team ? 'Team counts cover field-service stores. ' + (data.active - data.standard) + ' stores outside field service.' :
      'Assignment counts include all active stores. Technician workloads cover field-service stores, including technicians retaining assignments.'}>
    <div className="stats">
      {[[team ? 'Field-service stores' : 'Active stores', data.total, 'blue'], ['Assigned', data.assigned, 'mint'],
        ['Unassigned', data.unassigned, 'orange'], [team ? 'Teams' : 'Technicians', data.population, 'teal']].map(([label, value, tone]) =>
        <Stat key={label} label={label} value={value} icon={ClipboardList} tone={tone} />)}
    </div>
    <div className="import-counts">
      <span><b>{data.average ?? '—'}</b>Average stores</span>
      {['largest', 'smallest'].map(size => <span key={size}><b>{data[size]?.[1] ?? '—'}</b>
        {size === 'largest' ? 'Most' : 'Fewest'} stores · {data[size]?.[0] || 'Unavailable'}</span>)}
      {!team && <><span><b>{data.missing_address}</b>Missing home address</span><span><b>{data.missing_home}</b>Missing home coordinates</span></>}
      <span><b>{data.missing}</b>Missing store coordinates</span>
    </div>
    {!!data.missing && <details onToggle={event => setMissing(event.currentTarget.open)}>
      <summary>Stores missing coordinates</summary><ToolAction name="missing"/>
      {!gaps.data ? <Pending error={gaps.error} /> : <Grid rows={gaps.data} columns={{ store_number: 'Store', address: 'Address',
        city: 'City', state: 'State', zip: 'ZIP', owner: team ? 'Team' : 'Technician' }} />}
      <Pager page={page} setPage={setPage} total={data.missing} allowJump />
    </details>}
    {data.locations && <details><summary>Technician location review</summary><ToolAction name="locations"/>
      <Grid rows={data.locations} columns={{ technician: 'Name', assigned_stores: 'Stores', home_address: 'Home address',
        home_city: 'Home city', home_state: 'Home state', base_city: 'Base city', base_state: 'Base state',
        home_latitude: 'Latitude', home_longitude: 'Longitude' }} />
    </details>}
    <h3>Geographic coverage ranking</h3><ToolAction name="coverage" params={{q:query}}/>
    <p>Estimated area uses the north–south and east–west spread of mapped stores. Drive time risk reflects territory size. Actual travel times vary.</p>
    <SearchBox placeholder="Find a coverage area…" value={query} onChange={value => { setQuery(value); setRank(1) }} />
    {coverage.length ? <Grid columns={columns} rows={coverage.slice((rank - 1) * 25, rank * 25).map(row => {
      const risk = row['Drive Time Risk']
      return { ...row, 'Drive Time Risk': <span className={'badge ' + (risk === 'High' ? 'red' : risk === 'Medium' ? 'orange' : 'mint')}>{risk}</span> }
    })} /> : <p>No matching assignments with coordinates.</p>}
    {coverage.length > 25 && <Pager page={rank} setPage={setRank} total={coverage.length} allowJump />}
  </Panel>
}


function UnassignedStores({ path, service, onExpired }) {
  const [page, setPage] = useState(1)
  const { data, error } = useResource(path + '&preview=' + page, onExpired)
  if (!data) return <Pending error={error} />
  return <Panel action={<ToolAction name="unassigned"/>} title={data.total + ' unassigned ' + serviceLabels[service] + ' stores'}
    subtitle={service === 'bet' ? 'No assigned Brand Enhancement team.' : 'No assigned technician. A store may still have a team.'}>
    <Grid columns={Object.fromEntries(data.columns.map(column => [column, column]))} rows={data.rows} />
    <Pager page={page} total={data.total} setPage={setPage} allowJump />
  </Panel>
}

const ManagedMap = lazy(() => import('./ManagedMap'))
const CalibrationSplit = lazy(() => import('./CalibrationSplit'))
const TeamAutoAssign = lazy(() => import('./TeamAutoAssign'))
const TeamDrawing = lazy(() => import('./TeamDrawing'))
const BrandAreas = lazy(() => import('./BrandAreas'))
const TechnicianReplacement = lazy(() => import('./TechnicianReplacement'))
const MapTechnicians = lazy(() => import('./MapTechnicians'))

export function WorkspaceMap({ role, ...props }) {
  const [managed, setManaged] = useState(props.initialLayer === 'managed' && ['Manager', 'Admin'].includes(role))
  if (!['Manager', 'Admin'].includes(role)) return <AssignmentEditor {...props} />
  return <>
    <div className="filterbar" role="group" aria-label="Map scope">
      <Button aria-pressed={!managed} onClick={() => setManaged(false)}>Workspace map</Button>
      <Button aria-pressed={managed} onClick={() => setManaged(true)}>Managed areas</Button>
    </div>
    {managed && <Suspense fallback={<Pending />}><ManagedMap workspace={props.workspace} onExpired={props.onExpired} /></Suspense>}
    <div style={{ display: managed ? 'none' : 'contents' }}><AssignmentEditor {...props} managed={managed} /></div>
  </>
}

const overviewTeam = row => row.pmt_team || row.bet_team || row.calibration_team
const overviewColor = row => overviewTeam(row) ? '#2563eb' : '#f97316'

function OverviewList({ workspace, path, stores, details, onExpired, revision, refresh, close }) {
  const [input,setInput,query] = useSearch()
  const [category,setCategory] = useState('all')
  const [page,setPage] = useState(1)
  const [selected,setSelected] = useState(null)
  const [notice,setNotice] = useState('')
  const {data,error,pending} = useResource(path + '?' + new URLSearchParams({overview:category,q:query,page,revision}), onExpired, true)
  const filter = value => { setCategory(value); setPage(1); setSelected(null); setNotice('') }
  const shown = React.useMemo(() => stores.filter(row => category !== 'missing' &&
    (category !== 'outside' || row.service_type.trim() !== 'Standard') &&
    [row.store_number,row.store_name,row.address,row.city,row.state,row.zip].filter(v=>v!=null).join(' ').toLowerCase().includes(query.trim().toLowerCase())),
    [stores,category,query])
  const edit = row => { setSelected(row); setNotice('') }
  const selectMarker = React.useCallback(id => {
    setSelected(current => current?.id === id ? null : shown.find(row=>row.id===id))
    setNotice('')
  }, [shown])
  const selection = React.useMemo(()=>selected?[selected.id]:[],[selected])
  const changePage = value => { setPage(value); setSelected(null) }
  const table = {store_number:'Store',service_type:'Service type',address:'Address',city:'City',state:'State',zip:'ZIP',
    pmtOwner:'PMT',betOwner:'BET',calOwner:'Calibration',location:'Map status'}
  return <ToolPage group="maps" workspace={workspace} filters={{category,q:query}} names={['overview']}>
  <Panel title="All stores overview" subtitle="Totals cover the entire active workspace. Search and list filters apply below."
    action={<><ToolAction name="overview" disabled={input!==query}/><Button onClick={close}>Return to assignment layers</Button></>}>
    {data && <div className="import-counts">{[['Active stores',data.active],['Field service',data.serviced],
      ['Not serviced',data.active-data.serviced],['PMT technician assigned',data.pmt],['BET team assigned',data.bet],
      ['Calibration team assigned',data.calibration],['Missing coordinates',data.missing]].map(([label,n])=>
        <span key={label}><b>{n.toLocaleString()}</b>{label}</span>)}</div>}
    <div className="filterbar">
      <Select label="Overview list" value={category} onChange={filter} options={[
        {value:'all',label:'All active stores'},{value:'outside',label:'Not serviced'},{value:'missing',label:'Missing coordinates'}]} />
      <SearchBox placeholder="Search all active stores…" value={input} onChange={v=>{setInput(v); filter(category)}} />
      <Button onClick={()=>{setInput('');filter('all')}}>Reset overview</Button>
      <a className="button" href={'/api/'+path+'/export?layer=all&scope=all'}>All store assignments · Excel</a>
      <MapDownload stores={shown} title="All stores overview" filename="all_stores_overview_map.html"
        disabled={input!==query} details={details} color={overviewColor} label={row=>overviewTeam(row)?'Team assigned':'No team'}>Export overview map</MapDownload>
    </div>
    {notice && <p role="status">{notice}</p>}
    {selected && <><Button onClick={()=>setSelected(null)}>Close store review</Button>
      {selected.service_type.trim()==='Standard' ?
        <AssignmentReview key={selected.id} path={path} rows={[selected]} overview onExpired={onExpired}
          onSave={()=>{setNotice('Saved assignments for store '+selected.store_number+'.');setSelected(null);refresh()}} />
        : <p>Store {selected.store_number} is outside field service. Its assignments are read-only.</p>}</>}
    {category!=='missing' && shown.length>0 && input===query && <Suspense fallback={<Pending />}>
      <GeographicMap warehouses title="All stores overview map" stores={shown} clusterStores={shown.length>=500}
        describe={details} colorFor={overviewColor} fitKey={JSON.stringify([category,query])}
        selected={selection} onStore={selectMarker} />
      <p>Blue · Team assigned in at least one service. Orange · No team assignment. Stores without coordinates appear only in the list.</p>
    </Suspense>}
    {!data || pending || error || input!==query ? <Pending error={error}/> : <>
      <p>{data.total} matching {data.total===1?'store':'stores'}</p>
      <Grid id="id" columns={table} rows={data.rows.map(row=>({...row,pmtOwner:row.pmt||row.pmt_team||'Unassigned',
        betOwner:row.bet_team||row.bet||'Unassigned',calOwner:row.calibration||row.calibration_team||'Unassigned',
        location:row.missing?'Missing coordinates':'Mapped'}))}
        action={row=><Button onClick={()=>edit(row)}>Review store {row.store_number}</Button>} />
      <Pager page={page} setPage={changePage} total={data.total} allowJump />
    </>}
  </Panel></ToolPage>
}

function AssignmentEditor({ workspace, navigate, onExpired, initialLayer, showCoverage, rememberView, managed }) {
  const [revision, setRevision] = useState(0)
  const path = 'workspaces/' + workspace + '/map'
  const { data, error, pending } = useResource(path + '?rev=' + revision, onExpired, true)
  const [editor, setEditor] = useState(null)
  const [showRebalance, setShowRebalance] = useState(false)
  const [showRefresh, setShowRefresh] = useState(false)
  const [showSplit, setShowSplit] = useState(false)
  const [showAuto, setShowAuto] = useState(false)
  const [teamDrawing,setTeamDrawing] = useState(false)
  const [drawingNotice,setDrawingNotice] = useState('')
  const [showReplacement, setShowReplacement] = useState(false)
  const [rosters, setRosters] = useState({})
  // The live map slot unmounts during overview and scenario review. Keep the
  // edit forms in a stable host while that slot is detached.
  const [rosterHost] = useState(() => document.createElement('div'))
  const attachRoster = React.useCallback(slot => {
    if (slot) slot.appendChild(rosterHost)
    else rosterHost.remove()
  }, [rosterHost])
  const [hideUnassigned, setHideUnassigned] = useState(false)
  const mapStart = useRef(null)
  const [showHistory, setShowHistory] = useState(false)
  const [showUnassigned, setShowUnassigned] = useState(false)
  const [showSummary, setShowSummary] = useState(showCoverage)
  const [showBases, setShowBases] = useState(false)
  const [showTypes,setShowTypes] = useState(false)
  const [requiredTypes,setRequiredTypes] = useState([])
  const codeFor = showTypes ? row=>row.store_types?.map(type=>typeCodes[type]).join('') : undefined
  const [groupMarkers, setGroupMarkers] = useState(true)
  const [overview,setOverview] = useState(initialLayer === 'overview')
  const [service, setService] = useState(Object.hasOwn(serviceLabels,initialLayer) ? initialLayer : 'pmt')
  const [includeUnassigned,setIncludeUnassigned] = useState(false)
  const [showCompletion,setShowCompletion] = useState(false)
  const [completionNotice,setCompletionNotice] = useState('')
  const [serviceYear,setServiceYear] = useState('')
  const [display,setDisplay] = useState('Overall Completion')
  const betBase = 'workspaces/' + workspace + '/bet-services'
  const allowCompletion = useEnabled()('Brand Enhancement')
  const enabled = allowCompletion && !managed && !overview && service === 'bet' && showCompletion
  const completion = useResource(enabled ? betBase+'?'+new URLSearchParams({
    view:'territories',revision,...(serviceYear && {year:serviceYear})
  }) : null,onExpired)
  const statuses = React.useMemo(()=>new Map(completion.data?.stores.map(store=>[store.id,store])),[completion.data])
  useEffect(() => { rememberView?.(managed ? 'managed' : overview ? 'overview' : service) }, [managed, service, overview, rememberView])
  const [employee, setEmployee] = useState('')
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState([])
  useEffect(() => { if (selected.length) setDrawingNotice('') }, [selected])
  const basesEnabled = showBases && service !== 'bet'
  const betHomes = useBetHomes(workspace, revision, onExpired, service === 'bet' && !managed && !overview, employee)
  const baseResult = useResource(basesEnabled ? path + '?bases=' + service + '&rev=' + revision : null, onExpired)
  if (!data) return <><h1>Areas & Maps</h1><Pending error={error} /></>
  const bases = basesEnabled ? baseResult.data || [] : []
  const {technicians, areas:layerAreas, owner, color, technicianColor} = assignmentLayer(data, service, serviceLabels[service])
  const search = query.trim().toLowerCase()
  const unassigned = row => row.eligible && !owner(row)
  const visible = data.stores.filter(row => {
    if (showTypes && !requiredTypes.every(type=>row.store_types?.includes(type))) return false
    const matchesEmployee = !employee ? !hideUnassigned || !unassigned(row)
      : employee === 'unassigned' ? unassigned(row) : owner(row) === employee
    if (search) return [row.store_number, row.store_name, row.address, row.city, row.state, row.zip]
      .some(value => String(value ?? '').toLowerCase().includes(search))
    return matchesEmployee || (employee && employee !== 'unassigned' && includeUnassigned && unassigned(row))
  })
  const areas = layerAreas.filter(area => !employee || search ||
    (employee === 'unassigned' ? !area.owner : area.owner === employee))
  const visibleOwners = new Set([...visible.map(owner), ...areas.map(area => area.owner)])
  const targetFor = row => !row.eligible || !owner(row)
  const clusters = visible.length >= 500 && groupMarkers
  const legend = <AssignmentLegend service={serviceLabels[service]} teams={service==='bet'}
    technicians={technicians.filter(tech=>visibleOwners.has(tech.value))} areas={areas} technicianColor={technicianColor}
    employee={employee} setEmployee={setEmployee} types={showTypes} drawing={teamDrawing}
    clusters={!teamDrawing && clusters} completion={!teamDrawing && completion.data && display}/>
  const selectedIds = new Set(selected)
  const selectedStores = data.stores.filter(row => selectedIds.has(row.id))
  const eligibleSelection = selectedStores.filter(row=>row.eligible)
  const refresh = () => setRevision(value => value + 1)
  const toggleStore = id => setSelected(ids => ids.includes(id) ? ids.filter(value => value !== id) : [...ids, id])
  const assignmentExport = (layer, scope, recipient = '') => '/api/' + path + '/export?' +
    new URLSearchParams({ layer, scope, recipient })
  const teamSelected = employee.startsWith('team:')
  const recipient = teamSelected ? employee.slice(5) : (/^\d+$/.test(employee) ? employee : '')
  const recipientScope = service === 'bet' ? (teamSelected ? 'recipient' : 'employee') :
    (teamSelected ? 'team' : 'recipient')
  const shownBases = bases.filter(base => !employee || String(base.id) === employee)
  const haloFor = row => statuses.get(row.id)?.rings[display]
  const completionDetails = row => {
    const store = statuses.get(row.id)
    if (!store) return []
    return Object.entries(completion.data.services).map(([key,label])=>label+' · '+completion.data.year+' · '+
      (store[key+'_complete'] ? 'Completed '+(store[key+'_date']||'')+' · '+store[key+'_credited_to']
        : store[key+'_applicable'] ? 'Still needed' : 'Not applicable'))
  }
  const details = row => [row.store_name, row.address, [row.city, row.state, row.zip].filter(Boolean).join(' '),
    row.store_types?.length && 'Store types · '+row.store_types.join(', '),
    'Service type · ' + row.service_type + (row.service_type === 'CODO' ? ' · CODO store' : ''),
    serviceLabels[service] + (row.eligible ? ' · Eligible' : ' · Excluded from field service'),
    'Assigned territory · ' + (areas.filter(area => area.owner && area.owner === owner(row)).map(a => a.area_name).join(', ') || 'No linked boundary'),
    ...completionDetails(row),
    ...Object.entries(serviceLabels).map(([key, name]) => {
      const person = row[key]
      const team = row[key + '_team']
      const same = key !== 'bet' && row[key + '_id'] && row[key + '_team_id'] && person && team &&
        person.trim().toLowerCase() === team.trim().toLowerCase()
      const names = same ? [person + ' (technician and team)'] : [person, team].filter(Boolean)
      return name + ' · ' + (names.join(' · ') || 'Unassigned')
    })]
  const rosterOpen = !!rosters[service]
  const toggleRoster = () => setRosters(previous => ({...previous, [service]: !previous[service]}))
  // Keep opened profiles mounted, scoped to their original layer and workspace.
  const rosterPanels = createPortal(<div hidden={!rosterOpen}>
    {Object.keys(rosters).map(layer => <div key={layer} hidden={service !== layer}>
      <Suspense fallback={<Pending />}>
        {layer === 'bet' ? <BrandAreas path={path} revision={revision} onExpired={onExpired} colors={data.betColors}
          onSaved={() => { setEmployee(''); setSelected([]); setEditor(null); setShowAuto(false); refresh() }}
          view={row => { setEmployee('team:' + row.id); setQuery(''); setSelected([]); mapStart.current.scrollIntoView() }}
          edit={id => setEditor(data.areas.find(area => area.id === id))} /> :
        <MapTechnicians workspace={workspace} layer={layer} group={serviceLabels[layer]} revision={revision}
          onExpired={onExpired} onSaved={() => { setShowRebalance(false); setShowReplacement(false); refresh() }}
          view={id => { setEmployee(String(id)); setQuery(''); mapStart.current.scrollIntoView() }} />}
      </Suspense>
    </div>)}
  </div>, rosterHost)
  if (overview) return <>{rosterPanels}<OverviewList workspace={workspace} path={path} stores={data.stores} revision={revision} refresh={refresh}
    onExpired={onExpired} details={details} close={()=>setOverview(false)} /></>
  return <>{rosterPanels}<h1 ref={mapStart}>Areas &amp; Assignments</h1>
    <p>Select stores, choose a technician or team, then review and confirm the service assignment. Store ownership stays with the workspace.</p>
    <Button destination="Stores" onClick={()=>navigate('Stores','',{view:'ownership'})}>ASM Ownership</Button>
  <Suspense fallback={<Pending/>}><TerritoryScenarios key={path} openPage={navigate} path={path} live={data} onExpired={onExpired} refresh={refresh}
    initialLayer={service} locked={Boolean(editor)||teamDrawing}>
  <ToolPage group="maps" workspace={workspace} filters={{service,q:query,employee,hideUnassigned,includeUnassigned,requiredTypes}}
    names={['mapped','layer','unassigned','summary','coverage','missing','audit','consolidated','detailed',...(service==='bet'?[]:['locations'])]}>
  <Panel title="Workspace territory map"
    subtitle={visible.length.toLocaleString() + (visible.length===1 ? ' store' : ' stores') + ' with coordinates'}
    action={<><ToolAction name="mapped"/><SearchBox value={query} onChange={setQuery} placeholder="Search store or address…" /></>}>
    <div className="filterbar">
      <Button disabled={Boolean(editor)} onClick={()=>setOverview(true)}>All stores overview</Button>
      <Select label="Assignment layer" value={service} disabled={Boolean(editor)} onChange={value => {
        setIncludeUnassigned(false)
        setService(value); setEmployee(''); setShowBases(false); setHideUnassigned(false); setSelected([]); setDrawingNotice('')
      }}
        options={Object.entries(serviceLabels).map(([value, label]) => ({ value, label }))} />
      <Select label={service==='bet'?'Filter by BET team':'Technician'} value={employee} onChange={setEmployee}
        options={[{ value: '', label: service === 'bet' ? 'All teams' : 'All technicians' }, { value: 'unassigned', label: 'Unassigned stores' }, ...technicians]} />
      <Button onClick={() => { setEmployee(''); setQuery(''); setSelected([]); setRequiredTypes([]); setHideUnassigned(false); setIncludeUnassigned(false) }}>Clear filters and selection</Button>
      {employee && employee !== 'unassigned' && <label className="checkbox-row"><input type="checkbox" checked={includeUnassigned}
        onChange={event=>setIncludeUnassigned(event.target.checked)} /> Include unassigned stores</label>}
      {!employee && <label className="checkbox-row"><input type="checkbox" checked={!hideUnassigned}
        onChange={event => setHideUnassigned(!event.target.checked)} /> Show unassigned stores</label>}
      {service === 'bet' ? betHomes.control : <label className="checkbox-row"><input type="checkbox" checked={showBases}
        onChange={event => setShowBases(event.target.checked)} /> Show technician home bases and include in map downloads</label>}
      {allowCompletion && service==='bet' && <label className="checkbox-row"><input type="checkbox" checked={showCompletion}
        onChange={event=>{setShowCompletion(event.target.checked);setCompletionNotice('')}} /> Show BET service completion halos</label>}
      <label className="checkbox-row"><input type="checkbox" checked={showTypes} onChange={e=>{
        setShowTypes(e.target.checked);setRequiredTypes([]);setSelected([])
      }}/> Show store types</label>
      <MapDownload codeFor={codeFor} title={serviceLabels[service] + ' assignments' + (completion.data ? ' · '+completion.data.year+' · '+display : '')}
        filename={service + '_assignment_map.html'} haloFor={haloFor}
        stores={visible} areas={areas} bases={shownBases} color={color} selected={selected} details={details}
        targetFor={row=>!row.eligible||!owner(row)}
        disabled={(basesEnabled && !baseResult.data) || completion.pending} label={row => !row.eligible ? 'Excluded' : technicians.find(t=>t.value===owner(row))?.label || 'Unassigned'}>
        Download visible map
      </MapDownload>
    </div>
    {showTypes && <div className="filterbar">
      <strong>Match all checked types</strong>
      {storeTypes.map(type=><label key={type} className="checkbox-row">
        <input type="checkbox" checked={requiredTypes.includes(type)} onChange={e=>{
          setRequiredTypes(e.target.checked?[...requiredTypes,type]:requiredTypes.filter(v=>v!==type));setSelected([])
        }}/> {typeCodes[type]} · {type}
      </label>)}
      <span>Leave all unchecked to see every type. Plain markers have no types. Zoom in to separate groups.</span>
    </div>}
    {enabled && <div className="filterbar">
      <form className="filterbar" key={serviceYear || completion.data?.year} onSubmit={event=>{
        event.preventDefault();setCompletionNotice('');setServiceYear(new FormData(event.currentTarget).get('year'))
      }}>
        <label className="select-control">BET service year<input type="number" min="2000" max="2200" name="year" required
          defaultValue={serviceYear||completion.data?.year} /></label>
        <Button type="submit">Load service year</Button>
      </form>
      {completion.data ? <>
        <Select label="BET completion display" value={display} onChange={setDisplay}
          options={['Overall Completion',...Object.values(completion.data.services)]} />
        <span>{display==='Overall Completion'?'Yellow ring · one complete. Green ring · both complete.':'Green ring · '+display+' complete.'}</span>
        <span>Select one store to log or correct service.</span>
      </> : <Pending error={completion.error && 'BET service status unavailable. You can still use the assignment map.'}/>}
    </div>}
    {search && (employee || hideUnassigned) && <p role="status">{showTypes && requiredTypes.length?'Searching within selected store types.':'Searching all mapped stores.'} Clear search to restore assignment filters.</p>}
    {basesEnabled && (!baseResult.data ? <Pending error={baseResult.error} /> :
      <p className="thresholds">{shownBases.length} mapped bases in this view. Map downloads with bases contain private location information.</p>)}
    {error && <p role="alert">{error}</p>}
    {visible.length >= 500 && <label className="checkbox-row"><input type="checkbox" checked={groupMarkers}
      onChange={e => setGroupMarkers(e.target.checked)} /> Group nearby stores when zoomed out. Orange rings mark groups with selections.</label>}
    {service==='bet' && !teamDrawing && <p>To change store assignments, select stores and choose <b>Assign BET</b> below the map. To save a boundary too, choose <b>Draw a team assignment</b>.</p>}
    <Button aria-expanded={teamDrawing} disabled={Boolean(editor)} onClick={()=>{
      setDrawingNotice('');setSelected([]);setTeamDrawing(!teamDrawing)
    }}>{teamDrawing?'Close team drawing':'Draw a team assignment'}</Button>
    <Suspense fallback={<Pending />}>{teamDrawing?<TeamDrawing
      key={JSON.stringify([service,employee,search,hideUnassigned,includeUnassigned,revision,requiredTypes])}
      path={path} layer={service} stores={visible} areas={areas.filter(a=>a.area_type===serviceLabels[service])}
      colorFor={color} targetFor={targetFor} codeFor={codeFor} legend={legend} describe={details} onExpired={onExpired}
      onSaved={message=>{setDrawingNotice(message);setTeamDrawing(false);setEmployee('');refresh()}}/>
    :<GeographicMap warehouses autoSelect codeFor={codeFor} title="Workspace store and territory map"
      clusterStores={clusters} legend={legend}
      areas={areas} stores={visible} focusStores={Boolean(search)}
      fitKey={JSON.stringify([service, employee, search, hideUnassigned,includeUnassigned,requiredTypes])} selected={selected} onSelection={setSelected} onStore={toggleStore}
      targetFor={targetFor} colorFor={color} haloFor={haloFor} describe={details}
      bases={service === 'bet' ? betHomes.homes : shownBases} fitBases={service === 'bet'}
      selectionCount={selectedStores.length} selectionAction={eligibleSelection.length ? (service==='bet'?'Assign BET':'Assign stores') : null}>
      {selectedStores.length > 0 && <>
        {eligibleSelection.length !== selectedStores.length && <p role="status">{eligibleSelection.length} eligible · {selectedStores.length-eligibleSelection.length} excluded from field service. Only eligible stores can change.</p>}
        {eligibleSelection.length > 0 && <AssignmentReview key={service + ':' + selected.join(',') + ':' + revision}
          path={path} service={service} rows={eligibleSelection} onExpired={onExpired} onSave={count=>{
            setDrawingNotice('Saved '+count+' assignment '+(count===1?'change.':'changes.'));setSelected([]);refresh()
          }}/>}
        <div className="map-selection">
          <Button icon={Download} onClick={() => exportSelection(selectedStores, service)}>Export selected stores</Button>
          <Button onClick={() => setSelected([])}>Clear selection</Button>
        </div>
      </>}
    </GeographicMap>}</Suspense>
    {drawingNotice && !selectedStores.length && <SavedNotice attention={!!error}>
      <strong>{drawingNotice}</strong>
      {!error && pending && ' Updating map…'}
      {error && <> The map still shows earlier assignments. <Button onClick={refresh}>Refresh map</Button></>}
    </SavedNotice>}
    <div className="map-selection">
      <Button aria-expanded={showSummary} onClick={() => setShowSummary(value => !value)}>
        {showSummary ? 'Hide assignment summary' : 'Assignment summary and coverage'}
      </Button>
      <Button disabled={!visible.length} onClick={() => setSelected(visible.map(row => row.id))}>Select visible stores</Button>
    </div>
  </Panel>
  {enabled && completionNotice && <p role="status">{completionNotice}</p>}
  {completion.data && selectedStores.length===1 && statuses.has(selectedStores[0].id) &&
    <Suspense fallback={<Pending />}><BetMapCompletion key={selectedStores[0].id+':'+completion.data.year}
      data={completion.data} base={betBase} selectedStore={selectedStores[0].id} onExpired={onExpired}
      onSaved={message=>{setCompletionNotice('Store '+selectedStores[0].store_number+' · '+message);refresh()}} /></Suspense>}
  {showSummary && <AssignmentSummary key={service + ':' + revision} service={service}
    path={path + '?summary=' + service + '&rev=' + revision} onExpired={onExpired} />}
  <details className="extra-tools" open={rosterOpen || !!editor || showHistory || showRebalance || showAuto}>
    <summary>Advanced territory tools · boundaries, teams, history and workbooks<SectionHint title="Advanced territory tools"/></summary>
    <div className="map-selection">
      <Button disabled={Boolean(editor)||teamDrawing} onClick={() => setEditor({area_type:serviceLabels[service]})}>New territory</Button>
      {editor && <small>Save or close the territory editor before changing layers.</small>}
      {service === 'bet' && <Button aria-expanded={rosterOpen} onClick={toggleRoster}>
        {rosterOpen ? 'Close team areas' : 'Manage team areas'}
      </Button>}
      <Select label="Edit saved territory" disabled={Boolean(editor)||teamDrawing} value={editor?.id ? String(editor.id) : ''}
        options={[{ label: 'Choose territory', value: '' }, ...layerAreas.map(area => ({ label: area.area_name + ' · ' + area.area_type, value: String(area.id) }))]}
        onChange={value => setEditor(data.areas.find(area => String(area.id) === value) ?? null)} />
      {service !== 'bet' && <Button onClick={() => setShowRebalance(value => !value)}>Suggest territory rebalance</Button>}
      {service !== 'bet' && <Button aria-expanded={rosterOpen} onClick={toggleRoster}>
        {rosterOpen ? 'Close technician list' : 'Technician assignments'}
      </Button>}
      {service !== 'bet' && <Button aria-expanded={showReplacement} onClick={() => setShowReplacement(value => !value)}>
        {showReplacement ? 'Close technician changes' : 'Deactivate or replace technician'}
      </Button>}
      {service === 'calibration' && <Button aria-expanded={showSplit} onClick={() => setShowSplit(value => !value)}>
        {showSplit ? 'Close Calibration split' : 'Split Calibration areas'}
      </Button>}
      {service !== 'bet' && <Button aria-expanded={showRefresh} onClick={() => setShowRefresh(value => !value)}>
        {showRefresh ? 'Close area refresh' : 'Refresh ' + serviceLabels[service] + ' map areas'}
      </Button>}
      <Button aria-expanded={showHistory} onClick={() => setShowHistory(value => !value)}>Territory and assignment history</Button>
      <Button aria-expanded={showAuto} onClick={() => setShowAuto(value => !value)}>
        {showAuto ? 'Close bulk auto assignment' : 'Bulk auto assignment'}
      </Button>
    </div>
  <div ref={attachRoster} hidden={!rosterOpen} />
  {showReplacement && service !== 'bet' && <Suspense fallback={<Pending />}>
    <TechnicianReplacement key={service} layer={service} group={serviceLabels[service]} path={path}
      onExpired={onExpired} onSaved={() => {
        setEmployee(''); setSelected([]); setEditor(null); setShowRebalance(false); refresh()
      }} />
  </Suspense>}
  {showAuto && <Suspense fallback={<Pending />}>
    <TeamAutoAssign key={service} path={path} layer={service} group={serviceLabels[service]} onExpired={onExpired}
      onSaved={() => { setEditor(null); setSelected([]); setEmployee(''); refresh() }} />
  </Suspense>}
  {showSplit && service === 'calibration' && <Suspense fallback={<Pending />}>
    <CalibrationSplit path={path} onExpired={onExpired} onSaved={() => {
      setEditor(null); setSelected([]); setEmployee(''); refresh()
    }} />
  </Suspense>}
  {showRefresh && service !== 'bet' && <AreaRefresh key={service} path={path} layer={service}
    onSaved={() => { setEditor(null); setEmployee(''); refresh() }} onExpired={onExpired} />}
  <Panel action={<ToolAction name="layer"/>} title="Assignment workbooks" subtitle="Assignment lists include active stores without coordinates. Geographic coverage uses mapped stores.">
    <div className="download-row">
      <a className="button" href={assignmentExport('all', 'all')}><Download size={16} /> All assignment layers</a>
      <a className="button" href={assignmentExport(service, 'all')}><Download size={16} /> {serviceLabels[service]} assignments</a>
      <a className="button" href={assignmentExport(service, 'unassigned')}><Download size={16} /> Unassigned stores</a>
      <Button aria-expanded={showUnassigned} onClick={() => setShowUnassigned(value => !value)}>
        {showUnassigned ? 'Hide unassigned report' : 'Preview unassigned stores'}
      </Button>
      <a className="button" href={assignmentExport(service, 'coverage')}><Download size={16} /> Geographic coverage</a>
      {recipient && <a className="button" href={assignmentExport(service, recipientScope, recipient)}><Download size={16} /> Selected technician or team</a>}
    </div>
  </Panel>
  {showUnassigned && <UnassignedStores key={service + ':' + revision}
    path={path + '/export?scope=unassigned&layer=' + service + '&rev=' + revision} service={service} onExpired={onExpired} />}
  {showRebalance && service !== 'bet' && <Suspense fallback={<Pending />}>
    <TerritoryRebalance key={service} path={path} layer={service} revision={revision} onExpired={onExpired} onSaved={refresh}
      stores={data.stores.filter(store => store.service_type === 'Standard')} technicianColor={technicianColor} bases={bases}
      sourceTechnicians={technicians.filter(option => !option.value.startsWith('team:'))} />
  </Suspense>}
  {editor && <TerritoryEditor key={editor.id ?? 'new'} area={editor} path={path} stores={visible}
    onExpired={onExpired} onClose={() => setEditor(null)} onSave={() => { setEditor(null); refresh() }} />}
  {showHistory && <TerritoryHistory path={path + '/history?rev=' + revision} onExpired={onExpired} />}
  </details>
  </ToolPage>
  </TerritoryScenarios></Suspense></>
}

function AreaRefresh({ layer, path, onSaved, onExpired }) {
  const [prepare, setPrepare] = useState(false)
  const [review, setReview] = useState(null)
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [notice, setNotice] = useState('')
  const label = serviceLabels[layer]
  async function run(apply) {
    setBusy(true)
    setProblem('')
    setNotice('')
    try {
      const result = await post(path + (prepare ? '/split' : '/refresh'), {
        layer, scope: prepare ? 'prepare' : undefined, apply, confirm: confirmed, signature: review?.signature,
      })
      if (apply) {
        setReview(null)
        setNotice(result.updated + ' ' + label + ' areas refreshed.')
        onSaved()
      } else setReview(result)
    } catch (failure) {
      setReview(null)
      if (failure.status === 401) onExpired()
      else setProblem(failure.message)
    } finally { setConfirmed(false); setBusy(false) }
  }
  return <Panel title={'Refresh ' + label + ' areas'} subtitle={prepare
    ? 'Prepare teams from each active Calibration technician’s nearby city or home city, even before assigning stores. Existing boundaries, colors and assignments stay intact.'
    : 'Uses all active assigned stores across this workspace, including stores outside the current filters. Technician assignments stay the same.'}>
    <div className="filterbar">
      {layer === 'calibration' && <Select label="Refresh method" value={prepare ? 'prepare' : 'boundary'} disabled={busy}
        options={[{ value: 'boundary', label: 'Rebuild boundaries from assigned stores' },
          { value: 'prepare', label: 'Prepare areas from technician cities' }]}
        onChange={value => { setPrepare(value === 'prepare'); setReview(null); setConfirmed(false); setProblem(''); setNotice('') }} />}
      <Button disabled={busy} onClick={() => run(false)}>{prepare ? 'Preview technician areas' : 'Preview generated areas'}</Button>
    </div>
    {busy && <p role="status">Preparing map areas…</p>}
    {problem && <p role="alert">{problem}</p>}
    {notice && <p role="status">{notice}</p>}
    {!!review?.excluded?.length && <p role="alert">Missing city or state · {review.excluded.join(', ')}</p>}
    {review && (!review.rows.length ? <p>No eligible technicians to refresh.</p> : <>
      {prepare ? <Grid id="id" rows={review.rows} columns={{ team_name: 'Technician', city: 'Base city', state: 'State', action: 'Team area' }} /> : <>
      <Grid id="id" rows={review.rows} columns={{ area_name: 'Technician', stores: 'Stores', mapped: 'Mapped', action: 'Team area', boundary: 'Boundary' }} />
      {review.rows.some(row => row.geometry) && <Suspense fallback={<Pending />}>
        <GeographicMap key={review.signature} title="Generated boundary preview" stores={[]} areas={review.rows} />
      </Suspense>}
      <p>Stores without coordinates count toward membership. Only mapped stores contribute to a generated boundary.</p>
      </>}
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} disabled={busy} onChange={event => setConfirmed(event.target.checked)} />
        {prepare ? 'I reviewed the Calibration teams and technician cities.' :
          'I reviewed the team updates and replacement of existing boundaries, including manual edits.'}</label>
      <Button disabled={!confirmed || busy} variant="primary" onClick={() => run(true)}>Save refreshed areas</Button>
    </>)}
  </Panel>
}

function AssignmentReview({ path, service, rows, onExpired, onSave, overview=false }) {
  const [page, setPage] = useState(1)
  const [allLayers, setAllLayers] = useState(overview)
  const [targets, setTargets] = useState({})
  const affected = allLayers ? Object.keys(targets) : [service]
  const canRefresh = affected.some(layer => layer !== 'bet')
  const [refresh, setRefresh] = useState(false)
  const [areaPlan, setAreaPlan] = useState(null)
  const [optionsRevision, reloadOptions] = useState(0)
  const { data, error } = useResource(path + '/options' + (service==='bet'?'?members=bet&rev='+optionsRevision:''), onExpired)
  const [target, setTarget] = useState('')
  const [preview, setPreview] = useState(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  async function submit(save) {
    setBusy(true)
    setProblem('')
    try {
      const result = await post(path + (save ? '/assign' : '/preview'), {
        ...(allLayers ? { targets } : { layer: service, target: target === 'none' ? null : Number(target) }),
        confirm: save, refresh: canRefresh && refresh, signature: save ? areaPlan?.signature : undefined,
        stores: rows.map(row => ({ id: row.id, version: row.updated_at })),
      })
      if (save) onSave(preview.length)
      else {
        setPreview(result.changes || result)
        setAreaPlan(result.changes ? result : null)
        setPage(1)
      }
    } catch (error) {
      if (error.status === 401) onExpired()
      else setProblem(error.message)
    } finally { setBusy(false) }
  }
  const rebuilding = canRefresh && refresh
  return <Panel title={allLayers ? 'Store ' + rows[0].store_number + ' assignments' : 'Reassign ' + serviceLabels[service] + ' stores'} subtitle="Review current and proposed assignments before saving.">
    {!overview && rows.length === 1 && <Button disabled={busy} aria-pressed={allLayers} onClick={() => {
      setAllLayers(!allLayers); setPreview(null); setAreaPlan(null); setProblem(''); setRefresh(false)
    }}>{allLayers ? 'Edit selected layer only' : 'Edit all service assignments'}</Button>}
    {!data ? <Pending error={error} /> : <div className="map-selection">
      {allLayers ? Object.entries(serviceLabels).map(([layer, title]) => {
        const row = rows[0]
        const current = layer === 'bet' ? row.bet_team || row.bet : row[layer] || row[layer + '_team']
        return <Select key={layer} label={title + (layer === 'bet' ? ' team' : ' technician')}
          value={Object.hasOwn(targets, layer) ? String(targets[layer] ?? 'none') : ''} disabled={busy}
          options={[{ label: 'Keep · ' + (current || 'Unassigned'), value: '' }, { label: 'Unassigned', value: 'none' },
            ...data[layer].map(item => ({ label: item.name, value: String(item.id) }))]}
          onChange={value => {
            const next = { ...targets }
            if (value) next[layer] = value === 'none' ? null : Number(value)
            else delete next[layer]
            setTargets(next); setPreview(null); setAreaPlan(null); setProblem('')
          }} />
      }) : service==='bet' ? <BetDestination path={path} teams={data.bet} roster={data.roster} value={target} reload={()=>reloadOptions(n=>n+1)}
        change={value=>{setTarget(value);setPreview(null);setPage(1);setProblem('')}} disabled={busy} onExpired={onExpired}/>
      : <Select label="New assignment" value={target}
      options={[{ label: 'Choose recipient', value: '' }, { label: 'Unassigned', value: 'none' }, ...data[service].map(item => ({ label: item.name, value: String(item.id) }))]}
      disabled={busy} onChange={value => { setTarget(value); setPreview(null); setPage(1) }} />}
      {canRefresh && <label className="checkbox-row">
        <input type="checkbox" checked={refresh} disabled={busy}
          onChange={event => { setRefresh(event.target.checked); setPreview(null); setAreaPlan(null); setProblem('') }} />
        Rebuild technician boundaries with this assignment
      </label>}
      <Button disabled={busy || (allLayers ? !affected.length : !target)} onClick={() => submit(false)}>Preview assignment changes</Button></div>}
    {preview && <><p role="status">{preview.length} changes across {rows.length} selected stores</p>
      <Grid rows={preview.slice((page - 1) * 50, page * 50)} id={allLayers ? 'service' : 'id'} columns={{ store: 'Store', ...(allLayers && { service: 'Service' }), from: 'Current assignment', to: 'Proposed assignment' }} />
      {preview.length > 50 && <Pager page={page} setPage={setPage} total={preview.length} size={50} allowJump />}
      {areaPlan && rebuilding && <section>
        <h3>Territory changes</h3>
        <p>Rebuild covers all technicians with assigned stores in this service. Replacement overwrites manually drawn boundaries. Empty territories keep their shapes.</p>
        <Grid rows={areaPlan.areas} id="id" columns={{ ...(allLayers && { service: 'Service' }), area_name: 'Technician', stores: 'Stores after move',
          mapped: 'With coordinates', action: 'Area', boundary: 'Boundary' }} />
      </section>}
      <Button className="button primary confirm-map-changes" disabled={!preview.length || busy} onClick={() => submit(true)}>
        {rebuilding ? 'Confirm assignments and rebuild boundaries' : 'Confirm and save assignments'}
      </Button>
      {affected.includes('pmt') && <p className="thresholds">Review published schedules in PMT reconciliation after assignment changes.</p>}</>}
    {problem && <p role="alert">{problem}</p>}
  </Panel>
}

function TerritoryEditor({ area, path, stores, onExpired, onClose, onSave }) {
  const [name, setName] = useState(area.area_name ?? '')
  const [color, setColor] = useState(/^#[0-9a-f]{6}$/i.test(area.color ?? '') ? area.color : '#007d57')
  const [type, setType] = useState(area.area_type ?? 'PMT')
  const [vertices, setVertices] = useState(null)
  const [remove, setRemove] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const seed = area.geometry?.type === 'Polygon' && area.geometry.coordinates?.length === 1
    ? area.geometry.coordinates[0].slice(0, -1) : null
  async function save(event) {
    event.preventDefault()
    setBusy(true)
    setProblem('')
    try {
      await post(path + '/territory' + (area.id ? '/' + area.id : ''), {
        name, color, type, version: area.updated_at, remove, confirm: remove,
        ...(vertices ? { vertices } : {}),
      })
      onSave()
    } catch (error) {
      if (error.status === 401) onExpired()
      else setProblem(error.message)
    } finally { setBusy(false) }
  }
  const shown = vertices ? [{ id: 'draft', area_name: name, color,
    geometry: { type: 'Polygon', coordinates: [[...vertices, vertices[0]]] } }] : area.id ? [area] : []
  return <Panel title={area.id ? 'Edit saved territory' : 'Create territory'} action={<Button onClick={onClose}>Close</Button>}>
    <Suspense fallback={<Pending />}><GeographicMap warehouses title="Territory boundary editor" stores={stores} areas={shown}
      onGeometry={setVertices} geometrySeed={vertices ?? seed} describe={() => []} /></Suspense>
    <form className="inline-edit" onSubmit={save}>
      <label>Territory name<input value={name} maxLength={180} required onChange={event => setName(event.target.value)} /></label>
      <label>Territory color<input type="color" value={color} onChange={event => setColor(event.target.value)} /></label>
      {!area.id && <Select label="Service" value={type} onChange={setType} options={Object.values(serviceLabels)} />}
      {area.id && <strong>Service · {area.area_type}</strong>}
      {area.id && <label className="checkbox-row"><input type="checkbox" checked={remove}
        onChange={event => setRemove(event.target.checked)} />Remove territory without changing store assignments</label>}
      <Button variant="primary" type="submit" disabled={busy || (!area.id && !vertices)}>
        {remove ? 'Confirm territory removal' : 'Save territory'}</Button>
    </form>
    {problem && <p role="alert">{problem}</p>}
  </Panel>
}

function TerritoryHistory({ path, onExpired }) {
  const { data, error } = useResource(path + '&options=1', onExpired)
  const [page, setPage] = useState(1)
  const [text, setText, query] = useSearch()
  const audit = useResource(text === query ? path + '&' + new URLSearchParams({ report: 'audit', page, q: query }) : null, onExpired)
  return <Panel title="Territory and assignment history">{data ? <>
    <AssignmentHistory path={path} options={data} onExpired={onExpired} />
    <section aria-label="Map audit history">
      <h3>Map audit history</h3><ToolAction name="audit" params={{q:query}} disabled={text!==query}/>
      <SearchBox placeholder="Search map actions and details…" value={text} onChange={value => { setText(value); setPage(1) }} />
      {audit.data ? <>
        <Grid rows={audit.data.rows.map(row => ({ ...row, created_at: row.created_at?.slice(0, 19).replace('T', ' ') }))}
          columns={{ created_at: 'Changed', action_type: 'Action', description: 'Details' }} />
        <Pager page={page} total={audit.data.total} setPage={setPage} allowJump />
      </> : <Pending error={audit.error} />}
    </section>
  </> : <Pending error={error} />}</Panel>
}

function AssignmentHistory({ path, options, onExpired }) {
  const defaults = { start: options.start, end: options.end, source: '', technician: '', store: '' }
  const [filters, setFilters] = useState(defaults)
  const [report, setReport] = useState('consolidated')
  const [page, setPage] = useState(1)
  const [number, setNumber] = useState('')
  useEffect(() => {
    if (number === filters.store) return
    const timer = setTimeout(() => { update('store', number) }, 250)
    return () => clearTimeout(timer)
  }, [number, filters.store])
  function update(key, value) {
    setFilters(old => ({ ...old, [key]: value }))
    setPage(1)
  }
  const url = kind => path + '&' + new URLSearchParams({ ...filters, report: kind, page })
  const invalid = !filters.start || !filters.end || filters.end < filters.start
  const { data, error } = useResource(invalid ? null : url(report), onExpired)
  const timestamp = value => value?.slice(0, 19).replace('T', ' ') || '—'
  return <>
    <h3>PMT assignment changes</h3><ToolAction name={report} params={filters} disabled={invalid || filters.store!==number}/>
    <div className="filterbar">
      <label className="select-control">Changes from<input type="date" value={filters.start} onChange={e => update('start', e.target.value)} /></label>
      <label className="select-control">Changes through<input type="date" value={filters.end} onChange={e => update('end', e.target.value)} /></label>
      <Select label="Change source" value={filters.source} options={[{ value: '', label: 'All sources' }, ...options.sources]}
        onChange={value => update('source', value)} />
      <Select label="Previous or new technician" value={filters.technician} options={[{ value: '', label: 'All technicians' }, ...options.technicians]}
        onChange={value => update('technician', value)} />
      <SearchBox placeholder="History by store number" value={number} onChange={setNumber} />
      <Button onClick={() => { setFilters(defaults); setNumber(''); setPage(1) }}>Reset history filters</Button>
    </div>
    <div className="filterbar">{[['consolidated', 'By store'], ['detailed', 'Every change']].map(([key, label]) =>
      <Button key={key} aria-pressed={report === key} variant={report === key ? 'primary' : 'secondary'}
        onClick={() => { setReport(key); setPage(1) }}>{label}</Button>)}</div>
    {invalid ? <p role="alert">Select a start date and an end date on or after it.</p> :
      !data || filters.store !== number ? <Pending error={error} /> : <>
        <div className="stats">
          <Stat label="Assignment events" value={data.events} icon={ClipboardList} tone="blue" detail="Within these filters" />
          <Stat label="Stores affected" value={data.stores} icon={ClipboardList} tone="mint" detail="Distinct stores" />
          <Stat label="First change" value={data.earliest?.slice(0, 10) || '—'} icon={ClipboardList} tone="orange" detail={timestamp(data.earliest)} />
        </div>
        {data.total > 0 ? <>
          <div className="download-row">{[['consolidated', 'Consolidated assignment Excel'], ['detailed', 'Detailed audit Excel']].map(([key, label]) =>
            <a key={key} className="button" href={'/api/' + url(key) + '&export=xlsx'}><Download size={16} />{label}</a>)}</div>
          <Grid columns={Object.fromEntries(data.columns.map(key => [key, key]))}
            rows={data.rows.map(row => Object.fromEntries(Object.entries(row).map(([key, value]) =>
              [key, key.endsWith('Date/Time') ? timestamp(value) : value])))} />
          <Pager page={page} total={data.total} setPage={setPage} allowJump />
        </> : <p>No PMT assignment changes match these filters. Only changes recorded since tracking began are available.</p>}
      </>}
  </>
}

const PmtHistory = lazy(() => import('./PmtHistory'))
const PmtExportReview = lazy(() => import('./PmtExportReview'))

export function PublishedSchedules({ workspace, initialRun = '', initialHistory, route, rememberRun, navigate, onExpired }) {
  const [history, setHistory] = useState(initialHistory)
  const [catalogRun, setCatalogRun] = useState(initialRun)
  const [selected, setSelected] = useState(initialHistory ? '' : String(initialRun))
  const [filters, setFilters] = useState(initialHistory ? null : route)
  function openSavedRun(id, selection) {
    setCatalogRun(String(id))
    setSelected(String(id))
    rememberRun(id, false, selection)
    setHistory(false)
  }
  return <><h1>Published schedules</h1>
    <div className="filterbar" role="group" aria-label="Published schedule views">
      <Button aria-pressed={!history} onClick={() => {
        if (history) { rememberRun(selected, false, filters); setHistory(false) }
      }}>Published routes</Button>
      <Button aria-pressed={history} onClick={() => {
        if (!history) { setFilters(route); rememberRun(selected, true, {}); setHistory(true) }
      }}>Schedule history and revisions</Button>
    </div>
    {history ? <Suspense fallback={<Pending />}><PmtHistory workspace={workspace} initialRun={initialRun} route={route} rememberRun={rememberRun} openSavedRun={openSavedRun} onExpired={onExpired} /></Suspense> :
      <PublishedRoutes workspace={workspace} initialRun={catalogRun} selected={selected} setSelected={setSelected} route={selected === initialRun ? route : null} rememberRun={rememberRun} navigate={navigate} onExpired={onExpired} />}
  </>
}

function PublishedRoutes({ workspace, initialRun, selected, setSelected, route, rememberRun, navigate, onExpired }) {
  const base = 'workspaces/' + workspace + '/published-schedules'
  const { data, error } = useResource(base + '?' + new URLSearchParams({ catalog: 'exports', selected: initialRun }), onExpired)
  const run = selected ? data?.find(row => String(row.id) === selected) : data?.[0]
  useEffect(() => {
    if (run && !selected) setSelected(String(run.id))
  }, [run, selected, setSelected])
  return <>
    {!data ? <Pending error={error} /> : !run && selected ? <Panel title="Schedule unavailable">
      <p role="alert">The selected schedule is no longer available in this workspace.</p>
      <Button onClick={() => setSelected('')}>Browse available schedules</Button>
    </Panel> : run ? <>
      <Panel title="PMT schedule runs"><Select label="Schedule run" value={String(run.id)} options={data.map(row => ({ value: String(row.id),
        label: '#' + row.id + ' · ' + row.run_name + ' · ' + row.cycle_start + ' to ' + row.cycle_end + ' · ' + row.status +
          (row.active_people != null ? ' · ' + row.active_people + ' PMTs · ' + row.active_stores + ' active stores' : '') }))}
        onChange={setSelected} /></Panel><ScheduleRun workspace={workspace} key={run.id} run={run} base={base} route={route} rememberRun={rememberRun} navigate={navigate} onExpired={onExpired} />
    </> : <Panel title="PMT schedule runs"><p className="empty">No published or historical PMT schedules are available.</p>
      <Button destination="PMT Monthly Scheduler" navigate={navigate}>Open PMT Scheduler</Button></Panel>}
  </>
}

function ScheduleRun({ workspace, run, base, route, rememberRun, navigate, onExpired }) {
  const enabled=useEnabled()
  const progressView = useRef(route?.progressView?.current || {})
  const [progress, setProgress] = useState(!!route?.progress && enabled('equipment'))
  const [snapshot, setSnapshot] = useState(route?.snapshot || '')
  const [report, setReport] = useState(route?.report || {})
  const [range, setRange] = useState({ start: route?.start || run.cycle_start, end: route?.end || run.cycle_end })
  const [technician, setTechnician] = useState(route?.employee || '')
  useEffect(() => {
    rememberRun(run.id, false, { employee: technician, progress, progressView, snapshot, report,
      start: range.start === run.cycle_start ? '' : range.start,
      end: range.end === run.cycle_end ? '' : range.end })
  }, [run.id, run.cycle_start, run.cycle_end, range, technician, progress, snapshot, report, rememberRun])
  const [page, setPage] = useState(1)
  const [sort, setSort] = useState('Route order')
  const [query, setQuery] = useState('')
  const [showMap, setShowMap] = useState(false)
  const valid = !range.start || !range.end || range.start <= range.end
  const params = new URLSearchParams(valid ? range : {})
  const path = base + '/' + run.id
  const published = run.status.trim().toLowerCase() === 'published'
  const review = useResource(published ? path + '?variant=active' : null, onExpired)
  const canExport = !published || review.data?.valid
  const fullCycle = !technician && range.start === run.cycle_start && range.end === run.cycle_end
  const { data, error } = useResource(path + '?' + params, onExpired)
  const [selectedName, setSelectedName] = useState('')
  const people = new Map((data ?? []).filter(row => row.technician && row.employee_id != null)
    .map(row => [String(row.employee_id), { value: String(row.employee_id), label: row.technician }]))
  if (technician && !people.has(technician)) people.set(technician, { value: technician, label: selectedName || 'Selected technician · no stops in range' })
  const visible = valid && data ? data.filter(row => !technician || String(row.employee_id) === technician) : []
  const term = query.trim().toLowerCase()
  const matches = visible.filter(row => !term || [row.store_number, row.city, row.status, row.technician, row.schedule_date]
    .some(value => String(value ?? '').toLowerCase().includes(term)))
  const sortKey = { Technician: 'technician', Store: 'store_number', City: 'city', Status: 'status' }[sort]
  if (sortKey) matches.sort((a,b) => String(a[sortKey] ?? '').localeCompare(String(b[sortKey] ?? ''), undefined, { numeric: true }))
  const start = (page - 1) * 25
  function changeRange(change) {
    setRange({ ...range, ...change }); setPage(1)
  }
  const reports = scheduleReports(workspace,'published',{run:run.id,...range,employee:technician,search:query,sort},
    null, !!data && valid && canExport)
  return <Panel title={run.run_name} action={reports.action('stops')} subtitle={'Run #' + run.id + ' · ' + run.status + ' · ' + run.cycle_start + ' to ' + run.cycle_end}>
    {published && enabled('PMT Monthly Scheduler') && <Button onClick={()=>navigate('PMT Monthly Scheduler',run.id,{view:'download'})}>Download Schedule</Button>}
    {published && <details className="extra-tools"><summary>Manage schedule · edits, reconciliation and carryover<SectionHint title="Manage schedule"/></summary>
    <div className="help-actions">
      {enabled('PMT Monthly Scheduler') && <>
        <Button onClick={()=>navigate('PMT Monthly Scheduler',run.id,{route:{employee:technician,month:range.start?.slice(0,7)}})}>Edit scheduled dates and stop order</Button>

      </>}
      {enabled('Schedule reconciliation') && <Button onClick={()=>navigate('Schedule reconciliation',run.id)}>Review Schedule Changes</Button>}
      <Button destination="Carryover & Backlog" navigate={navigate}>Carryover &amp; Backlog</Button>
    </div></details>}
    {published && (review.data ? <Suspense fallback={<Pending />}>
      <PmtExportReview review={review.data} path={path} manage={() => navigate('PMT Monthly Scheduler', String(run.id))} />
    </Suspense> : <Pending error={review.error} />)}
    <h3>Saved stops including completed visits</h3>
    {published && canExport && review.data.saved > 0 && <div className="download-row">
      <a className="button primary" href={'/api/' + path + '?variant=route-report&format=xlsx'}>Full team Excel · Run #{run.id}</a>
      <span>Entire saved cycle · {review.data.saved} stops</span>
    </div>}
    <div className="filterbar"><label className="select-control">Start date <input type="date" value={range.start} onChange={event => changeRange({ start: event.target.value })} /></label>
      <label className="select-control">End date <input type="date" value={range.end} onChange={event => changeRange({ end: event.target.value })} /></label>
      <Select label="Technician" value={technician} onChange={value => {
        setTechnician(value); setSelectedName(people.get(value)?.label || ''); setPage(1)
      }}
        options={[{ value: '', label: 'All' }, ...people.values()]} />
      {published && enabled('equipment') && <Button variant="primary" onClick={() => setProgress(!progress)}>{progress ? 'Back to saved stops' : 'Remaining work'}</Button>}
      {progress && technician && enabled('Schedule reconciliation') && <Button
        disabled={!valid} onClick={() => navigate('Schedule reconciliation',run.id,{departing:technician,
          reviewRange:range.start===run.cycle_start && range.end===run.cycle_end ? null : range})}>Reassign remaining work</Button>}
      {!progress && <Button onClick={() => setShowMap(!showMap)}>{showMap ? 'Hide route map' : 'Show route map'}</Button>}
    </div>
    {!valid ? <p role="alert">Choose an end date on or after the start date.</p> : !data ? <Pending error={error} /> : <>
      {canExport && visible.length > 0 && <div className="download-row">{['xlsx', 'pdf'].map(format => <a className="button" key={format} href={'/api/' + path + '?' + new URLSearchParams({ ...range, format, employee: technician })}><Download size={16} />{technician ? 'Technician' : 'Team'} table {format === 'xlsx' ? 'Excel' : 'PDF'}</a>)}</div>}
      {canExport && visible.length > 0 && <div className="download-row">{(published && fullCycle ? ['pdf'] : ['xlsx', 'pdf']).map(format => <a className="button" key={format}
        href={'/api/' + path + '?' + new URLSearchParams({ ...range, format, variant: 'route-report', employee: technician })}>
        <Download size={16} />{format === 'xlsx' ? 'Route workbook' : 'Route report PDF'}</a>)}</div>}
      {progress && published && enabled('equipment') ? <Suspense fallback={<Pending />}>
        <RemainingWork viewRef={progressView} run={run} path={path} range={range} employee={technician} snapshot={snapshot}
          report={report} clearReport={() => setReport({})} setSnapshot={setSnapshot} navigate={navigate} onExpired={onExpired} />
      </Suspense> : <>
      {showMap && <Suspense fallback={<Pending />}>
        <PmtSavedMap title="PMT schedule route map" scope={data} rows={visible} fitKey={technician + ":" + range.start + ":" + range.end} />
      </Suspense>}
      <div className="filterbar">
        <SearchBox placeholder="Search saved stops…" value={query} onChange={v => { setQuery(v); setPage(1) }} />
        <Select label="Sort saved stops" value={sort} options={['Route order','Technician','Store','City','Status']}
          onChange={v => { setSort(v); setPage(1) }} />
      </div>
      <p>{matches.length} of {visible.length} stops · Table search and sort apply to this list and its heading downloads. Maps and route files cover the selected dates and technician or team.</p>
      <Grid rows={matches.slice(start, start + 25)} id="schedule_item_id" columns={{ schedule_date: 'Date', sequence_number: 'Stop', technician: 'Technician', store_number: 'Store', city: 'City', status: 'Status' }} />
      {matches.length > 25 && <Pager page={page} setPage={setPage} total={matches.length} allowJump />}
      </>}
    </>}
  </Panel>
}

function OrderDownload({ data, path, children }) {
  const parts = data.export_parts
  if (!parts) return data.total > 0 && <a className="button secondary" href={'/api/' + path}>
    <Download size={16} />{children}</a>
  const count = Math.ceil(parts.total / parts.size)
  return <details>
    <summary>{children} · {count} Excel files</summary>
    <p>Download each part for all {parts.total.toLocaleString()} work orders. Keep the same filters between downloads.</p>
    <div className="filterbar">{Array.from({ length: count }, (_, i) => <a key={i} className="button secondary"
      href={'/api/' + path + '&' + new URLSearchParams({ part: i + 1, version: parts.version })}>
      <Download size={16} />Part {i + 1} · {(i * parts.size + 1).toLocaleString()}–{Math.min(parts.total, (i + 1) * parts.size).toLocaleString()}
    </a>)}</div>
  </details>
}

function AnalysisMenu({title,groups,sections,active='overview',busy,visit}) {
  return <nav className="analysis-menu" aria-label={title}>
    {Object.entries(groups).map(([name,ids])=><div role="group" aria-label={name} key={name}>
      <strong>{name}</strong>
      {ids.map(id=><Button key={id} aria-pressed={active===id} variant={active===id?'primary':'secondary'}
        disabled={busy} onClick={()=>visit(id)}>{sections[id]}</Button>)}
    </div>)}
  </nav>
}

const orderSections = {
  overview:'Overview',daily:'Daily changes',technicians:'Technician performance',categories:'Work categories',
  duration:'Duration review',cancellations:'Cancellations',explorer:'Work order explorer',
  history:'Upload history',settings:'Duration settings',schema:'Schema diagnostic'
}

export function WorkOrderRegister({ initialQuery, workspace, onExpired, initial, rememberView }) {
  const [jump,setJump]=useState(null)
  const landing=useRef(Object.hasOwn(orderSections,initial)?initial:'')
  const [text, setText, query] = useSearch(initialQuery)
  const [page, setPage] = useState(1)
  const [size, setSize] = useState('50')
  const [draft, setDraft] = useState(initialQuery?{}:{presence:'latest'})
  const [filters, setFilters] = useState(draft)
  const [selected, setSelected] = useState(null)
  const params = new URLSearchParams({ q: query, page, size })
  for (const [key, value] of Object.entries(filters)) {
    for (const item of Array.isArray(value) ? value : [value]) if (item) params.append(key, item)
  }
  const [revision, setRevision] = useState(0)
  const [changeRun, setChangeRun] = useState(null)
  const [changeOpened, setChangeOpened] = useState(false)
  const [overviewDetailOpen, setOverviewDetailOpen] = useState(false)
  const [compact,setCompact]=useState(false)
  const grouping=useState('Stores')
  const unapplied = JSON.stringify(draft) !== JSON.stringify(filters)
  const changePanel = useRef(null)
  const base = 'workspaces/' + workspace + '/work-orders'
  const path = base + '?' + params + '&rev=' + revision
  const { data, error, pending: fetching } = useResource(path, onExpired, true)
  const pending = fetching || text !== query
  const exportReady = !pending && !error && !unapplied
  function latestClosures(){
    setChangeRun({...data.latest,closures:true})
    visit('daily')
  }
  function visit(section){
    if(section==='explorer')setCompact(false)
    const panel=document.getElementById('order-'+section)
    if(!panel) return
    if(panel.tagName==='DETAILS') panel.open=true
    if(section==='daily') setChangeOpened(true)
    setJump({section})
    rememberView?.(section)
    const heading=panel.querySelector('summary, h2')
    if(heading){
      if(heading.tagName==='H2') heading.tabIndex=-1
      heading.focus({preventScroll:true})
      heading.scrollIntoView({block:'center'})
    }
  }
  useEffect(()=>{
    if(!data||!landing.current) return
    visit(landing.current)
    landing.current=''
  },[data])
  const update = (key, value) => setDraft(previous => ({ ...previous, [key]: value }))
  const resetPage = value => { setPage(value); setSelected(null) }
  const [trail, setTrail] = useState([])
  const [wide, setWide] = useState(false)
  const active = query || Object.values(filters).some(value => value.length > 0)
  function apply(next) {
    if(next.stores)next={...next,stores:[...new Set(next.stores.filter(Boolean))]}
    setDraft(next); setFilters(next); resetPage(1)
  }
  function drill(changes, detail=false) {
    if (pending || error || unapplied) {
      if (unapplied) jumpTo('order-explorer')
      return
    }
    setTrail([...trail,{filters,query}])
    apply({ ...filters, ...changes })
    if(detail){
      setCompact(true)
      jumpTo('order-explorer')
    }
  }
  function previous(){
    const last=trail.at(-1)
    setText(last.query);apply(last.filters);setTrail(trail.slice(0,-1))
    jumpTo('order-overview')
  }
  function clearFilters() {
    apply({}); setText(''); setTrail([]); setCompact(false)
  }
  function remove(key,value){
    if(key==='q'){setText('');resetPage(1);return}
    drill({[key]:Array.isArray(filters[key])?filters[key].filter(item=>item!==value):''})
  }
  const fields = { normalized_status: 'Normalized status', pm_technician: 'PM technician', work_type_group: 'Work type', priority: 'Priority' }
  const searches = { store_number: 'Store search', work_order_id: 'Work-order search', category: 'Category search',
    short_description: 'Description or notes', created_start: 'Created from', created_end: 'Created to' }
  const scope = <OrderScope {...{filters,query,remove}} clear={clearFilters} fields={{...fields,...searches}}/>
  const detailColumns = { work_order_id: 'Work order', record_number: 'Record number', store_number: 'Store',
    location: 'Location', assigned_to: 'Assigned to', pm_technician: 'PM technician', normalized_status: 'Status',
    original_status: 'Source status', priority: 'Priority', category: 'Category', subcategory: 'Subcategory',
    line_of_service: 'Line of service', short_description: 'Description', work_type: 'Source work type',
    work_type_group: 'Work type group', created_at_source: 'Created',
    actual_work_start: 'Actual work started', actual_work_end: 'Actual work ended',
    actual_work_duration_minutes: 'Recorded duration (minutes)', duration_minutes_display: 'Calculated minutes',
    duration_display: 'Calculated duration',
    expected_min_minutes: 'Expected minimum (minutes)', expected_max_minutes: 'Expected maximum (minutes)',
    duration_status: 'Duration status', closed_by: 'Closed by',
    present_in_latest_upload: 'Present in latest upload', first_seen_at: 'First seen in an upload', last_seen_at: 'Last seen in an upload',
    additional_comments: 'Additional comments', close_notes: 'Close notes', work_notes: 'Work notes' }
  return <SectionPage group="orders" workspace={workspace} filters={{...filters,q:query}} ready={exportReady && !!data}>
    <div className="bi-head"><h1>Work Order Analytics</h1>
      <div className="filterbar"><Button onClick={()=>jumpTo('order-upload')}>Import workbook</Button>
        <Button onClick={()=>jumpTo('order-history')}>View uploads</Button></div></div>
    {error && data && <p role="alert">{error}</p>}
    {data ? <>
      <Panel title="Work order overview" className="bi-detail" action={<ViewActions name="overview"/>} id="order-overview">
        {pending||error?<Pending error={error}/>:<OrderSummary {...{data,filters,scope,drill,visit,latestClosures,grouping}} blocked={unapplied} back={trail.length?previous:null}/>}
        <div className="filterbar">{['Corrective', 'Planned Maintenance'].map(type => <Button key={type} disabled={!exportReady}
          onClick={() => drill({ work_type_group: [type] },true)}>View {type} work orders</Button>)}</div>
        <details><summary>Work types and status charts</summary>
          {!pending&&!error&&data.total>0 && <Suspense fallback={<Pending />}>
            <WorkOrderOverviewCharts statuses={data.statuses} workTypes={data.work_types} drill={patch=>drill(patch,true)}/></Suspense>}
        </details>
        <details onToggle={event => setOverviewDetailOpen(event.currentTarget.open)}>
          <summary>Filtered work order detail</summary>
          {overviewDetailOpen && !pending && !error && <>
            <Grid rows={data.rows} id="work_order_id" columns={workOrderDetailColumns} />
            <Pager page={page} total={data.total} size={data.page_size} setPage={resetPage} />
          </>}
          {exportReady && <OrderDownload data={data} path={path + '&format=overview'}>Export filtered work orders from overview</OrderDownload>}
        </details>
        <details><summary>Status diagnostics</summary>
          <p>All tracked orders · {data.overview.duration_flags} duration flags across all dates. Status labels below include historical records.</p>
          <Grid rows={data.diagnostics} columns={{ status: 'Source status', normalized_status: 'Normalized status', Count: 'Work orders' }} />
          {data.diagnostics.length > 0 && <a className="button secondary" href={'/api/' + base + '?format=diagnostics'}>
            <Download size={16} />Export status diagnostics</a>}
        </details>
      </Panel>
    <AnalysisMenu title="Work order sections" sections={orderSections} busy={!data||pending} active={jump?.section} visit={visit}
      groups={{'Current work':['overview','daily','explorer'], 'People & services':['technicians','categories'],
        'Exceptions':['duration','cancellations'], 'Sources & settings':['history','settings','schema']}}/>
    <WorkOrderImport path={base + '/import'} onExpired={onExpired}
      onImported={() => { resetPage(1); setTrail([]); setRevision(previous => previous + 1) }} />
      <Panel title="Work Order Explorer" className="bi-detail" id="order-explorer" action={<><ViewActions name="detail"/><SearchBox value={text} onChange={value => { setText(value); resetPage(1) }} placeholder="Find work orders…" /></>}>
        <div className="bi-tools">
          <Button onClick={()=>jumpTo('order-overview')}>Back to overview</Button>
          {trail.length>0 && <Button onClick={previous}>Undo drill-down</Button>}
          <Button onClick={()=>setCompact(!compact)}>{compact?'Edit filters':'Hide filters'}</Button>
          {!pending && !error && <b>{count(data.total)} matching work orders</b>}
        </div>
        {active && <p className="bi-note">{[query,...Object.values(filters).flat()].filter(Boolean).join(' · ')}</p>}
        <form onSubmit={event => { event.preventDefault(); setTrail([]); apply(draft) }}>
          <div hidden={compact} id="order-criteria">
          <div className="filterbar">{Object.entries(fields).map(([key, label]) => <label className="select-control" key={key}>{label}
            <select multiple aria-label={label} value={draft[key] ?? []}
              onChange={event => update(key, Array.from(event.target.selectedOptions, option => option.value))}>
              {data.facets[key].map(option => <option key={option}>{option}</option>)}
            </select></label>)}</div>
          <div className="filterbar">{Object.entries(searches).map(([key, label]) => <label className="select-control" key={key}>{label}
            <input type={key.startsWith('created_') ? 'date' : 'text'} maxLength={250} value={draft[key] ?? ''}
              onChange={event => update(key, event.target.value)} /></label>)}</div>
          <div className="bi-tools">
            <label>Exact store numbers<input value={(draft.stores||[]).join(',')} placeholder="101, 102"
              onChange={e=>update('stores',e.target.value.split(',').map(v=>v.trim().replace(/^0+(?=\d+(?:\.0+)?$)/,'').replace(/^(\d+)\.0+$/,'$1').toUpperCase()))}/></label>
          </div>
          </div>
          {unapplied && <p role="status">Apply or clear the changed filters before exporting. Results still show the applied filters.</p>}
          <div className="filterbar">{(!compact||unapplied) && <Button type="submit" variant="primary">Apply filters</Button>}
            <Button type="button" onClick={()=>setWide(!wide)}>{wide?'Fewer columns':'All order columns'}</Button>
            <Button type="button" onClick={clearFilters}>Clear filters</Button>
            <Select label="Rows per page" options={['50', '100', '250']} value={size} onChange={value => { setSize(value); resetPage(1) }} />
            {exportReady && <OrderDownload data={data} path={path + '&format=xlsx'}>Export filtered Excel detail</OrderDownload>}
            {exportReady && active && <OrderDownload data={data} path={path + '&format=active'}>Export active filter detail</OrderDownload>}
          </div>
        </form>
        {pending || error ? <Pending error={error} /> : <>
          <Grid rows={data.rows.map(row=>({...row,present_in_latest_upload:row.present_in_latest_upload?'Yes':'No'}))} id="work_order_id" columns={wide?workOrderDetailColumns:{
            work_order_id:'Work order', store_number:'Store',normalized_status:'Status',pm_technician:'PM technician',
            category:'Category',created_at_source:'Created',present_in_latest_upload:'Latest file'}}
            action={row => <Button onClick={() => {setSelected(row);requestAnimationFrame(()=>jumpTo('order-selected'))}}>View {row.work_order_id}</Button>} />
          <Pager page={page} total={data.total} size={data.page_size} setPage={resetPage} allowJump />
        </>}
      </Panel>
      {selected && <Panel id="order-selected" className="bi-detail" title={'Work order ' + selected.work_order_id} action={<Button onClick={() => setSelected(null)}>Close work order</Button>}>
        <Grid rows={Object.entries(detailColumns).map(([key, field]) => {
          const value = selected[key]
          return { field, value: typeof value === 'boolean' ? (value ? 'Yes' : 'No') : value }
        })}
          id="field" columns={{ field: 'Field', value: 'Value' }} />
      </Panel>}</> : <Pending error={error} />}
    <details className="panel" id="order-history"><summary>Upload history</summary>
      <WorkOrderHistory activation={jump?.section==='history'?jump:null} key={revision} path={base + '/history'} onExpired={onExpired} onReview={run => {
        setChangeRun(run)
        setChangeOpened(true)
        changePanel.current.open = true
        changePanel.current.querySelector('summary').focus()
      }} />
    </details>
    <details className="panel" id="order-daily" ref={changePanel}><summary>Daily work-order changes</summary>
      <WorkOrderChanges key={`${revision}:${changeRun?.id ?? ''}:${!!changeRun?.closures}`} path={base + '/changes'} run={changeRun}
        loaded={changeOpened} onLoad={() => setChangeOpened(true)} onClearRun={() => setChangeRun(null)} onExpired={onExpired} />
    </details>
    <details id="order-categories" className="panel"><summary>Category and line-of-service analysis</summary>
      <WorkOrderCategories activation={jump?.section==='categories'?jump:null} key={JSON.stringify([filters, query, revision])} path={base} filters={params} onExpired={onExpired} />
    </details>
    <details id="order-technicians" className="panel"><summary>Work order technician performance</summary>
      <WorkOrderTechnicians activation={jump?.section==='technicians'?jump:null} key={JSON.stringify([filters, query, revision])} path={base} filters={params} onExpired={onExpired} />
    </details>
    {['duration', 'cancellations'].map(review => <details id={'order-'+review} className="panel" key={review}>
      <summary>{review === 'duration' ? 'Work order duration review' : 'Work order cancellations'}</summary>
      <WorkOrderReview activation={jump?.section===review?jump:null} key={JSON.stringify([filters, query, revision])} path={base} filters={params} review={review} onExpired={onExpired} />
    </details>)}
    <details id="order-settings" className="panel"><summary>Work order duration settings<SectionHint title="Work order duration settings"/></summary>
      <WorkOrderDurationRules activation={jump?.section==='settings'?jump:null} path={'workspaces/' + workspace + '/work-orders/duration-rules'} onExpired={onExpired} />
    </details>
    <details className="panel" id="order-schema"><summary>Snapshot schema diagnostic</summary>
      <WorkOrderSchema path={base + '/schema?rev=' + revision} onExpired={onExpired} />
    </details>
  </SectionPage>
}

function WorkOrderSchema({ path, onExpired }) {
  const [loaded, setLoaded] = useState(false)
  const { data, error } = useResource(loaded ? path : null, onExpired)
  if (!loaded) return <Button onClick={() => setLoaded(true)}>Check snapshot schema</Button>
  if (!data) return <Pending error={error} />
  return <>
    <p>Snapshot rows · {data.total ?? 'Unavailable'}</p>
    <p>Duplicate column names · {data.duplicate_columns.join(', ') || 'None'}</p>
    <p>Missing required detail fields · {data.missing_required.join(', ') || 'None'}</p>
    <p>Missing optional detail fields · {data.missing_optional.join(', ') || 'None'}</p>
    <Grid id="column" rows={data.columns} columns={{ column: 'Snapshot field', report_type: 'Report data type', type: 'Storage type' }} />
  </>
}

function WorkOrderReview({ path, filters, review, onExpired, activation }) {
  const [opened, setOpened] = useSectionLoad(activation)
  const [page, setPage] = useState(1)
  const [summaryPage, setSummaryPage] = useState(1)
  const [repeatPage, setRepeatPage] = useState(1)
  const applyFilters = values => {
    setApplied(values)
    setPage(1)
    setSummaryPage(1)
    setRepeatPage(1)
  }
  const [applied, setApplied] = useState({})
  const params = new URLSearchParams(filters)
  params.set('analysis', review)
  if (summaryPage > 1) params.set('summary_page', summaryPage)
  if (repeatPage > 1) params.set('repeat_page', repeatPage)
  params.set('size', 25)
  params.set('page', page)
  for (const [key, value] of Object.entries(applied)) if (value) params.set(key, value)
  const query = path + '?' + params
  const { data, error, pending } = useResource(opened ? query : null, onExpired, true)
  const duration = review === 'duration'
  if (!opened) return <Button onClick={() => setOpened(true)}>{duration ? 'Load duration review' : 'Load cancellation analysis'}</Button>
  if (!data) return <Pending error={error} />
  const statuses = ['Below Expected Range', 'Within Expected Range', 'Above Expected Range', 'Missing Duration', 'No Rule Configured']
  const durationRows = duration ? [
    ...statuses.map(status => ({ status, total: data.counts.find(row => row.status === status)?.total ?? 0 })),
    ...data.counts.filter(row => !statuses.includes(row.status)),
  ] : []
  return <>
    {error && <p role="alert">{error}</p>}
    {duration ? <>
      <p>Duration flags identify records for review. Compare each exception with the work performed before assessing performance.</p>
      <div className="stats">{durationRows.map(row => <Stat key={row.status} label={row.status} value={row.total} icon={ClipboardList}
        tone={['Below Expected Range', 'Above Expected Range', 'Invalid Duration', 'Missing Duration'].includes(row.status) ? 'orange' : 'blue'} />)}</div>
      <Panel title="Duration status" action={<ViewActions name="duration" view="duration" params={params}/>}><EquipmentStack rows={durationRows} name="status" fields={{ total: ['Work orders', '#ff7a00'] }} /></Panel>
    </> : <>
      <form className="filterbar" onReset={() => applyFilters({})} onSubmit={event => {
        event.preventDefault(); applyFilters(Object.fromEntries(new FormData(event.currentTarget)))
      }}>
        {Object.entries({ cancel_store_number: 'Cancellation store number', analysis_technician: 'Cancellation technician',
          cancel_work_order_id: 'Canceled work order', cancel_short_description: 'Cancellation notes or description' }).map(([key, label]) =>
          <label className="select-control" key={key}>{label}<input name={key} maxLength={250} /></label>)}
        <label className="select-control">Repeat cancellation threshold<input name="repeat_threshold" type="number" min="1" max="20" defaultValue="3" required /></label>
        <Button type="submit" variant="primary">Apply cancellation filters</Button>
        <Button type="reset">Clear cancellation filters</Button>
      </form>
      {!pending && !error && <>
      <div className="stats">
        <Stat label="Canceled work orders" value={data.total} tone="orange" icon={ClipboardList} />
        <Stat label="Repeat cancellation stores" value={data.repeat_total} tone="blue" icon={ClipboardList} />
      </div>
      <Panel title="Stores with repeat cancellations" action={<ViewActions name="repeats" view="cancellations" params={params}/>}><EquipmentStack rows={data.repeats.map(row => ({ ...row, store_number: row.store_number ?? 'Blank' }))}
        name="store_number" fields={{ canceled_count: ['Canceled', '#ef4444'] }} />
        {data.repeat_total > 30 && <nav aria-label="Repeat cancellation stores"><Pager page={repeatPage} total={data.repeat_total}
          setPage={setRepeatPage} size={30} allowJump /></nav>}
      </Panel>
      <h3>Cancellations by store</h3><ViewActions name="cancellations" view="cancellations" params={params}/>
      <Grid id="store_number" rows={data.summary} columns={{ store_number: 'Store', canceled_count: 'Canceled',
        technicians_involved: 'Technicians', oldest_created: 'Oldest created', newest_created: 'Newest created', work_orders: 'Work orders' }} />
      {data.summary_total > 100 && <nav aria-label="Cancellation summaries"><Pager page={summaryPage}
        total={data.summary_total} setPage={setSummaryPage} size={100} allowJump /></nav>}
      {data.repeat_total > 0 && <a className="button secondary" href={'/api/' + query + '&format=repeats'}>
        <Download size={16} />Export repeat cancellation stores</a>}
      </>}
    </>}
    {pending ? <Pending /> : !error && <>
    <Grid id="work_order_id" rows={data.rows} columns={duration ? { work_order_id: 'Work order', store_number: 'Store',
      pm_technician: 'Technician', work_type: 'Source work type', work_type_group: 'Work type', category: 'Category', subcategory: 'Subcategory',
      line_of_service: 'Line of service', duration_display: 'Duration', expected_min_minutes: 'Expected minimum',
      expected_max_minutes: 'Expected maximum', duration_status: 'Duration status',
      short_description: 'Description' } : workOrderDetailColumns} />
    <Pager page={page} total={data.total} setPage={setPage} />
    <OrderDownload data={data} path={query + '&format=xlsx'}>
      {duration ? 'Export duration exceptions' : 'Export canceled work orders'}</OrderDownload>
    </>}
  </>
}

function workOrderStacks(rows) {
  const colors = new Map([['Completed', '#00b86b'], ['Canceled', '#ef4444'], ['Open', '#ff7a00'], ['In Progress', '#2563eb']])
  const otherColors = ['#9333ea', '#06b6d4', '#db2777', '#64748b']
  const counts = new Map()
  for (const { name, status, total } of rows) {
    if (!colors.has(status)) colors.set(status, otherColors[colors.size % otherColors.length])
    if (!counts.has(name)) counts.set(name, { name, total: 0 })
    const row = counts.get(name)
    row['status:' + status] = total
    row.total += total
  }
  const fields = Object.fromEntries([...colors].map(([status, color]) => ['status:' + status, [status, color]]))
  return { fields, rows: [...counts.values()].sort((a, b) => b.total - a.total || a.name.localeCompare(b.name)) }
}

function WorkOrderTechnicians({ path, filters, onExpired, activation }) {
  const [opened, setOpened] = useSectionLoad(activation)
  const [technician, setTechnician] = useState('')
  const [page, setPage] = useState(1)
  const params = new URLSearchParams(filters)
  params.set('analysis', 'technician')
  params.set('page', page)
  params.set('size', 25)
  if (technician) params.set('analysis_technician', technician)
  const query = path + '?' + params
  const { data, error } = useResource(opened ? query : null, onExpired)
  if (!opened) return <Button onClick={() => setOpened(true)}>Load technician performance</Button>
  if (!data) return <Pending error={error} />
  const { rows: outcomes, fields } = workOrderStacks(data.outcomes.map(row => ({
    name: row.pm_technician, status: row.normalized_status, total: row.count,
  })))
  function focusTechnician(value) { setTechnician(value); setPage(1) }
  const drill = name => <Button onClick={() => focusTechnician(technician === name ? '' : name)}>
    {technician === name ? name + ' · Show all technicians' : name}</Button>
  return <>
    <div className="filterbar">
      <Select label="Performance technician" value={technician} options={[{ value: '', label: 'All technicians' }, ...data.choices]}
        onChange={focusTechnician} />
      {data.summary.length > 0 && <a className="button secondary" href={'/api/' + query + '&format=xlsx'}>
        <Download size={16} />Export technician summary</a>}
    </div>
    <Grid id="pm_technician" rows={data.summary} columns={{ pm_technician: 'Technician', total: 'Work orders',
      open: 'Open', in_progress: 'In progress', completed: 'Completed', canceled: 'Canceled', corrective: 'Corrective',
      planned: 'Planned', completion_rate: 'Completion rate', cancellation_rate: 'Cancellation rate',
      average_duration: 'Average duration', median_duration_display: 'Median duration', duration_flags: 'Out-of-range flags' }} />
    <div className="dashboard-grid">
      <Panel title="Corrective vs. planned by technician" action={<ViewActions name="technician" view="technician" params={params}/>}><EquipmentStack rows={data.summary} name="pm_technician" renderName={drill}
        fields={{ corrective: ['Corrective', '#ff7a00'], planned: ['Planned', '#2563eb'] }} /></Panel>
      <Panel title="Work order outcomes by technician" action={<ViewActions name="outcomes" view="technician" params={params}/>}><EquipmentStack rows={outcomes} name="name"
        renderName={drill} fields={fields} /></Panel>
    </div>
    <Panel title="Technician work orders" action={<ViewActions name="technician_detail" view="technician" params={params}/>}>
      <Grid id="work_order_id" rows={data.rows} columns={workOrderDetailColumns} />
      <Pager page={page} total={data.total} setPage={setPage} />
    </Panel>
  </>
}

function WorkOrderCategories({ path, filters, onExpired, activation }) {
  const [opened, setOpened] = useSectionLoad(activation)
  const [mode, setMode] = useState('Planned Maintenance')
  const [category, setCategory] = useState('')
  const [subcategory, setSubcategory] = useState('')
  const [limit, setLimit] = useState('20')
  const [page, setPage] = useState(1)
  const [summaryPage, setSummaryPage] = useState(1)
  const params = new URLSearchParams(filters)
  params.set('analysis', 'category')
  if (summaryPage > 1) params.set('summary_page', summaryPage)
  params.set('page', page)
  params.set('size', 25)
  if (mode) params.set('analysis_mode', mode)
  if (category) params.set('analysis_category', category)
  const exportPath = path + '?' + params + '&format=xlsx'
  if (subcategory) params.set('analysis_subcategory', subcategory)
  const { data, error } = useResource(opened ? path + '?' + params : null, onExpired)
  if (!opened) return <Button onClick={() => setOpened(true)}>Load category analysis</Button>
  if (!data) return <Pending error={error} />
  const { rows: categories, fields } = workOrderStacks(data.categories)
  const { rows: subcategories } = workOrderStacks(data.subcategories)
  const chooseCategory = value => { setCategory(value); setSubcategory(''); setPage(1) }
  const chooseSubcategory = value => { setSubcategory(value); setPage(1) }
  return <>
    <div className="filterbar">
      <Select label="Category work type" value={mode} options={[{ value: '', label: 'All work types' }, 'Planned Maintenance', 'Corrective']}
        onChange={value => { setMode(value); setCategory(''); setSubcategory(''); setPage(1); setSummaryPage(1) }} />
      <Select label="Top categories" value={limit} options={['10', '20', '50', 'All']} onChange={setLimit} />
      <Select label="Drill into category" value={category} options={[{ value: '', label: 'Choose category' }, ...categories.map(row => row.name)]}
        onChange={chooseCategory} />
      {category && <Select label="Optional subcategory drill-down" value={subcategory}
        options={[{ value: '', label: 'All subcategories' }, ...subcategories.map(row => row.name)]}
        onChange={chooseSubcategory} />}
    </div>
    <Panel title="Category overview" action={<ViewActions name="category" view="category" params={params}/>}><EquipmentStack rows={limit === 'All' ? categories : categories.slice(0, Number(limit))}
      name="name" fields={fields} renderName={name => <Button onClick={() => chooseCategory(name)}>{name}</Button>} /></Panel>
    {category && <>
      <div className="dashboard-grid">
        <Panel title="Subcategories" action={<ViewActions name="subcategories" view="category" params={params}/>}><EquipmentStack rows={subcategories} name="name" fields={fields}
          renderName={name => <Button onClick={() => chooseSubcategory(name)}>{name}</Button>} /></Panel>
        <Panel title="Line of service" action={<ViewActions name="services" view="category" params={params}/>}><EquipmentStack rows={workOrderStacks(data.services).rows} name="name" fields={fields} /></Panel>
      </div>
      <h3>All categories in the selected work type</h3><ViewActions name="summary" view="category" params={params}/>
      <Grid rows={data.summary} columns={{ category: 'Category', subcategory: 'Subcategory', service: 'Line of service',
        work_type_group: 'Work type', total: 'Work orders', completed: 'Completed', canceled: 'Canceled', open: 'Open',
        in_progress: 'In progress', technicians: 'Technicians' }} />
      {data.summary_total > 100 && <nav aria-label="Category summaries"><Pager page={summaryPage}
        total={data.summary_total} setPage={setSummaryPage} size={100} allowJump /></nav>}
      <h3>{subcategory || category} work orders</h3><ViewActions name="category_detail" view="category" params={params}/>
      {subcategory && <p>The workbook includes all subcategories in {category}.</p>}
      <Grid id="work_order_id" rows={data.rows} columns={workOrderDetailColumns} />
      <Pager page={page} total={data.total} setPage={setPage} />
      <OrderDownload data={data} path={exportPath}>Export category detail</OrderDownload>
    </>}
  </>
}

function WorkOrderImport({ path, onExpired, onImported }) {
  const [file, setFile] = useState(null)
  const [sheet, setSheet] = useState('')
  const [mapping, setMapping] = useState(null)
  const [preview, setPreview] = useState(null)
  const [digest, setDigest] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState(null)
  const [dirty, setDirty] = useState(false)
  useDraftGuard(() => dirty)
  async function upload(action) {
    if (!file || busy) return
    setBusy(true)
    setNotice(null)
    const params = new URLSearchParams({ name: file.name, sheet })
    if (action === 'preview') { setDigest(''); setDirty(true) }
    if (mapping) params.set('mapping', JSON.stringify(mapping))
    if (action !== 'preview') params.set('digest', digest)
    if (action === 'import') params.set('confirm', 'true')
    if (action === 'duplicates') params.set('format', 'duplicates')
    try {
      const options = { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file }
      if (action === 'duplicates') {
        const response = await fetch('/api/' + path + '?' + params, options)
        if (!response.ok) {
          const body = await response.json().catch(() => ({}))
          throw Object.assign(new Error(body.error || 'Could not download duplicate rows.'), { status: response.status })
        }
        const url = URL.createObjectURL(await response.blob())
        const link = document.createElement('a')
        link.href = url
        link.download = 'pm_work_order_duplicate_preview.xlsx'
        link.click()
        setTimeout(() => URL.revokeObjectURL(url), 1000)
        return
      }
      const result = await api(path + '?' + params, options)
      if (action === 'import') {
        setDigest('')
        setDirty(false)
        const outcome = result.baseline ? 'Baseline created. The next upload will show changes.'
          : `${result.changed_count} changes recorded. ${result.newly_closed_count} newly completed · ${result.newly_canceled_count} newly canceled.`
        setNotice({ text: `Imported ${result.work_order_count} work orders. ${outcome}` +
          (result.undo_available ? '' : ' Upload undo storage is unavailable in this workspace.') })
        onImported()
      } else {
        setPreview(result)
        setSheet(result.sheet)
        setMapping(result.mapping)
        setDigest(result.digest)
      }
    } catch (error) {
      if (error.status === 401) onExpired()
      else setNotice({ error: true, text: error.message })
    } finally { setBusy(false) }
  }
  const validation = preview?.validation
  const fieldLabel = key => preview.fields.find(field => field.key === key)?.label ?? key
  const tableColumns = { work_order_id: 'Work order', record_number: 'Record number', store_number: 'Store',
    created_at: 'Created', status: 'Source status', normalized_status: 'Status', category: 'Category',
    subcategory: 'Subcategory', line_of_service: 'Line of service', work_type: 'Work type',
    pm_technician: 'PM technician', closed_by: 'Closed by', actual_work_duration_minutes: 'Duration (minutes)',
    duration_status: 'Duration status' }
  return <details className="panel bi-detail" id="order-upload"><summary>Upload work-order workbook</summary>
    <div className="filterbar">
      <label className="select-control">Work-order Excel file<input type="file" accept=".xlsx" disabled={busy}
        onChange={event => { setDirty(!!event.target.files.length); setFile(event.target.files[0] ?? null); setSheet(''); setMapping(null); setPreview(null); setDigest(''); setNotice(null) }} /></label>
      {preview && <Select label="Work-order worksheet" disabled={busy} value={sheet} options={preview.sheets}
        onChange={value => { if (!busy) { setDirty(true); setNotice(null); setSheet(value); setMapping(null); setDigest('') } }} />}
      <Button disabled={!file || busy} onClick={() => upload('preview')}>{busy ? 'Processing…' : 'Validate work-order workbook'}</Button>
    </div>
    {preview && sheet === preview.sheet && <details><summary>Column mapping</summary>
      <div className="filterbar">{preview.fields.map(({ key, label }) => <Select key={key} label={label} disabled={busy} value={mapping?.[key] ?? ''}
        options={[{ value: '', label: 'No column' }, ...preview.columns]}
        onChange={value => { if (!busy) { setDirty(true); setNotice(null); setMapping(previous => ({ ...previous, [key]: value })); setDigest('') } }} />)}</div>
      {!!Object.keys(validation.ambiguous).length && <details><summary>Column mapping recommendations</summary>
        <Grid id="field" rows={Object.entries(validation.ambiguous).map(([key, recommendation]) => ({
          field: fieldLabel(key), recommended: recommendation.recommended,
          alternatives: (recommendation.other_candidates ?? []).join(', '),
        }))} columns={{ field: 'Field', recommended: 'Strongest header match', alternatives: 'Other possible columns' }} />
      </details>}
    </details>}
    {digest && <Panel title="Work-order validation preview">
      {preview.previous_upload && <p>Comparing against upload #{preview.previous_upload}.</p>}
      {preview.same_worksheet && <p role="alert">This file and worksheet match the latest upload.
        Importing again creates another history entry. Check the mapping before continuing.</p>}
      <div className="import-counts">{[
        ['Rows', validation.rows], ['Unique work orders', validation.unique_work_orders],
        ['Duplicate rows', validation.duplicate_row_count], ['Repeated work order IDs', validation.duplicate_unique_work_order_ids],
        ['Missing IDs', validation.missing_work_order_ids], ['Missing or invalid durations', validation.missing_or_invalid_durations],
      ].map(([label, count]) => <span key={label}><b>{count.toLocaleString()}</b>{label}</span>)}</div>
      <p className="bi-note">Missing or invalid · {validation.invalid_created_dates} creation dates · {validation.invalid_work_start_dates} start times · {validation.invalid_work_end_dates} end times · {validation.missing_stores} store numbers. Numeric durations use minutes. Include units for seconds or hours.</p>
      {!!Object.keys(validation.ambiguous).length && <p role="status">Several columns may match. Verify the mapping recommendations above before importing.</p>}
      {validation.duplicate_row_count>0 && <p role="status">One row is kept per order. Rows with a status take priority, then those with a duration. Ties use the first row. Check duplicate details for conflicting assignments or equipment.</p>}
      <p>Previewing {preview.rows.length} of {validation.rows.toLocaleString()} rows</p>
      {validation.missing_required.length > 0 && <p role="alert">Required mappings: {validation.missing_required.map(fieldLabel).join(', ')}</p>}
      {validation.mapping_errors.map(error => <p role="alert" key={error}>{error}</p>)}
      {validation.unrecognized_statuses.length > 0 && <p>Grouped as Other: {validation.unrecognized_statuses.join(', ')}</p>}
      <Grid rows={preview.rows} columns={tableColumns} />
      {preview.duplicates.length > 0 && <details><summary>Duplicate work order preview<SectionHint title="Duplicate work order preview"/></summary>
        <p>Showing {preview.duplicates.length} of {preview.duplicate_preview_count} duplicate work-order rows.</p>
        <Grid rows={preview.duplicates} id="source_row_number" columns={{ source_row_number: 'Workbook row', ...tableColumns, short_description: 'Description' }} />
        <Button icon={Download} disabled={busy} onClick={() => upload('duplicates')}>Download duplicate preview</Button></details>}
      <Button variant="primary" disabled={busy || !validation.can_import} onClick={() => upload('import')}>Import and compare work orders</Button>
    </Panel>}
    {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.text}</p>}
  </details>
}

function WorkOrderDurationRules({ path, onExpired, activation }) {
  const [loaded, setLoaded] = useSectionLoad(activation)
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState(null)
  const { data, error } = useResource(loaded ? path + '?rev=' + revision : null, onExpired, true)
  const [dirty, setDirty] = useState(false)
  useDraftGuard(() => dirty)
  const fields = { rule_name: 'Rule name', category: 'Category', subcategory: 'Subcategory',
    line_of_service: 'Line of service', work_type: 'Work type', short_description_pattern: 'Short-description contains',
    min_minutes: 'Minimum minutes', max_minutes: 'Maximum minutes' }
  if (!loaded) return <Button onClick={() => setLoaded(true)}>Load duration rules</Button>
  if (!data) return <Pending error={error} />
  async function save(event) {
    event.preventDefault()
    const form = event.currentTarget
    const values = Object.fromEntries(new FormData(form))
    for (const key of ['min_minutes', 'max_minutes']) values[key] = values[key] ? Number(values[key]) : null
    setBusy(true)
    setNotice(null)
    try {
      await post(path, values)
      form.reset()
      setDirty(false)
      setRevision(previous => previous + 1)
      setNotice({ text: 'Duration rule saved. Re-import the current report to apply it to existing work orders.' })
    } catch (error) {
      if (error.status === 401) onExpired()
      else setNotice({ error: true, text: error.message })
    } finally { setBusy(false) }
  }
  return <>
    {error && <p role="alert">{error}</p>}
    <Panel title="Active duration rules"><Grid id="id" rows={data} columns={{ id: 'Rule ID', ...fields }} /></Panel>
    <form onChange={() => { setDirty(true); setNotice(null) }} onSubmit={save}
      onReset={() => { setDirty(false); setNotice(null) }}>
      <h3>Add a duration rule</h3>
      <div className="filterbar">{Object.entries(fields).map(([key, label]) => <label className="select-control" key={key}>{label}
        <input name={key} type={key.endsWith('_minutes') ? 'number' : 'text'} required={key === 'rule_name'}
          min={key.endsWith('_minutes') ? 0 : undefined} step="any" disabled={busy} /></label>)}</div>
      <label className="select-control">Rule notes<textarea name="notes" maxLength={4000} disabled={busy} /></label>
      <Button type="submit" variant="primary" disabled={busy}>{busy ? 'Saving…' : 'Save duration rule'}</Button>
      {dirty && <Button type="button" disabled={busy} onClick={event => {
        if (window.confirm('Discard unsaved duration rule?')) event.currentTarget.form.reset()
      }}>Clear duration rule</Button>}
    </form>
    {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.text}</p>}
  </>
}

const WorkOrderChangeCharts = lazy(() => import('./WorkOrderChangeCharts'))
const WorkOrderOverviewCharts = lazy(() => import('./WorkOrderChangeCharts').then(module => ({ default: module.WorkOrderOverviewCharts })))

function WorkOrderChanges({ path, run, loaded, onLoad, onClearRun, onExpired }) {
  const [types, setTypes] = useState(run?.closures?['NEWLY_COMPLETED']:null)
  const [page, setPage] = useState(1)
  const params = new URLSearchParams({ page })
  if (run) params.set('run', run.id)
  if (types === null && !run) params.set('default_event_type', 'completed')
  for (const type of types ?? []) params.append('event_type', type)
  const query = path + '?' + params
  const { data, error } = useResource(loaded ? query : null, onExpired)
  if (!loaded) return <Button onClick={onLoad}>Load daily changes</Button>
  if (!data) return <Pending error={error} />
  const selectedTypes = data.selected_types
  return <>
    <ViewActions name="changes" view="changes" params={params}/>
    <p>When the workbook has no closing timestamp, the date shows when the completed or canceled status was first observed.</p>
    <div className="filterbar">
      {run && <><span>Upload #{run.id} · {run.original_filename}</span><Button onClick={onClearRun}>Show all uploads</Button></>}
      <label className="select-control">Event types
        <select aria-label="Work-order event types" multiple value={selectedTypes} onChange={event => {
          setTypes(Array.from(event.target.selectedOptions, option => option.value)); setPage(1)
        }}>{data.types.map(type => <option key={type} value={type}>{type.replaceAll('_', ' ')}</option>)}</select>
      </label>
      {selectedTypes.length > 0 && <Button onClick={() => { setTypes([]); setPage(1) }}>Clear event filters</Button>}
      {data.total > 0 && <a className="button secondary" href={'/api/' + query + '&format=xlsx'}>
        <Download size={16} />Export daily changes</a>}
    </div>
    {data.total ? <Suspense fallback={<Pending />}><WorkOrderChangeCharts daily={data.daily} technicians={data.technicians} /></Suspense>
      : <p className="empty">No change events match this view. Changes are recorded after the baseline upload.</p>}
    <Grid rows={data.rows.map(row => ({ ...row, detected_at: new Date(row.detected_at + 'Z').toLocaleString() }))}
      columns={{ detected_at: 'Detected at', upload_run_id: 'Upload', work_order_id: 'Work order', store_number: 'Store',
        pm_technician: 'PM technician', event_type: 'Change', field_name: 'Field', previous_value: 'Previous value', new_value: 'New value' }} />
    <Pager page={page} total={data.total} setPage={setPage} />
  </>
}

function ReversedUploads({ path, onExpired }) {
  const [page, setPage] = useState(1)
  const url = path + '?archive=reversed'
  const { data, error } = useResource(url + '&page=' + page, onExpired)
  if (!data) return <Pending error={error} />
  if (!data.total) return <p>No reversed uploads in this workspace.</p>
  return <>
    <p>These files preserve the order register at reversal and the changes from that upload. They are excluded from active reporting.</p>
    <Grid id="id" rows={data.rows.map(row => ({ ...row, archived: new Date(row.archived + 'Z').toLocaleString() }))}
      columns={{ run:'Upload', filename:'Workbook', archived:'Reversed', orders:'Saved orders', events:'Changes' }}
      action={row => <div className="download-row">{['run','orders','events'].map(section => {
        const parts = section === 'run' ? 1 : Math.ceil(row[section] / data.size)
        return Array.from({length:parts}, (_, i) => <a key={section+i} className="button secondary"
          href={'/api/' + url + '&format=xlsx&id=' + row.id + '&section=' + section + '&page=' + (i+1)}>
          <Download size={16} />{section === 'run' ? 'Summary' : section === 'orders' ? 'Orders' : 'Changes'} #{row.run}
          {parts > 1 && ' · Part ' + (i+1)}</a>)
      })}</div>} />
    <Pager page={page} total={data.total} setPage={setPage} />
  </>
}

function WorkOrderHistory({ path, onExpired, onReview, activation }) {
  const [loaded, setLoaded] = useSectionLoad(activation)
  const [archives, setArchives] = useState(false)
  const [page, setPage] = useState(1)
  const { data, error } = useResource(loaded ? path + '?page=' + page : null, onExpired)
  if (!loaded) return <Button onClick={() => setLoaded(true)}>Load upload history</Button>
  if (!data) return <Pending error={error} />
  return <>
    <ViewActions name="history"/>
    <p>Upload history shows run summaries. Original workbooks are discarded after processing.</p>
    <Button aria-expanded={archives} onClick={() => setArchives(!archives)}>{archives ? 'Hide reversed uploads' : 'Review reversed uploads'}</Button>
    {archives && <ReversedUploads path={path} onExpired={onExpired} />}
    <Grid id="id" rows={data.rows.map(row => ({ ...row, uploaded_at: new Date(row.uploaded_at + 'Z').toLocaleString() }))}
      action={run => <Button onClick={() => onReview(run)}>Review changes for upload {run.id}</Button>}
      columns={{ id: 'Run', uploaded_at: 'Uploaded', uploaded_by: 'Uploaded by', original_filename: 'Workbook',
        worksheet_name: 'Sheet', row_count: 'Rows', work_order_count: 'Work orders', new_count: 'New', changed_count: 'Changed',
        newly_closed_count: 'Newly closed', newly_canceled_count: 'Newly canceled', validation_status: 'Status', notes: 'Notes' }} />
    <Pager page={page} total={data.total} setPage={setPage} />
    {data.total > 0 && <a className="button secondary" href={'/api/' + path + '?format=xlsx'}>
      <Download size={16} />Export upload history</a>}
  </>
}

function EquipmentDataset({ snapshots, selected, onSelect, results }) {
  const recent = [...snapshots].sort((a, b) => b.id - a.id)
  const cycles = [...new Set(recent.map(row => row.cycle))].sort().reverse()
  const series = row => JSON.stringify([row.scope, row.label])
  const candidates = recent.filter(row => row.cycle === selected.cycle)
  const scopes = new Map(candidates.map(row => [series(row), row.scope + ' · ' + row.label]))
  const comparable = snapshots.filter(row => row.cycle === selected.cycle && series(row) === series(selected))
  function activate(cycle, dataset) {
    const key = dataset || series(recent.find(row => row.cycle === cycle))
    onSelect(String(snapshots.find(row => row.cycle === cycle && series(row) === key).id))
  }
  return <Panel id="equipment-dataset" className="bi-detail" title="Reporting snapshot" action={<Button onClick={() => {
    results?.focus({ preventScroll: true })
    results?.scrollIntoView({ block: 'center' })
  }} disabled={!results}>Jump to results</Button>}>
    <div className="filterbar">
      <Select label="Reporting cycle" value={selected.cycle} options={cycles} onChange={cycle => activate(cycle)} />
      <Select label="Dataset scope" value={series(selected)} options={[...scopes].map(([value, label]) => ({ value, label }))}
        onChange={key => activate(selected.cycle, key)} />
      <Select label="Snapshot" value={String(selected.id)} onChange={onSelect} options={comparable.map((row, index) => ({
        value: String(row.id), label: row.date + ' · #' + row.id + (index === 0 ? ' · Active' : ' · Historical'),
      }))} />
    </div>
    <p>{selected.work_orders.toLocaleString()} work orders · {selected.file} · Imported by {selected.imported_by || 'unknown'}</p>
    {(selected.cycle!==recent[0].cycle || series(selected)!==series(recent[0])) &&
      <Button onClick={()=>onSelect('')}>Open latest dataset</Button>}
    {selected.id !== comparable[0].id && <Button onClick={() => onSelect(String(comparable[0].id))}>Return to active snapshot</Button>}
  </Panel>
}

const ReportingSchedule = React.createContext(null)

// Clear dependent filters before a new schedule request can use the previous selection.
function useReportingSchedule(reset, population) {
  const selection = React.useContext(ReportingSchedule)
  const source = selection[0]
  const [previous, setPrevious] = useState({ source, population })
  if (previous.source !== source || previous.population !== population) {
    setPrevious({ source, population })
    reset(previous.source !== source)
  }
  return selection
}

function useProgressRuns(workspace, snapshot, onExpired, includeHistory=false) {
  const {data, error} = useResource(workspace ? 'workspaces/' + workspace + '/published-schedules' : null, onExpired)
  const cycle = snapshot.cycle.replace('-H',' H')
  const period = day => day.slice(0,4) + (Number(day.slice(5,7)) <= 6 ? ' H1' : ' H2')
  const runs = data?.filter(r => (includeHistory || r.status.trim().toLowerCase() === 'published') &&
    r.cycle_start && r.cycle_end && period(r.cycle_start) <= cycle && cycle <= period(r.cycle_end))
  return {runs, error, cycle}
}

function ScheduleProgressLink({ workspace, snapshot, navigate, onExpired, imported, report, preferred }) {
  const [id, setId] = useState('')
  const {runs,error,cycle} = useProgressRuns(workspace,snapshot,onExpired)
  if (!runs) return <Pending error={error} />
  if (!runs.length) return <p>No published PMT schedule for {cycle}.</p>
  const run = [id,preferred].find(value => runs.some(r=>String(r.id)===value)) || String(runs[0].id)
  return <div className="filterbar">
    <Select label="Progress schedule" value={run} onChange={setId}
      options={runs.map(r => ({value:String(r.id), label:'#' + r.id + ' · ' + r.run_name}))} />
    <Button onClick={() => navigate('Published schedules', run, {route:{progress:true, report, snapshot:String(snapshot.id)}})}>{imported ? 'View remaining schedule' : 'Show on schedule map'}</Button>
  </div>
}

export function EquipmentReporting({ keepView, workspace, onExpired, initial, rememberView, navigate }) {
  const enabled = useEnabled()
  const [receipt, setReceipt] = useState(null)
  const [byCycle, setByCycle] = useState({})
  const [results, setResults] = useState(null)
  const base = 'workspaces/' + workspace + '/equipment'
  const [revision, setRevision] = useState(0)
  const [referenceRevision, setReferenceRevision] = useState(0)
  const [referencePending, setReferencePending] = useState(false)
  const [referenceBusy, setReferenceBusy] = useState(false)
  const [importing, setImporting] = useState(false)
  useDraftGuard(() => referencePending)
  const [settingsRevision, setSettingsRevision] = useState(0)
  const { data, error } = useResource(base + "?rev=" + revision, onExpired)
  const [preset, setPreset] = useState(initial)
  const [selected, setSelected] = useState(initial?.snapshot || '')
  function selectSnapshot(id) {
    if (referenceBusy || importing) return
    if (referencePending && !window.confirm('Discard unsaved reporting reference and switch snapshots?')) return
    setReferencePending(false)
    activateSnapshot(id)
  }
  function activateSnapshot(id) {
    setPreset(null)
    setSelected(id)
  }
  const recent = data?.reduce((latest, row) => !latest || row.id > latest.id ? row : latest, null)
  const snapshot = selected ? data?.find(row => String(row.id) === String(selected))
    : data?.find(row => row.cycle === recent.cycle && row.scope === recent.scope && row.label === recent.label)
  useEffect(()=>{
    if(data && !snapshot) rememberView?.('')
  },[data,snapshot,rememberView])
  return <>
    <div className="bi-head"><h1>Equipment Reporting</h1>
      <div className="filterbar">
        {snapshot && <Button onClick={()=>jumpTo('equipment-overview')}>Filter results</Button>}
        <Button onClick={()=>jumpTo('equipment-import')}>Upload report</Button>
        {snapshot && <Button onClick={()=>jumpTo('equipment-reports')}>Export reports</Button>}
      </div>
    </div>
    {!data ? <Pending error={error} /> : snapshot ? <>
      <ReportingSchedule.Provider value={[byCycle[snapshot.cycle] || '', value =>
        setByCycle(previous => ({ ...previous, [snapshot.cycle]: value }))]}>
        <EquipmentSnapshot resultsRef={setResults} keepView={keepView} workspace={workspace} navigate={enabled('Published schedules') ? navigate : null} imported={receipt?.id === snapshot.id} referenceRevision={referenceRevision} key={snapshot.id + ':' + settingsRevision} base={base} snapshot={snapshot} snapshots={data}
          onExpired={onExpired} initial={preset} rememberView={rememberView}>
      <EquipmentDataset results={results} snapshots={data} selected={snapshot} onSelect={selectSnapshot} />
      {receipt?.id === snapshot.id && receipt.stores && <div role="status">
        <p>Reported stores · {receipt.stores.Complete || 0} finished · {receipt.stores['Partly complete'] || 0} partly complete · {receipt.stores['No completions'] || 0} still to start · {receipt.stores['Check evidence'] || 0} need evidence · {receipt.stores['No applicable work'] || 0} without eligible work</p>
        {receipt.previous ? <Button onClick={() => {
          const history = document.getElementById('equipment-history')
          if (history) { history.open = true; history.scrollIntoView() }
        }}>Compare with previous report</Button> : <p>First report in this series establishes a baseline.</p>}
      </div>}
      {enabled('Published schedules') && enabled('Carryover & Backlog') && <Suspense fallback={<Pending />}>
        <FinalEquipmentReview navigate={navigate} key={'review-' + snapshot.id} workspace={workspace} onExpired={onExpired} snapshot={snapshot} />
      </Suspense>}
        </EquipmentSnapshot>
        {/* A settings refresh rebuilds the results. Keep the file input until the snapshot changes. */}
        <EquipmentReferenceImport key={base + '/' + snapshot.id} path={base + '/' + snapshot.id + '/reference'} cycle={snapshot.cycle}
          importing={importing} setPending={setReferencePending} setBusy={setReferenceBusy} busy={referenceBusy}
          onExpired={onExpired} onSaved={() => setReferenceRevision(value => value + 1)} />
      </ReportingSchedule.Provider>
    </> : selected && data.length ? <>
      <p role="alert">The selected reporting snapshot is no longer available.</p>
      <Button onClick={() => selectSnapshot('')}>Open latest snapshot</Button>
    </> : <Panel title="Reporting snapshots"><p className="empty">No equipment reporting snapshots are available in this workspace.</p></Panel>}
    <EquipmentImport canImport={!referenceBusy && !referencePending} setImporting={setImporting} path={base + "/import"} onExpired={onExpired} onImported={result => {
      if (!result.created) return
      setReceipt(result)
      if (!result.historical) activateSnapshot(String(result.id))
      setRevision(value => value + 1)
    }} />
    <details className="panel"><summary>Equipment reporting settings</summary>
      <EquipmentSettings path={base + '/settings'} onExpired={onExpired} onSaved={() => setSettingsRevision(value => value + 1)} />
    </details>
  </>
}

function EquipmentSettings({ path, onExpired, onSaved }) {
  const [load, setLoad] = useState(0)
  const [draft, setDraft] = useState(null)
  const [message, setMessage] = useState(null)
  const [busy, setBusy] = useState(false)
  const { data, error } = useResource(load ? path + '?load=' + load : null, onExpired)
  const [saved, setSaved] = useState(null)
  const baseline = saved ?? data
  const form = draft ?? baseline
  const dirty = draft && Object.keys(draft.values).some(key => draft.values[key] !== baseline.values[key])
  useDraftGuard(() => dirty)
  function update(key, value) {
    setMessage(null)
    setDraft({ ...form, values: { ...form.values, [key]: value } })
  }
  function reload() {
    if (dirty && !window.confirm('Discard unsaved reporting settings and reload saved values?')) return
    setDraft(null)
    setSaved(null)
    setMessage(null)
    setLoad(value => value + 1)
  }
  async function save(event) {
    event.preventDefault()
    setBusy(true)
    setMessage(null)
    try {
      const result = await post(path, { revision: form.revision, values: form.values })
      setSaved(result)
      setDraft(null)
      setMessage({ text: 'Reporting settings saved.' })
      onSaved()
    } catch (error) {
      if (error.status === 401) onExpired()
      else setMessage({ error: true, text: error.message })
    } finally { setBusy(false) }
  }
  if (!load) return <p><Button onClick={() => setLoad(1)}>Load reporting settings</Button></p>
  if (!form) return <Pending error={error} />
  return <form onSubmit={save}>
    <div className="filterbar">{Object.entries(form.numeric).map(([key, [label, min, max]]) =>
      <label key={key} className="select-control">{label}
        <input type="number" min={min} max={max} step="any" required value={form.values[key] ?? ''} disabled={busy}
          onChange={event => update(key, event.target.value === '' ? '' : event.target.valueAsNumber)} />
      </label>)}</div>
    <div className="dashboard-grid">
      {Object.entries({ vendors: 'Approved vendor patterns, one per line',
        aliases: 'Schedule name aliases, one Scheduled Name = Reported Name per line',
        assignee_classifications: 'Assignee overrides, one Reported Name = Classification per line' }).map(([key, label]) =>
        <label className="select-control" key={key}>{label}
          <textarea rows={4} value={form.values[key]} disabled={busy} onChange={event => update(key, event.target.value)} />
        </label>)}
    </div>
    <p>Assignee classifications: {form.classifications.join(', ')}.</p>
    <div className="filterbar">
      <Button type="submit" variant="primary" disabled={busy}>{busy ? 'Saving…' : 'Save reporting settings'}</Button>
      <Button type="button" disabled={busy} onClick={reload}>Reload reporting settings</Button>
    </div>
    {message && <p role={message.error ? 'alert' : 'status'}>{message.text}</p>}
  </form>
}

function completionTone(value, [green, yellow, orange]) {
  if (value == null) return 'gray'
  if (value >= green) return 'mint'
  if (value >= yellow) return 'yellow'
  return value >= orange ? 'orange' : 'red'
}
const ranks = { 'Highest completion': 'completion', 'Lowest completion': 'completion', 'Largest workload': 'eligible', 'Most outstanding': 'open' }
function rankEquipment(rows, field, order) {
  const metric = ranks[order]
  const direction = order === 'Lowest completion' ? 1 : -1
  return [...rows].sort((a, b) => Number(a[metric] == null) - Number(b[metric] == null) ||
    direction * (a[metric] - b[metric]) || b.eligible - a.eligible || (a[field] || '').localeCompare(b[field] || ''))
}
const EquipmentStatusChart = lazy(() => import('./dashboardCharts').then(module => ({ default: module.EquipmentStatusChart })))
function EquipmentComparisonSummary({ data }) {
  const number = value => value == null ? '—' : value.toLocaleString(undefined, { maximumFractionDigits: 2 })
  const { asm_rank: rank, insight } = data
  return <Panel title="Workload and completion" action={<ViewActions name="comparisons"/>}>
    <Grid id="scope" rows={data.comparisons.map(row => ({ ...row,
      completion: row.completion == null ? '—' : number(row.completion * 100) + '%',
      workload: number(row.workload), open_per_tech: number(row.open_per_tech),
    }))} columns={{ scope: 'Population', completion: 'Completion', workload: 'Workload', open_per_tech: 'Open per tech' }} />
    {rank && <p>ASM completion rank <strong>{number(rank.completion_rank)}</strong> · Workload rank <strong>{number(rank.workload_rank)}</strong> · {rank.insight}</p>}
    {insight && <p>{insight.description}. Compared with the authorized population, workload is {number(Math.abs(insight.workload * 100))}%
      {insight.workload >= 0 ? ' above' : ' below'} average and the completion difference is {number(insight.points)} points.</p>}
  </Panel>
}

function EquipmentDefinitions({ data }) {
  const { benchmarks: values, criteria } = data
  const number = value => value == null ? '—' : value.toLocaleString(undefined, { maximumFractionDigits: 3 })
  const rate = value => value == null ? '—' : number(value * 100) + '%'
  return <details className="panel">
    <summary>Benchmarks and calculation definitions</summary>
    <p>The benchmark includes all authorized teams for the selected equipment and status. Schedule references never change operational PMT schedules.</p>
    <Grid rows={[{ ...values, completion: rate(values.completion), workload: number(values.workload),
      median_workload: number(values.median_workload), open_per_tech: number(values.open_per_tech) }]}
      columns={{ total: 'Work orders', closed: 'Closed complete', open: 'Open', accepted: 'Accepted', wip: 'In progress',
        cancelled: 'Cancelled', unknown: 'Unmapped', completion: 'Completion', technicians: 'Technicians', workload: 'Average workload',
        open_per_tech: 'Open per technician', stores: 'Stores', named_asms: 'Named ASMs', median_workload: 'Median workload' }} />
    <ul>
      <li>Completion divides closed complete orders by accepted, in-progress and closed complete orders combined. Cancelled and unmapped statuses are separate.</li>
      <li>Workload counts eligible orders assigned to identifiable people. Each contributing technician counts once. Open work includes accepted and in-progress orders.</li>
      <li>Benchmark completions apply the authorized completion rate to the selected eligible workload. Differences are in percentage points.</li>
      <li>Ties share a rank. Schedule completion uses weighted, distinct work orders. Unmatched stores appear separately.</li>
    </ul>
    <p>Heavy workload ≥ {rate(criteria.heavy)} · Low workload ≤ {rate(criteria.low)} · Material difference {number(criteria.gap * 100)} points</p>
  </details>
}

const equipmentSections = {
  overview: 'Overview', team: 'Team & technician analysis', performance: 'Performance comparison',
  planned: 'Schedule & store progress', incomplete: 'Incomplete stores & work orders',
  outstanding: 'Outstanding equipment', import: 'Import workbook', reports: 'Generate reports',
  history: 'Snapshot comparison', references: 'Schedule references', orders: 'Work orders', help: 'Help & build',
}

function useSectionLoad(activation, loaded = false) {
  const state = useState(loaded)
  const setLoaded = state[1]
  useEffect(() => { if (activation) setLoaded(true) }, [activation, setLoaded])
  return state
}

function EquipmentSnapshot({ children, resultsRef, keepView, workspace, navigate, imported, referenceRevision, base, snapshot, snapshots, onExpired, initial, rememberView }) {
  const [jump, setJump] = useState(null)
  const comparison = useRef(initial?.comparison)
  const landing = useRef(Object.hasOwn(equipmentSections,initial?.view) ? initial.view : '')
  function visit(section, comparisonTech) {
    const target = document.getElementById('equipment-' + section)
    if (!target) return
    if (target.tagName === 'DETAILS') target.open = true
    setJump({ section, comparisonTech, filters, overviewTech })
    const heading = target.querySelector('summary') || target
    heading.focus({ preventScroll: true })
    heading.scrollIntoView({ block: 'center' })
  }
  const [filters, setFilters] = useState(initial?.filters || {})
  const [overviewTech, setOverviewTech] = useState(initial?.overviewTech || '')
  const [assignee, setAssignee] = useState(initial?.technician || '')
  const [orderScope, setOrderScope] = useState(initial?.openOnly?'open':'all')
  const openOnly=orderScope==='open'
  const setOpenOnly=value=>setOrderScope(value?'open':'all')
  const [stores,setStores]=useState([])
  const [wide,setWide]=useState(false)
  const [prior,setPrior]=useState(null)
  const grouping=useState('Equipment')
  const ordersPanel = useRef(null)
  const [dispatch, setDispatch] = useState(initial?.dispatchMonth || '')
  const focusOrders = useRef(Boolean(initial?.order || initial?.technician || initial?.dispatchMonth))
  function resetOrders() {
    setStores([])
    setDispatch('')
    setAssignee('')
    setOpenOnly(false)
    setPage(1)
  }
  const [schedule, chooseSchedule] = React.useContext(ReportingSchedule)
  const [population, setPopulation] = useState('Partially completed stores only')
  const choices = useResource(base + '/' + snapshot.id + '/sources?rev=' + referenceRevision, onExpired)
  const selectedRun = choices.data?.find(row => row.value === schedule) || (!schedule && choices.data?.[0])
  const [release, setRelease] = useState(null)
  const [storeLookup, setStoreLookup] = useState(null)
  const [reportPreset, setReportPreset] = useState(null)
  const reportPanel = useRef(null)
  const [text, setText, query] = useSearch(initial?.order)
  const [page, setPage] = useState(1)
  const [rank, setRank] = useState('Highest completion')
  const releaseFilters = release ? { release_month: release.month, reported_technician: release.technician } : dispatch ? { dispatch_month: dispatch } : {}
  const orderFilters = { order_store:stores.join(','), order_technician: assignee, order_scope: orderScope }
  const scope = { ...filters, ...(overviewTech && { technician: overviewTech }) }
  useEffect(()=>{
    rememberView?.(jump?.section || landing.current || 'overview', undefined, {snapshot:String(snapshot.id), report:scope})
  },[rememberView,snapshot.id,jump,filters,overviewTech])
  const scheduleFilters = { ...filters, ...(overviewTech && { overview_technician: overviewTech }) }
  const root = base + '/' + snapshot.id + '?'
  const [defaults, setDefaults] = useState(() => ({ ...orderFilters, ...releaseFilters }))
  // An aborted HTTP request still leaves the server analyzing the full snapshot.
  // Resolve the schedule once before asking for the overview. On a source error
  // the existing warning stays visible and the workbook can still be reviewed.
  const overview = useResource(choices.pending ? null : root + new URLSearchParams({
    ...scope, ...defaults, source:selectedRun?.value || 'none', rev:referenceRevision,
  }), onExpired, true)
  const { data, error } = overview
  const pending = choices.pending || overview.pending
  const separateOrders = stores.length>0 || release || query || page !== 1 || defaults.order_technician !== assignee || defaults.order_scope !== orderFilters.order_scope || (defaults.dispatch_month || '') !== dispatch
  const register = useResource(separateOrders && !pending && !error ? root + new URLSearchParams({
    ...scope, ...releaseFilters, ...orderFilters, q: query, page, orders_only: 1,
  }) : null, onExpired)
  const orders = pending || text !== query ? null : separateOrders ? register.data : data
  useEffect(()=>{
    if (!data || pending || error || !landing.current) return
    const section = landing.current
    landing.current = ''
    comparison.current = null
    if (section!=='overview') visit(section)
  },[data,pending,error])
  useEffect(() => {
    if (data && !pending && focusOrders.current && ordersPanel.current) {
      focusOrders.current = false
      document.getElementById('equipment-records')?.scrollIntoView({block:'start'})
      ordersPanel.current.focus({preventScroll:true})
    }
  }, [data, pending, stores, openOnly, assignee])
  if (error) return <div role="alert" className="panel">{error} <Button onClick={() => selectScope({})}>Clear filters</Button></div>
  const fields = { director: 'Director', rsm: 'RSM', asm: 'ASM', equipment: 'Equipment' }
  function selectScope(scope, technician = '') {
    setPrior(null)
    resetOrders()
    setStoreLookup(null)
    setDefaults({ order_technician: '', order_scope: 'all' })
    setJump(null)
    setOverviewTech(technician)
    setRelease(null)
    setReportPreset(null)
    setText('')
    setFilters(Object.fromEntries(Object.entries(scope).filter(([, value]) => value)))
  }
  function drill(key, name, outstanding) {
    if (key === 'technician') {
      setAssignee(name)
      setDispatch('')
      setRelease(null)
      setText('')
      setPage(1)
    } else selectScope({ ...filters, [key]: name }, overviewTech)
    setOpenOnly(outstanding)
    if (outstanding || key === 'technician') ordersPanel.current?.focus()
  }
  function lookup(number, source) {
    setStoreLookup({ number, source, equipment: filters.equipment, status: filters.status })
  }
  function inspect({store,technician,equipment,status,open=false,rate}={}) {
    selectScope({...filters,equipment:equipment||filters.equipment,status:status||filters.status},overviewTech)
    setPrior({filters,overviewTech})
    if(store)setStores([store])
    if(technician)setAssignee(technician)
    setOrderScope(rate||(open?'open':'all'))
    focusOrders.current=true
    requestAnimationFrame(()=>jumpTo('equipment-records'))
  }
  function back(){
    if(prior)selectScope(prior.filters,prior.overviewTech)
    setPrior(null)
    jumpTo('equipment-results')
  }
  const totals=data?.totals
  function ranked(key,name) {
    return {name,rows:data.summary[key].filter(r=>r.open && r[key]).map(r=>({name:r[key],total:r.open}))
      .sort((a,b)=>b.total-a.total||a.name.localeCompare(b.name)), open:value=>inspect({[key]:value,open:true})}
  }
  return <>
    {data && <div ref={resultsRef} id="equipment-results" className="bi-box bi-detail" tabIndex={-1}>
      <div className="bi-caption" aria-live="polite">
        {pending ? 'Updating reporting scope…' : <>
          <b>{snapshot.label || snapshot.scope} · {snapshot.cycle} · As of {snapshot.date}</b>
          <span>{snapshot.file} · Imported {snapshot.imported_at?.replace('T',' ').slice(0,16)||'date unavailable'}</span>
          <button className="bi-link" onClick={()=>jumpTo('equipment-dataset')}>Change snapshot</button>
        </>}
      </div>
      {!pending && <>
        <Tokens items={Object.entries(scope).filter(([,v])=>v).map(([k,v])=>[
          (fields[k]|| (k==='technician'?'Technician':'Status'))+' · '+v,
          ()=>selectScope({...filters,[k]:''},k==='technician'?'':overviewTech)
        ])} clear={()=>selectScope({})}/>
        <Measures items={[
          {title:'Completion',value:percent(totals.closed,totals.eligible),tone:'good',note:count(totals.closed)+' of '+count(totals.eligible)+' eligible',ratio:totals.completion,
            help:metricTopics.Completion,action:totals.eligible?()=>inspect({rate:'eligible'}):null},
          {title:'Total work orders',value:totals.total,help:metricTopics['Total work orders'],note:'All statuses',action:()=>inspect()},
          {title:'Closed complete',value:totals.closed,note:'Reported closed',tone:'good',
            action:totals.closed?()=>inspect({status:'Closed Complete'}):null},
          {title:'Outstanding',value:totals.open,tone:'watch',note:'Accepted + in progress',action:totals.open?()=>inspect({open:true}):null},
          {title:'Unique stores',value:totals.stores,note:'Reported locations',action:()=>inspect()},
          {title:'Excluded from rate',value:totals.other,action:totals.other?()=>inspect({rate:'excluded'}):null,note:totals.cancelled+' cancelled · '+totals.unknown+' other',help:['Cancelled and unrecognized statuses are outside the eligible order count.','30']}
        ]}/>
        {!totals.total ? <p role="status">No equipment orders match the current selection.</p> :
          totals.open>0?<><Insight action={()=>inspect({open:true})} label="See outstanding">
            <b>{data.open_stores} {data.open_stores===1?'store has':'stores have'} outstanding equipment work.</b> Review unfinished stores before proposing carryover.
          </Insight>
          <div className="bi-pair">
            <Breakdown title="Open orders by store" groups={[{name:'Stores',rows:data.open_leaders,prefix:'Store ',note:'Up to six busiest locations',open:store=>inspect({store,open:true})}]} limit={4}/>
            <Breakdown title="Outstanding work" grouping={grouping} groups={[ranked('equipment','Equipment'),ranked('technician','Technician')]} limit={4} empty="No named groups. Open all outstanding orders to check assignments."/>
          </div></>:<p>No accepted or in-progress orders in this selection.</p>}
        {data.ambiguous_orders>0 && <p role="status">{data.ambiguous_orders} orders have an ambiguous assignee. Check the workbook before attributing them to an employee.</p>}
      </>}
    </div>}
    {children}
    <Panel className="bi-detail" title="Reporting scope">{data ? <div className="filterbar" id="equipment-overview" tabIndex={-1}>
    {Object.entries(fields).map(([key, label], index) => <Select key={key} label={label} value={filters[key] ?? ''} options={[{ value: '', label: 'All' }, ...data.filters[key].filter(Boolean)]} onChange={value => {
      if (key === 'equipment') selectScope({ ...filters, equipment: value }, overviewTech)
      else selectScope({ ...Object.fromEntries(Object.entries(filters).filter(([name]) => Object.keys(fields).indexOf(name) < index)),
        equipment: filters.equipment, status: filters.status, [key]: value })
    }} />)}
    <Select label="Overview technician" value={overviewTech} options={[{ value: '', label: 'All technicians' }, ...data.filters.technician.filter(Boolean)]}
      onChange={value => selectScope(filters, value)} />
    <Select label="Functional status" value={filters.status || ''} options={[{ value: '', label: 'All statuses' }, ...data.filters.status.filter(Boolean)]}
      onChange={value => selectScope({ ...filters, status: value }, overviewTech)} />
    <Button onClick={() => { selectScope({}); visit('overview') }}>Back to all teams</Button>
    <Button disabled={!data.my_team || pending} onClick={() => selectScope({ asm: data.my_team })}>My team</Button>
    <Button onClick={() => selectScope({})}>Clear filters</Button>
  </div> : <Pending error={error} />}</Panel>
    {data && <>
    <div className="filterbar">
      {choices.data ? <>
        <Select label="Reporting schedule" options={choices.data} value={selectedRun?.value || ''}
          onChange={chooseSchedule} />
        <Button onClick={() => chooseSchedule('')}>Use recommended schedule</Button>
        <small>Recommended · {choices.data[0].label}</small>
        {!selectedRun && <p role="alert">The saved schedule is unavailable. Choose another source.</p>}
        {selectedRun?.start && <small>{selectedRun.technicians ?? '—'} PMTs · {selectedRun.stores ?? '—'} stores · Revised {selectedRun.revised || '—'}</small>}
        <small>Changes apply to every schedule-based panel and export for this reporting cycle.</small>
      </> : <Pending error={choices.error} />}
    </div>
    {navigate && <ScheduleProgressLink key={schedule} preferred={selectedRun?.value} workspace={base.split('/')[1]}
      imported={imported} report={scope} snapshot={snapshot} navigate={navigate} onExpired={onExpired} />}
    <AnalysisMenu title="Equipment reporting sections" sections={equipmentSections} busy={pending} active={jump?.section} visit={visit}
      groups={{'Overview & downloads':['overview','reports'], 'Explore results':['team','performance','planned'],
        'Investigate work':['incomplete','outstanding','orders'], 'Sources & configuration':['import','references','history','help']}}/>
    <details className="panel" id="equipment-help"><summary>Help and application build</summary>
      <p>Uploaded snapshots stay in the authorized PostgreSQL workspace. Schedule references are read-only and leave PMT schedules unchanged.</p>
      <p>Choose a reporting cycle and dataset above. Use the hierarchy to narrow the team, then open a section to inspect its work orders.</p>
      <code>Field Planner build: {data.build}</code>
    </details>
    {overviewTech && <p>Technician selection narrows overview metrics, release months, the PMT schedule and work orders. Team comparisons retain the full team.</p>}
    {pending && <Pending />}
    <SectionPage group="equipment" workspace={base.split('/')[1]} ready={!pending}
      filters={{...scope,rank,snapshot:snapshot.id,source:selectedRun?.value || 'none'}}>
    <div style={{display: pending ? 'none' : 'contents'}}>
    <div className="dashboard-grid">
      <Suspense fallback={<Pending />}><EquipmentStatusChart totals={data.totals}
        select={status => selectScope({ ...filters, status: status === filters.status ? '' : status }, overviewTech)} /></Suspense>
      <EquipmentComparisonSummary data={data} />
    </div>
    <Panel title="Reporting coverage" action={<ViewActions name="coverage"/>}>
      <Grid rows={[{ ...data.population, ...data.totals }]} columns={{ accepted: 'Accepted', wip: 'In progress', stores: 'Unique stores',
        technician_key: 'Reporting assignees', director: 'Directors', rsm: 'RSMs', named_asms: 'ASMs', technicians: 'Technicians with eligible orders' }} />
    </Panel>
    <p className="bi-note">Configured completion bands · Green ≥ {Math.round(data.thresholds[0]*100)}% · Yellow ≥ {Math.round(data.thresholds[1]*100)}% · Orange ≥ {Math.round(data.thresholds[2]*100)}%</p>
    <EquipmentDefinitions data={data} />
    <EquipmentHierarchy hierarchy={data.hierarchy} thresholds={data.thresholds} selectedAsm={filters.asm}
      onScope={scope => selectScope({ ...scope, equipment: filters.equipment, status: filters.status })} />
    <details id="equipment-team" className="panel"><summary>Equipment team and technician analysis<SectionHint title="Equipment team and technician analysis"/></summary>
      <EquipmentTeam workspace={workspace} cutoff={snapshot.date} activation={jump?.section === 'team' ? jump : null} key={JSON.stringify(scheduleFilters)} path={base + '/' + snapshot.id + '/team'} filters={scheduleFilters}
        onCompare={name => visit('history', name)} thresholds={data.thresholds} onExpired={onExpired} onStore={lookup}
        onReport={(technician, source) => {
          setReportPreset(previous => ({ technician, source, revision: (previous?.revision ?? 0) + 1 }))
          reportPanel.current.open = true
          reportPanel.current.querySelector('summary').focus()
        }} />
    </details>
    <div className="filterbar"><Select label="Rank by" value={rank} options={Object.keys(ranks)} onChange={setRank} />
      <p>Completion uses eligible work orders. Choose a name to narrow the view or an open count to see outstanding orders.</p></div>
    <div className="dashboard-grid" aria-busy={pending}>{Object.entries({ ...fields, technician: 'Technician' }).map(([key, label]) => <Panel key={key} title={label + ' performance'} action={<ViewActions name={key}/>}>
      <div className="rankings">{rankEquipment(data.summary[key], key, rank).map(row => <div key={row[key]} className="rank-row">
        {row[key] ? <button className="scope-link" disabled={pending} onClick={() => drill(key, row[key], false)}>{row[key]}</button> : <b>Unspecified</b>}
        <Progress value={row.completion == null ? null : Math.round(row.completion * 100)} tone={completionTone(row.completion, data.thresholds)} />
        <span>{row.completion == null ? '—' : Math.round(row.completion * 1000) / 10 + '%'}</span>
        {row[key] && row.open ? <button className="scope-link" disabled={pending} aria-label={'Open orders for ' + row[key]}
          onClick={() => drill(key, row[key], true)}>{row.open} open</button> : <small>{row.open} open</small>}
      </div>)}</div>
    </Panel>)}</div>
    <details id="equipment-performance" className="panel"><summary>Equipment performance comparison<SectionHint title="Equipment performance comparison"/></summary>
      <EquipmentPerformance activation={jump?.section === 'performance' ? jump : null} key={JSON.stringify(filters)} path={base + '/' + snapshot.id + '/performance'}
        filters={filters} thresholds={data.thresholds} onExpired={onExpired} />
    </details>
    <EquipmentReleaseHeatmap data={data} release={release} exportsFor={{workspace:base.split('/')[1], filters:{...scope, snapshot:snapshot.id, source:selectedRun?.value || 'none'}}}
      onSelect={selection => { setRelease(selection); resetOrders(); setText('') }} />
    <EquipmentStoreLookup key={JSON.stringify(scope)} path={base + '/' + snapshot.id + '/store'} selectedStore={storeLookup}
      onExpired={onExpired} referenceRevision={referenceRevision} />
    <details id="equipment-incomplete" className="panel"><summary>Incomplete stores and work orders<SectionHint title="Incomplete stores and work orders"/></summary>
      <EquipmentIncomplete activation={jump?.section === 'incomplete' ? jump : null} key={JSON.stringify(scheduleFilters)} path={base + '/' + snapshot.id + '/incomplete'} filters={scheduleFilters}
        referenceRevision={referenceRevision} onExpired={onExpired} onStore={lookup} />
    </details>
    <details id="equipment-outstanding" className="panel"><summary>Outstanding Equipment PMs<SectionHint title="Outstanding Equipment PMs"/></summary>
      <EquipmentOutstanding activation={jump?.section === 'outstanding' ? jump : null} key={JSON.stringify(scheduleFilters)} path={base + '/' + snapshot.id + '/outstanding'}
        population={population} setPopulation={setPopulation}
        filters={scheduleFilters} referenceRevision={referenceRevision} thresholds={data.thresholds} onExpired={onExpired}
        onStore={lookup} />
    </details>
    <EquipmentSnapshotHistory initial={comparison.current}
      onMap={(run, report, selection) => {
        if (navigate('Published schedules', run, {route:{progress:true, snapshot:String(snapshot.id), report}}))
          keepView?.({workspace, page:'equipment', snapshot:String(snapshot.id), comparison:selection})
      }}
      activation={jump?.section === 'history' && jump.filters === filters && jump.overviewTech === overviewTech ? jump : null}
      navigate={navigate} preferred={selectedRun?.value} key={JSON.stringify([filters, overviewTech])} initialTech={overviewTech} path={base + '/' + snapshot.id} snapshot={snapshot}
      snapshots={snapshots} filters={filters} onExpired={onExpired} />
    <details id="equipment-reports" className="panel" ref={reportPanel}><summary>Generate equipment reports</summary>
      <EquipmentReports activation={jump?.section === 'reports' ? jump : null} key={JSON.stringify([filters, overviewTech, referenceRevision, reportPreset?.revision])} path={base + '/' + snapshot.id + '/report'}
        population={population} setPopulation={setPopulation}
        filters={reportPreset ? filters : scheduleFilters}
        referenceRevision={referenceRevision} onExpired={onExpired} preset={reportPreset} />
    </details>
    <details className="panel"><summary>Organization reference discrepancies</summary>
      <EquipmentReferenceReview path={base + '/' + snapshot.id + '/reference-review'} filters={filters}
        referenceRevision={referenceRevision} onExpired={onExpired} />
    </details>
    <details id="equipment-planned" className="panel">
      <summary>PMT schedule and store progress<SectionHint title="PMT schedule and store progress"/></summary>
      <EquipmentPlannedProgress activation={jump?.section === 'planned' ? jump : null} key={JSON.stringify([filters, overviewTech])} path={base + '/' + snapshot.id + '/planned'} onStore={lookup} overviewTech={overviewTech}
        filters={filters} referenceRevision={referenceRevision} thresholds={data.thresholds} onExpired={onExpired} />
    </details>
    <Panel id="equipment-records" className="bi-detail" title="Equipment work orders" action={<><ViewActions name="orders" view="orders" disabled={!orders} params={{...releaseFilters,...orderFilters,q:query}}/><SearchBox value={text} onChange={value => { setText(value); setPage(1) }} placeholder="Find work orders or stores…" /></>}>
      <div id="equipment-orders" className="filterbar" tabIndex={-1} ref={ordersPanel} role="group" aria-label="Filter equipment work orders">
        <Button onClick={back}>Back to results</Button>
        <Select label="Add store" value="" options={[{value:'',label:stores.length?'Select another…':'All stores'},...data.store_options.filter(s=>!stores.includes(s))]}
          onChange={value=>{if(value){setStores([...stores,value]);setPage(1)}}}/>
        <Select label="Work order assignee" value={assignee} options={[{ value: '', label: 'All assignees' },
          ...data.summary.technician.map(row => row.technician).filter(Boolean).sort()]}
          onChange={value => { setAssignee(value); setRelease(null); setPage(1) }} />
        {!release && <Select label="Dispatch month" value={dispatch} options={[{ value: '', label: 'All months' },
          ...data.release_months.map(value => ({ value, label: formatReleaseMonth(value) }))]}
          onChange={value => { setDispatch(value); setPage(1) }} />}
        <label><input type="checkbox" checked={openOnly} onChange={event => { setOpenOnly(event.target.checked); setPage(1) }} /> Outstanding only</label>
        <Button onClick={() => { resetOrders(); setText(''); setRelease(null) }}>Reset work orders</Button>
      </div>
      <div className="bi-tools">
        <span className="bi-note">{[snapshot.date,...Object.values(scope),assignee,openOnly?'Outstanding only':''].filter(Boolean).join(' · ')}</span>
        {['eligible','excluded'].includes(orderScope) && <Tokens items={[[orderScope==='eligible'?'Eligible for completion':'Excluded from completion',()=>{setOrderScope('all');setPage(1)}]]}/>}
        <Tokens items={stores.map(store=>['Store '+store,()=>{setStores(stores.filter(v=>v!==store));setPage(1)}])}/>
        <Button onClick={()=>setWide(!wide)}>{wide?'Fewer columns':'All equipment columns'}</Button>
      </div>
      {release && <p>Released work for {release.technician} in {formatReleaseMonth(release.month)}. <Button onClick={() => { setRelease(null); setPage(1) }}>Show all release months</Button></p>}
      {!orders ? <Pending error={register.error} /> : <>
        <Grid rows={orders.orders} id="wo" columns={wide?{ wo: 'Work order', store: 'Store', technician: 'Technician', reported_technician: 'Workbook assignee', asm: 'ASM', equipment: 'Equipment', status: 'Status',
          description: 'Description', raw_status: 'Source status', priority: 'Priority', vendor: 'Vendor', dispatched: 'Month dispatched' }:{wo:'Work order',store:'Store',technician:'Technician',equipment:'Equipment',status:'Status',dispatched:'Dispatched'}}
          action={row => <Button onClick={() => setStoreLookup({ number: row.store })}>View store {row.store}</Button>} />
        <Pager page={page} total={orders.orders_total} setPage={setPage} />
      </>}
    </Panel></div></SectionPage></>}
  </>
}

function formatReleaseMonth(month) {
  return new Intl.DateTimeFormat(undefined, { month: 'short', year: 'numeric', timeZone: 'UTC' }).format(new Date(month))
}

function TechnicianChart({ title, height, children, action }) {
  const frame = useRef(null)
  const drag = useRef(null)
  const moved = useRef(false)
  const [zoom, setZoom] = useState(100)
  const [wheel, setWheel] = useState(false)
  useEffect(() => {
    if (!wheel) return
    const node = frame.current
    const onWheel = event => {
      if (event.ctrlKey || event.metaKey || !event.deltaY) return
      event.preventDefault()
      setZoom(current => Math.max(100, Math.min(300, current + (event.deltaY < 0 ? 25 : -25))))
    }
    node.addEventListener('wheel', onWheel, { passive: false })
    return () => node.removeEventListener('wheel', onWheel)
  }, [wheel])
  function start(event) {
    moved.current = false
    if (event.pointerType === 'touch' || event.button !== 0) return
    const node = event.currentTarget
    drag.current = { id: event.pointerId, x: event.clientX, y: event.clientY,
      left: node.scrollLeft + event.clientX, top: node.scrollTop + event.clientY }
  }
  function pan(event) {
    if (drag.current?.id !== event.pointerId || !(event.buttons & 1)) return
    if (!moved.current) {
      if (Math.hypot(event.clientX - drag.current.x, event.clientY - drag.current.y) < 5) return
      moved.current = true
      event.currentTarget.setPointerCapture(event.pointerId)
    }
    event.currentTarget.scrollTo(drag.current.left - event.clientX, drag.current.top - event.clientY)
  }
  return <Panel title={title} action={action}>
    <div className="filterbar" role="group" aria-label={title + ' controls'}>
      <Button aria-label={'Zoom out ' + title} disabled={zoom <= 100} onClick={() => setZoom(zoom - 25)}>−</Button>
      <output>{zoom}%</output>
      <Button aria-label={'Zoom in ' + title} disabled={zoom >= 300} onClick={() => setZoom(zoom + 25)}>+</Button>
      <Button onClick={() => { setZoom(100); frame.current.scrollTo(0, 0); setWheel(false) }}>Reset chart</Button>
      <label className="checkbox-row"><input type="checkbox" checked={wheel} onChange={e => setWheel(e.target.checked)} />Wheel zoom</label>
    </div>
    <div role="region" tabIndex={0} aria-label={title + ' chart'} ref={frame}
      style={{ maxHeight: height, overflow: 'auto', cursor: zoom > 100 ? 'grab' : 'auto', userSelect: zoom > 100 ? 'none' : 'auto' }}
      onPointerDown={start} onPointerMove={pan} onLostPointerCapture={() => { drag.current = null }}
      onPointerUp={() => { drag.current = null }} onPointerCancel={() => { drag.current = null }}
      onClickCapture={e => { if (moved.current && e.detail) { e.stopPropagation(); e.preventDefault() } }}>
      <div style={{ width: zoom + '%', fontSize: zoom + '%' }}>{children}</div>
    </div>
  </Panel>
}


const comparisonFields = {
  technician: 'Technician', primary_asm: 'Primary ASM', rsm: 'RSM', director: 'Director', primary_tie: 'Tied primary ASM',
  total: 'Work orders', eligible: 'Eligible', closed: 'Completed', accepted: 'Accepted', wip: 'In progress', open: 'Open',
  cancelled: 'Cancelled', unknown: 'Unknown status', other: 'Other', stores: 'Stores', technicians: 'Contributors',
  technician_wos: 'Staffing orders', technician_open: 'Open staffing orders', named_asms: 'Named ASMs',
  completion: 'Completion', workload: 'Workload', open_per_tech: 'Open per technician', workload_vs_region: 'Workload vs. region',
  completion_difference_pp: 'Completion difference (points)', benchmark_closed: 'Benchmark closed', closed_gap: 'Closed gap',
  completion_rank: 'Completion rank', workload_rank: 'Workload rank', regional_total: 'Regional total',
  other_asm_workload: 'Other ASM workload', share_under_selection: 'Share in selection', team_average: 'Team average',
  workload_vs_team: 'Workload vs. team', regional_average: 'Regional average', asm_relationships: 'ASM relationships',
  identity_review: 'Identity review', insight: 'Benchmark context',
}
const monthlyFields = {
  scheduled_technician: 'Scheduled technician', scheduled_month: 'Scheduled month', scheduled_stores: 'Scheduled stores',
  assigned_wos: 'Assigned orders', eligible_assigned: 'Eligible assigned', completed_assigned: 'Completed assigned',
  open_assigned: 'Open assigned', cancelled_assigned: 'Cancelled assigned', unknown_assigned: 'Unknown assigned',
  total: 'All orders', eligible: 'Eligible', closed: 'Closed orders', open: 'Open orders', cancelled: 'Cancelled',
  unknown: 'Unknown status', fully_complete: 'Fully complete', partial: 'Partially complete', not_started: 'Not started',
  in_progress: 'In progress', no_data: 'Missing data', mismatches: 'Assignment mismatches',
  completion: 'Work-order completion', store_completion: 'Store completion',
}

function EquipmentTeam({ onCompare, workspace, cutoff, activation, path, filters, thresholds, onExpired, onStore, onReport }) {
  const [opened, setOpened] = useSectionLoad(activation)
  const [settings, setSettings] = useState({ population: '', view: 'All', rank: 'Highest completion',
    technician: '', mode: 'All', store: '' })
  const [store, setStore] = useState('')
  const [page, setPage] = useState(1)
  const [trend,showTrend] = useState(false)
  const [chartRows, setChartRows] = useState('10')
  const [height, setHeight] = useState(850)
  const [chartStart, setChartStart] = useState(0)
  const [rankingPage, setRankingPage] = useState(1)
  const detailPanel = useRef(null)
  const focusDetail = useRef(false)
  const update = (key, value, other = {}) => {
    setSettings(current => ({ ...current, ...other, [key]: value }))
    setPage(1)
    if (['source', 'population', 'view', 'rank'].includes(key)) { setChartStart(0); setRankingPage(1) }
  }
  const [source, setSource] = useReportingSchedule(() => { setPage(1); setRankingPage(1) })
  const query = new URLSearchParams({ ...filters, ...Object.fromEntries(Object.entries(settings).filter(([, value]) => value)), source, page, ranking_page: rankingPage })
  const { data, error } = useResource(opened ? path + '?' + query : null, onExpired)
  useEffect(() => {
    if (data?.detail && focusDetail.current) {
      focusDetail.current = false
      detailPanel.current?.focus()
      detailPanel.current?.scrollIntoView({ block: 'start' })
    }
  }, [data])
  if (!opened) return <Button onClick={() => setOpened(true)}>Load technician analysis</Button>
  if (error) return <><Pending error={error} /><Button onClick={() => {
    setStore(''); setRankingPage(1); setChartStart(0)
    update('technician', '', { store: '', mode: 'All', population: '', view: 'All', rank: 'Highest completion' })
    setOpened(false)
  }}>Reset technician analysis</Button></>
  if (!data) return <Pending error={error} />
  const percent = value => value == null ? '—' : Math.round(value * 1000) / 10 + '%'
  const ranked = data.ranked.map(row => ({ ...row, completion: percent(row.completion), workload_vs_region: percent(row.workload_vs_region),
    workload_vs_team: percent(row.workload_vs_team), share_under_selection: percent(row.share_under_selection),
    primary_tie: row.primary_tie == null ? null : row.primary_tie ? 'Yes' : 'No' }))
  const visible = Number(chartRows)
  const chartCount = Math.max(data.leaderboard.length, data.workload.length, data.scheduled.length)
  const chartWindow = rows => rows.slice(chartStart, chartStart + visible)
  const available = new Set(data.technicians)
  function person(name) {
    if (!available.has(name)) return <b>{name}</b>
    return <button type="button" className="technician-link" aria-label={'Review technician ' + name}
      onClick={() => {
        if (settings.technician === name && data.detail) {
          detailPanel.current?.focus()
          detailPanel.current?.scrollIntoView({ block: 'start' })
          return
        }
        focusDetail.current = true
        setStore('')
        update('technician', name, { store: '', mode: 'All' })
      }}>{name}</button>
  }
  return <>
    <div className="filterbar">
      <Select label="Technician analysis schedule" value={data.source} options={data.sources} onChange={setSource} />
      <Select label="Technician ranking population" value={settings.population || data.populations[0]} options={data.populations} onChange={v => update('population', v, {technician:'', store:''})} />
      <Select label="Technician view" value={settings.view} options={data.views} onChange={v =>
        update('view', v, ['Highest workload','Lowest completion'].includes(v) ? { rank: v } : {})} />
      <Select label="Team leaderboard order" value={settings.rank} options={data.ranks} onChange={v => update('rank', v)} />
    </div>
    {!data.total && <p role="status">No technicians match this ranking. Check the directory, aliases, population and filters. Snapshot work orders are retained.</p>}
    {!!data.identity_review.length && <details><summary>Review {data.identity_review.length} unresolved reporting names</summary>
      <Grid id="technician" rows={data.identity_review} columns={{technician:'Reported name',directory_state:'Directory match',orders:'Work orders'}} />
    </details>}
    <details><summary>Reporting assignee classifications</summary>
      <p>Unmatched names stay unverified until configured. Overall work-order totals retain every assignment. Set role overrides in Equipment reporting settings.</p>
      <Grid id="assignee_class" rows={data.classification} columns={{ assignee_class: 'Classification', assignees: 'Assignees',
        total_wos: 'Work orders', open_wos: 'Open', stores: 'Stores' }} />
    </details>
    {chartCount > 0 && <div className="filterbar">
      <label className="select-control">Graph height · {height} px
        <input type="range" aria-label="Graph height" min="500" max="1300" step="50" value={height}
          onChange={event => setHeight(Number(event.target.value))} /></label>
      <Select label="Technicians visible in charts" value={chartRows} options={['5', '10', '25', '50']}
        onChange={value => { setChartRows(value); setChartStart(0) }} />
      <Button disabled={!chartStart} onClick={() => setChartStart(start => Math.max(0, start - visible))}>Previous chart group</Button>
      <Button disabled={chartStart + visible >= chartCount} onClick={() => setChartStart(start => start + visible)}>Next chart group</Button>
      <span>Chart rows {chartStart + 1}–{Math.min(chartStart + visible, chartCount)} of {chartCount}</span>
    </div>}
    <p>Zoom with the controls or enable wheel zoom. Drag or swipe to pan. Completion is Closed Complete divided by eligible work orders.</p>
    <TechnicianChart action={<ViewActions name="team" view="team" params={query}/>} title="Completion leaderboard" height={height}>
      <div className="rankings">{chartWindow(data.leaderboard).map(row => <div className="rank-row" key={row.technician_key}>
        {person(row.technician)}<Progress value={Math.round(row.completion * 1000) / 10} tone={completionTone(row.completion, thresholds)} />
        <span>{percent(row.completion)}</span><small>{row.open} open</small>
      </div>)}</div>
    </TechnicianChart>
    <div className="dashboard-grid">
      <TechnicianChart action={<ViewActions name="workload" view="team" params={query}/>} title="Work-order volume by technician" height={height}><EquipmentStack renderName={person} rows={chartWindow(data.workload)} name="technician"
        fields={{ closed: ['Closed', '#00b86b'], accepted: ['Accepted', '#ff7a00'], wip: ['In progress', '#2563eb'] }} /></TechnicianChart>
      <TechnicianChart action={<ViewActions name="scheduled" view="team" params={query}/>} title="Scheduled-store progress by technician" height={height}><EquipmentStack renderName={person} rows={chartWindow(data.scheduled)} name="scheduled_technician"
        fields={{ fully_complete: ['Complete', '#00b86b'], partial: ['Partial', '#06b6d4'], not_started: ['Not started', '#ef4444'],
          in_progress: ['In progress', '#ff7a00'], no_data: ['Missing reporting', '#8893a3'] }} /></TechnicianChart>
    </div>
    <Grid id="technician_key" rows={ranked} columns={{ technician: 'Technician', primary_asm: 'Primary ASM', total: 'Work orders',
      closed: 'Completed', accepted: 'Accepted', wip: 'In progress', open: 'Open', completion: 'Completion', stores: 'Stores',
      workload_vs_region: 'Workload vs. benchmark', completion_difference_pp: 'Completion difference (points)',
      completion_rank: 'Completion rank', asm_relationships: 'ASM relationships', identity_review: 'Identity review', insight: 'Benchmark context' }} />
    <details><summary>Advanced workload and benchmark details<SectionHint title="Advanced workload and benchmark details"/></summary>
      <p>Workload counts eligible orders. It does not estimate hours worked.</p>
      <Grid id="technician_key" rows={ranked} columns={comparisonFields} />
    </details>
    <Pager page={rankingPage} total={data.total} setPage={setRankingPage} allowJump />
    <Panel title="Technician drill-down" action={data.detail && <ViewActions name="person" view="team" params={query}/>}>
      <div ref={detailPanel} tabIndex={-1} role="group" aria-label="Selected technician details">
      <div className="filterbar">
        <Select label="Drill-down technician" value={settings.technician} options={[{ value: '', label: 'Choose technician' }, ...data.technicians]}
          onChange={v => { setStore(''); update('technician', v, { store: '', mode: 'All' }) }} />
        {data.detail && <Select label="Technician WO status" value={settings.mode} options={['All', 'Open only', 'Closed Complete', 'Work In Progress']}
          onChange={v => update('mode', v)} />}
        {data.detail && <form className="filterbar" onSubmit={event => { event.preventDefault(); update('store', store.trim()) }}>
          <label className="select-control">Technician store number<input value={store} onChange={event => setStore(event.target.value)} /></label>
          <Button type="submit">Filter technician stores</Button>
        </form>}
      </div>
      {data.detail && <>
        <Button onClick={() => onCompare(settings.technician)}>Since last report</Button>
        <Button aria-expanded={trend} onClick={()=>showTrend(!trend)}>Trend</Button>
        {trend && <Suspense fallback={<Pending/>}><EquipmentTrend workspace={workspace} key={settings.technician+settings.population}
          path={path} name={settings.technician} population={settings.population} filters={filters} cutoff={cutoff} onExpired={onExpired}/></Suspense>}
        <p>{data.detail.totals.total} work orders · {data.detail.totals.open} open · {percent(data.detail.totals.completion)} complete</p>
        <div className="stats-grid">
          <Stat label="Closed complete" value={data.detail.totals.closed} detail={data.detail.totals.eligible + ' eligible orders'} icon={ClipboardList} tone="mint" />
          <Stat label="In progress" value={data.detail.totals.wip} detail={data.detail.totals.other + ' other statuses outside eligibility'} icon={ClipboardList} tone="orange" />
          <Stat label="Stores" value={data.detail.totals.stores} detail={data.detail.totals.technicians + ' contributing technicians'} icon={ClipboardList} tone="blue" />
          <Stat label="Workload" value={data.detail.totals.workload ?? '—'} detail="Eligible orders per contributor" icon={ClipboardList} tone="teal" />
        </div>
        <Button onClick={() => onReport(settings.technician, data.source)}>Open technician report options</Button>
        <Grid id="scheduled_month" rows={data.detail.monthly.map(row => ({ ...row, scheduled_month: formatReleaseMonth(row.scheduled_month),
          completion: percent(row.completion), store_completion: percent(row.store_completion) }))}
          columns={monthlyFields} />
        <p>Store completion excludes stores without reporting data. Work-order completion uses eligible orders. The status and store filters apply to the order list below.</p>
        <Grid id="wo" rows={data.detail.rows} columns={{ wo: 'Work order', store: 'Store', description: 'Description',
          equipment: 'Equipment', technician: 'Technician', reported_technician: 'Workbook assignee', status: 'Status', raw_status: 'Source status', priority: 'Priority',
          asm: 'ASM', vendor: 'Vendor', dispatched: 'Dispatched' }}
          action={row => <Button onClick={() => onStore(row.store, data.source)}>View technician store {row.store}</Button>} />
        <Pager page={page} total={data.detail.total} setPage={setPage} />
      </>}
      </div>
    </Panel>
  </>
}

function EquipmentStack({ rows, name, fields, renderName }) {
  if (!rows.length) return <p>No results for this chart group.</p>
  const entries = Object.entries(fields)
  const sum = row => entries.reduce((total, [key]) => total + (row[key] ?? 0), 0)
  const max = Math.max(1, ...rows.map(sum))
  return <div className="rankings">
    <p>{entries.map(([, [label]]) => label).join(' · ')}</p>
    {rows.map(row => <div key={row[name]}>
      {renderName ? renderName(row[name]) : <b>{row[name]}</b>}<small> · {entries.map(([key, [label]]) => `${label} ${row[key] ?? 0}`).join(' · ')}</small>
      <div aria-hidden="true" style={{ display: 'flex', height: 8, marginTop: 4, borderRadius: 4, overflow: 'hidden' }}>
        {entries.map(([key, [, color]]) => <span key={key} style={{ backgroundColor: color, width: `${(row[key] ?? 0) * 100 / max}%` }} />)}
      </div>
    </div>)}
  </div>
}

function EquipmentReferenceReview({ path, filters, referenceRevision, onExpired }) {
  const [open, setOpen] = useState(false)
  const [page, setPage] = useState(1)
  const params = new URLSearchParams({ ...filters, page, rev: referenceRevision })
  const { data, error } = useResource(open ? path + '?' + params : null, onExpired)
  if (!open) return <p><Button onClick={() => setOpen(true)}>Review reference discrepancies</Button></p>
  if (!data) return <Pending error={error} />
  if (!data.has_reference) return <p>No organizational reference has been saved for this reporting cycle.</p>
  return <>
    <ViewActions name="references"/>
    <Grid rows={data.rows} columns={{ store: 'Store', area: 'Reference area', reference_pmt: 'Reference PMT', technician: 'Reported technician',
      reference_asm: 'Reference ASM', asm: 'Reported ASM', reference_rsm: 'Reference RSM', rsm: 'Reported RSM' }} />
    <Pager page={page} total={data.total} setPage={setPage} />
  </>
}

function EquipmentIncomplete({ activation, path, filters, referenceRevision, onExpired, onStore }) {
  const [open, setOpen] = useSectionLoad(activation)
  const [jump, setJump] = useState('')
  const [page, setPage] = useState(1)
  const [settings, setSettings] = useState({
    population: 'Scheduled PMT stores', month: '', store_status: '', technician: '', sort: 'Earliest month first',
    unscheduled_store: '', all_unscheduled: '',
  })
  const update = (key, value, reset = {}) => {
    setSettings(current => ({ ...current, ...reset, [key]: value }))
    setPage(1)
  }
  const [source, setSource] = useReportingSchedule(() => {
    setPage(1); setJump('')
    setSettings(current => ({ ...current, month: '', technician: '', unscheduled_store: '' }))
  })
  const params = new URLSearchParams({ ...filters, ...settings, source, page, rev: referenceRevision })
  const { data, error } = useResource(open ? path + '?' + params : null, onExpired)
  if (!open) return <p><Button onClick={() => setOpen(true)}>Load incomplete store analysis</Button></p>
  if (!data) return <Pending error={error} />
  const any = (label, values) => [{ value: '', label }, ...values]
  const maxOpen = Math.max(1, ...data.by_technician.map(row => row.open_wos))
  const scheduled = settings.population === 'Scheduled PMT stores'
  const unscheduled = Boolean(settings.unscheduled_store || settings.all_unscheduled)
  const totals = data.scope_totals
  const selectedStore = data.store_choices.includes(jump) ? jump : data.store_choices[0]
  const action = row => <Button onClick={() => onStore(row.store, data.source)}>View incomplete store {row.store}</Button>
  return <>
    <ViewActions name="incomplete" view="incomplete" params={params}/>
    <p>{totals.eligible} eligible work orders across this team · {totals.closed} closed complete · {totals.open} remaining
      ({totals.accepted} accepted and {totals.wip} in progress). Completion excludes {totals.cancelled} cancelled and {totals.unknown} unmapped orders.</p>
    <div className="filterbar">
      <Select label="Incomplete store schedule source" value={data.source} options={data.sources}
        onChange={setSource} />
      <Select label="Incomplete work population" value={settings.population} options={['Scheduled PMT stores', 'All reported stores']}
        onChange={value => update('population', value, { month: '', store_status: '', technician: '' })} />
      {scheduled && <Select label="Incomplete store month" value={settings.month}
        options={any('All months', Object.entries(data.months).map(([value, label]) => ({ value, label })))} onChange={value => update('month', value)} />}
      <Select label="Incomplete store status" value={settings.store_status} options={any('All incomplete statuses', data.statuses)}
        onChange={value => update('store_status', value)} />
      <Select label="Incomplete store technician" value={settings.technician}
        options={any('All technicians', data.technicians.filter(Boolean))} onChange={value => update('technician', value)} />
      <Select label="Incomplete store order" value={settings.sort} options={data.sorts} onChange={value => update('sort', value)} />
    </div>
    <div className="stats">{Object.entries(data.counts).map(([label, value]) =>
      <Stat key={label} label={label} value={value} icon={ClipboardList} tone={value ? 'orange' : 'blue'} />)}</div>
    {!!data.by_technician.length && <Panel title="Remaining work by technician" action={<ViewActions name="remaining" view="incomplete" params={params}/>}>
      <div className="rankings">{data.by_technician.map(row => <div className="rank-row" key={row.scheduled_technician}>
        <b>{row.scheduled_technician || 'Unassigned'}</b><Progress value={Math.round(row.open_wos * 100 / maxOpen)} tone="orange" />
        <span>{row.open_wos} open</span><small>{row.incomplete_stores} stores</small>
      </div>)}</div>
    </Panel>}
    <div className="filterbar">
      {!!data.store_choices.length && <>
        <Select label="Store to open" value={selectedStore} options={data.store_choices} onChange={setJump} />
        <Button onClick={() => onStore(selectedStore, data.source)}>View selected store</Button>
      </>}
      <Select label="Outstanding work outside the selected schedule" value={settings.all_unscheduled ? '_all' : settings.unscheduled_store}
        options={any('Show incomplete stores', [{ value: '_all', label: 'All unscheduled orders' }, ...data.unscheduled_stores])}
        onChange={value => update('unscheduled_store', value === '_all' ? '' : value, { all_unscheduled: value === '_all' ? '1' : '' })} />
    </div>
    {unscheduled ? <Grid id="wo" rows={data.rows} action={action} columns={{ store: 'Store', wo: 'Work order',
      description: 'Description', equipment: 'Equipment', technician: 'Technician', reported_technician: 'Workbook assignee', status: 'Status',
      raw_status: 'Source status', priority: 'Priority', asm: 'ASM', vendor: 'Vendor', dispatched: 'Month dispatched' }} /> :
      scheduled ? <EquipmentStoreProgress rows={data.rows} action={action} showEquipment /> :
      <Grid id="store" action={action} rows={data.rows.map(row => ({
        ...row, scheduled_month: row.scheduled_month ? formatReleaseMonth(row.scheduled_month) : 'Unscheduled',
        completion: row.completion == null ? '—' : Math.round(row.completion * 100) + '%',
        assignment_mismatch: row.assignment_mismatch ? 'Review assignment' : '—',
      }))} columns={{ store: 'Store', scheduled_month: 'Scheduled month', scheduled_technician: 'Technician / PMT',
        ...(!scheduled && { reported_technician: 'Reported technician' }), completion_status: 'Status', total: 'Work orders',
        eligible: 'Eligible', closed: 'Closed', open: 'Open', cancelled: 'Cancelled', unknown: 'Unknown', completion: 'Completion',
        assignment_mismatch: 'Assignment', outstanding_equipment: 'Outstanding equipment' }} />}
    <Pager page={page} total={data.total} setPage={setPage} />
  </>
}

function EquipmentHierarchy({ hierarchy, thresholds, selectedAsm, onScope }) {
  const [sort, setSort] = useState('Highest completion')
  const sortFields = { 'Highest completion': 'completion', 'Most work orders': 'total', 'Most open work': 'open' }
  const ranked = rows => [...rows].sort((left, right) => (right[sortFields[sort]] ?? -1) - (left[sortFields[sort]] ?? -1))
  const percent = value => value == null ? '—' : Math.round(value * 1000) / 10 + '%'
  const summary = row => `${row.total.toLocaleString()} work orders · ${row.open.toLocaleString()} open · ${percent(row.completion)} complete`
  return <Panel title="Director, RSM, and ASM performance" subtitle="Completion is weighted by eligible work orders."
    action={<><ViewActions name="hierarchy" view="hierarchy" params={{sort}}/><Select label="Organizational summary order" value={sort} onChange={setSort} options={Object.keys(sortFields)} /></>}>
    {hierarchy.grand.map(row => <p key="grand"><strong>Grand total · {summary(row)}</strong>
      {' · '}{row.accepted} accepted · {row.wip} in progress · {row.closed} closed complete</p>)}
    <Grid id="director" rows={ranked(hierarchy.directors).map(row => ({
      ...row, director: row.director || 'Director not listed', completion: percent(row.completion),
      accepted_pct: percent(row.accepted_pct), wip_pct: percent(row.wip_pct), closed_pct: percent(row.closed_pct),
    }))} columns={{ director: 'Director', total: 'Work orders', accepted: 'Accepted', accepted_pct: 'Accepted share',
      wip: 'In progress', wip_pct: 'In-progress share', open: 'Outstanding', closed: 'Closed complete', closed_pct: 'Closed share',
      completion: 'Completion', named_asms: 'ASMs' }} />
    {ranked(hierarchy.directors).map(director => <details key={director.director}>
      <summary>{director.director || 'Director not listed'} · {summary(director)}</summary>
      {director.director && <Button onClick={() => onScope({ director: director.director })}>View director {director.director}</Button>}
      {ranked(hierarchy.rsms.filter(row => row.director === director.director)).map(rsm => <details key={rsm.rsm}>
        <summary>{rsm.rsm || 'RSM not listed'} · {summary(rsm)}</summary>
        {rsm.director && rsm.rsm && <Button onClick={() => onScope({ director: rsm.director, rsm: rsm.rsm })}>View RSM {rsm.rsm}</Button>}
        <Grid id="asm_key" rows={ranked(hierarchy.asms.filter(row => row.director === rsm.director && row.rsm === rsm.rsm)).map(row => ({
          ...row, asm: <strong>{row.asm && rsm.director && rsm.rsm ? <button className="scope-link" onClick={() =>
            onScope({ director: rsm.director, rsm: rsm.rsm, asm: row.asm })}>{row.asm}</button> : row.asm || 'ASM not listed'}
            {row.asm && row.asm === selectedAsm && <span className="badge blue">Selected</span>}</strong>,
          accepted_pct: percent(row.accepted_pct), wip_pct: percent(row.wip_pct), closed_pct: percent(row.closed_pct),
          completion: <><span>{percent(row.completion)}</span><Progress value={row.completion == null ? null : Math.round(row.completion * 100)}
            tone={completionTone(row.completion, thresholds)} /></>,
        }))} columns={{ asm: 'ASM', total: 'Work orders', accepted: 'Accepted', accepted_pct: 'Accepted share',
          wip: 'In progress', wip_pct: 'In-progress share', closed: 'Closed complete', closed_pct: 'Closed share', completion: 'Completion' }} />
      </details>)}
    </details>)}
  </Panel>
}

function EquipmentPerformance({ activation, path, filters, thresholds, onExpired }) {
  const [open, setOpen] = useSectionLoad(activation)
  const [showBenchmarks, setShowBenchmarks] = useState(false)
  const [showVendors, setShowVendors] = useState(false)
  const [page, setPage] = useState(1)
  const [chart, setChart] = useState('Completion ranking')
  const [settings, setSettings] = useState({
    group: 'ASM', cohort: '', sort: 'Highest completion', dimension: 'asm', vendor: '', dispatched: '', status: filters.status || '',
  })
  const update = (key, value, reset = {}) => {
    setSettings(current => ({ ...current, ...reset, [key]: value }))
    setPage(1)
  }
  const params = new URLSearchParams({ ...filters, ...Object.fromEntries(Object.entries(settings).filter(([, value]) => value)), page })
  if (!settings.status) params.delete('status')
  const { data, error } = useResource(open ? path + '?' + params : null, onExpired)
  if (!open) return <p><Button onClick={() => setOpen(true)}>Load performance comparison</Button></p>
  if (!data) return <Pending error={error} />
  const percent = value => value == null ? '—' : Math.round(value * 1000) / 10 + '%'
  const decimal = value => value == null ? '—' : Math.round(value * 10) / 10
  const group = settings.group
  const workload = group === 'Technician' ? 'eligible' : 'workload'
  const chartField = chart === 'Workload ranking' ? workload : chart === 'Open workload ranking' ? 'open' : 'completion'
  const chartRows = [...data.rows].filter(row => row[chartField] != null)
    .sort((a, b) => b[chartField] - a[chartField]).slice(0, 20)
  const ceiling = Math.max(1, ...chartRows.map(row => row[chartField]))
  const workloadCeiling = Math.max(1, ...chartRows.map(row => row[workload] ?? 0))
  const comparison = data.rows.map(row => ({ ...row, name: row.name || 'Unspecified', completion: percent(row.completion),
    workload: decimal(row.workload), open_per_tech: decimal(row.open_per_tech), accepted_share: percent(row.accepted_share),
    wip_share: percent(row.wip_share), closed_share: percent(row.closed_share), workload_vs_region: percent(row.workload_vs_region),
    completion_difference_pp: decimal(row.completion_difference_pp), benchmark_closed: decimal(row.benchmark_closed),
    closed_gap: decimal(row.closed_gap), share_under_selection: percent(row.share_under_selection) }))
  return <>
    <div className="filterbar">
      <Select label="Compare by" value={group} options={data.groups} onChange={value => update('group', value, { cohort: '' })} />
      {group === 'Technician' && <Select label="Comparison technician population" value={settings.roster || data.rosters[0]}
        options={data.rosters} onChange={value => update('roster', value)} />}
      <Select label="Comparison population" value={data.cohort} options={data.populations} onChange={value => update('cohort', value)} />
      <Select label="Sort comparisons" value={settings.sort} options={data.sorts} onChange={value => update('sort', value)} />
      <Select label="Comparison functional status" value={settings.status}
        options={[{ value: '', label: 'All statuses' }, ...data.choices.status]} onChange={value => update('status', value, { vendor: '', dispatched: '' })} />
    </div>
    <div className="stats">
      <Stat icon={ClipboardList} tone="mint" label="Authorized completion benchmark" value={percent(data.benchmarks.completion)} />
      <Stat icon={ClipboardList} tone="blue" label="Average work orders per technician" value={decimal(data.benchmarks.workload)} />
      <Stat icon={ClipboardList} tone="orange" label="Median technician workload" value={decimal(data.benchmarks.median_workload)} />
    </div>
    <Panel title="Performance ranking" subtitle="Charts show the current results page."
      action={<><ViewActions name="performance" view="performance" params={params}/><Select label="Comparison chart" value={chart} options={['Completion ranking', 'Workload ranking',
        'Open workload ranking', 'Workload vs. completion']} onChange={setChart} /></>}>
      <div className="rankings">{chartRows.map((row, index) => <div className="rank-row" key={row.name + index}>
        <b>{row.name || 'Unspecified'}</b>
        <Progress value={Math.round(row[chartField] * 100 / ceiling)} tone={chartField === 'completion'
          ? completionTone(row.completion, thresholds) : chartField === 'open' ? 'orange' : 'blue'} />
        <span>{chartField === 'completion' ? percent(row.completion) : decimal(row[chartField])}</span>
        {chart === 'Workload vs. completion' ? <div aria-label="Workload"><Progress value={Math.round((row[workload] ?? 0) * 100 / workloadCeiling)} tone="blue" />
          <small>{decimal(row[workload])} workload</small></div> : <small>{row.open} open</small>}
      </div>)}</div>
    </Panel>
    <Grid rows={comparison} columns={{ name: group, ...(group === 'Technician' && { primary_asm: 'Primary ASM', rsm: 'RSM', director: 'Director' }),
      total: 'Work orders', accepted: 'Accepted', wip: 'In progress', closed: 'Closed complete', open: 'Open',
      completion: 'Completion', technicians: 'Technicians', workload: 'Work orders per technician',
      open_per_tech: 'Open per technician', stores: 'Stores', completion_rank: 'Completion rank', workload_rank: 'Workload rank',
      insight: 'Benchmark context', ...(group === 'ASM' && { management_group_count: 'Management groups' }),
      ...(['ASM', 'Technician'].includes(group) && { identity_review: 'Identity review' }) }} />
    <Pager page={page} total={data.total} setPage={setPage} />
    <details open={showBenchmarks} onToggle={event => setShowBenchmarks(event.currentTarget.open)}>
      <summary>Advanced benchmarks and status percentages</summary>
      <Grid rows={comparison} columns={{ name: group, accepted_share: 'Accepted share', wip_share: 'In-progress share',
        closed_share: 'Closed share', workload_vs_region: 'Workload vs. benchmark', completion_difference_pp: 'Completion difference (points)',
        benchmark_closed: 'Expected completed at benchmark', closed_gap: 'Completed above or below benchmark',
        ...(group === 'Technician' && { asm_relationships: 'ASM relationships', share_under_selection: 'Share under selection' }) }} />
    </details>
    <details open={showVendors} onToggle={event => setShowVendors(event.currentTarget.open)}>
      <summary>Vendor analysis and open work by dispatch month</summary>
      <ViewActions name="vendors" view="performance" params={params}/><ViewActions name="dispatch" view="performance" params={params}/>
      <div className="filterbar">
        <Select label="Comparison vendor" value={settings.vendor} options={[{ value: '', label: 'All vendors' },
          ...data.choices.vendor.filter(Boolean)]} onChange={value => update('vendor', value)} />
        <Select label="Comparison month dispatched" value={settings.dispatched} options={[{ value: '', label: 'All months' },
          ...data.choices.dispatched.filter(Boolean)]} onChange={value => update('dispatched', value)} />
        <Select label="Dispatch-month grouping" value={settings.dimension}
          options={[{ value: 'technician', label: 'Technician' }, { value: 'asm', label: 'ASM' },
            { value: 'rsm', label: 'RSM' }, { value: 'director', label: 'Director' }]}
          onChange={value => update('dimension', value)} />
      </div>
      <Grid id="vendor" rows={data.vendors} columns={{ vendor: 'Vendor', configured_list_status: 'Vendor list',
        total: 'Work orders', closed: 'Closed', open: 'Open', stores: 'Stores' }} />
      <Grid rows={data.dispatch} columns={{ [settings.dimension]: 'Group', dispatched: 'Month dispatched', open: 'Open work orders' }} />
    </details>
  </>
}

export function EquipmentDownloads({ parts, query, label }) {
  return <div className="filterbar">{[['xlsx', 'Excel'], ['pdf', 'PDF']].map(([format, kind]) => {
    const path = '/api/' + query + '&format=' + format
    const limit = parts?.limits?.[format]
    const text = 'Download ' + label + ' ' + kind
    const href = new URL(path, window.location.origin)
    if (parts?.review) href.searchParams.set('review', parts.review)
    if (!limit || parts.total <= limit) return <a key={format} className="button secondary" href={href.pathname + href.search}>
      <Download size={16} />{text}</a>
    const count = Math.ceil(parts.total / limit)
    return <details key={format + parts.review}><summary>{text} · {count} parts</summary>
      <p>Each part covers the listed rows across report sections. Charts reflect that part only.</p>
      <div className="filterbar">{Array.from({ length: count }, (_, index) =>
        <a className="button secondary" key={index} href={href.pathname + href.search + '&part=' + (index + 1)}>
          <Download size={16} />Part {index + 1} · {(index * limit + 1).toLocaleString()}–{Math.min(parts.total, (index + 1) * limit).toLocaleString()}
        </a>)}</div>
    </details>
  })}</div>
}

function EquipmentOutstanding({ activation, path, filters, referenceRevision, thresholds, onExpired, onStore, population, setPopulation }) {
  const [open, setOpen] = useSectionLoad(activation)
  const [message, setMessage] = useState('')
  const [store, setStore] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [settings, setSettings] = useState({
    category: '', technician: '',
    sort: 'Most outstanding WOs', measure: 'Outstanding WO count',
  })
  const update = (key, value, resetCategory = false, resetTechnician = false) => {
    setMessage('')
    const clearSearch = resetTechnician || key === 'technician'
    if (clearSearch) { setStore(''); setSearch('') }
    setSettings(previous => ({ ...previous, ...(clearSearch && { q: '' }), ...(resetCategory && { category: '' }),
      ...(resetTechnician && { technician: '' }), [key]: value }))
    setPage(1)
  }
  const [source, setSource] = useReportingSchedule(() => {
    setPage(1); setMessage(''); setStore(''); setSearch('')
    setSettings(current => ({ ...current, category: '', technician: '', q: '' }))
  }, population)
  const unapplied = search.trim() !== (settings.q || '')
  const params = new URLSearchParams({ ...filters, ...settings, population, source, page, rev: referenceRevision })
  const query = path + '?' + params
  const { data, error } = useResource(open ? query : null, onExpired)
  if (!open) return <p><Button onClick={() => setOpen(true)}>Load outstanding equipment</Button></p>
  if (!data) return <Pending error={error} />
  const percent = value => value == null ? '—' : Math.round(value * 1000) / 10 + '%'
  const teamRows = data.equipment.map(row => ({ ...row, completion: percent(row.completion), open_pct: percent(row.open_pct) }))
  const people = data.technicians.map(row => ({ ...row, completion: percent(row.completion), open_pct: percent(row.open_pct),
    team_backlog_share: percent(row.team_backlog_share) }))
  const percentageMatrix = ['Completion percentage', 'Percentage remaining'].includes(settings.measure)
  const maxOutstanding = Math.max(1, ...data.equipment.map(row => row.open))
  const matrixColumns = data.matrix.columns.filter(column => column !== 'Technician')
  const heatMax = data.matrix.rows.reduce((max, row) => Math.max(max, ...matrixColumns.map(key => row[key] || 0)), 1)
  function heatStyle(value) {
    if (percentageMatrix || !value) return undefined
    const strength = value / heatMax
    return { color: '#101828', background: `rgb(${Math.floor(255 - 47 * strength)}, ${Math.floor(244 - 119 * strength)}, ${Math.floor(163 - 129 * strength)})` }
  }
  const highest = data.equipment[0]
  const selectedStore = data.stores.includes(store) ? store : data.stores[0]
  return <>
    <div className="filterbar">
      <Select label="Outstanding schedule source" value={data.source} options={data.sources} onChange={setSource} />
      <Select label="Analysis population" value={population} options={data.populations} onChange={setPopulation} />
      <small>Also used in generated equipment reports.</small>
    </div>
    <details open><summary>All reported equipment in the filtered scope</summary><ViewActions name="overall" view="outstanding" params={params}/>
      <p>Counts are work orders, not assets. Scheduled stores are distinct reported stores in the selected schedule. The workbook does not identify individual assets.</p>
      <Grid id="equipment" rows={data.overall_equipment.map(row => ({...row, completion: percent(row.completion),
        scheduled_stores: data.source === 'none' ? 'No schedule' : row.scheduled_stores}))}
        columns={{equipment:'Equipment', assigned:'Assigned WOs', completed:'Completed WOs', open:'Open WOs',
          eligible:'Eligible WOs', completion:'Completion', stores:'Reported stores', scheduled_stores:'Scheduled stores'}} />
    </details>
    <h3>{population}</h3>
    <p>{data.totals.eligible} eligible work orders · {data.totals.closed} completed · {data.totals.open} remaining.
      Excluded from completion · {data.totals.cancelled} cancelled and {data.totals.unknown} unknown.</p>
    {data.totals.open ? <>
      <div className="stats">
        <Stat icon={ClipboardList} tone="orange" label="Outstanding equipment work orders" value={data.totals.open} />
        <Stat icon={ClipboardList} tone="mint" label="Closed complete" value={data.totals.closed} />
        <Stat icon={ClipboardList} tone="blue" label="Eligible work-order completion" value={percent(data.totals.completion)} />
      </div>
      <Panel title="Outstanding work by equipment" action={<ViewActions name="outstanding" view="outstanding" params={params}/>}>
        {highest.open / data.totals.open >= .2 && <p><strong>{highest.equipment}</strong> accounts for {percent(highest.open / data.totals.open)}
          {' '}of open equipment orders · {highest.open} orders across {highest.stores} stores and {highest.technicians} technicians.</p>}
        <div className="rankings">{data.equipment.filter(row => row.open > 0).slice(0, 20).map(row =>
          <button className="equipment-heatmap-cell" type="button" key={row.equipment} aria-pressed={row.equipment === data.category}
            onClick={() => update('category', row.equipment, false, true)}>
            <strong>{row.equipment} · {row.open} open</strong><Progress value={Math.round(100 * row.open / maxOutstanding)} tone="orange" />
            <small>{row.stores} stores · {row.technicians} technicians</small>
          </button>)}</div>
        <Grid id="equipment" rows={teamRows} columns={{ equipment: 'Equipment', assigned: 'Assigned', eligible: 'Eligible', completed: 'Completed',
          open: 'Open', completion: 'Completion', open_pct: 'Outstanding', stores: 'Stores', technicians: 'Technicians' }} />
      </Panel>
      <Panel title="Technician equipment comparison" action={<ViewActions name="breakdown" view="outstanding" params={params}/>}>
        <div className="filterbar">
          <Select label="Equipment breakdown" value={data.category} options={data.categories} onChange={value => update('category', value, false, true)} />
          <Select label="Technician equipment sort" value={settings.sort} options={data.sorts} onChange={value => update('sort', value)} />
        </div>
        <p>{data.category} · {data.category_open} open work orders</p>
        <EquipmentStack rows={data.technicians.filter(row => row.open > 0)}
          name="technician" fields={{ open: ['Open orders', '#ff7a00'] }}
          renderName={name => <button className="scope-link" onClick={() => update('technician', name)}>{name || 'Unassigned'}</button>} />
        <Grid id="technician_key" rows={people} columns={{ technician: 'Technician', assigned: 'Assigned',
          completed: 'Completed', open: 'Open', completion: 'Completion', open_pct: 'Outstanding',
          team_backlog_share: 'Share of category backlog', stores: 'Stores' }} />
      </Panel>
      <Panel title="Equipment performance matrix" action={<><ViewActions name="matrix" view="outstanding" params={params}/><Select label="Equipment matrix measure" value={settings.measure}
        options={data.measures} onChange={value => update('measure', value)} /></>}>
        <div className="table-wrap"><table><thead><tr>{data.matrix.columns.map(column => <th scope="col" key={column}>{column}</th>)}</tr></thead>
          <tbody>{data.matrix.rows.map(row => <tr key={row.Technician}><th scope="row">{row.Technician}</th>
            {matrixColumns.map(column => {
              const value = row[column]
              return <td key={column} style={heatStyle(value)}>{percentageMatrix ? percent(value) : value ?? '—'}
                {percentageMatrix && value != null && <Progress value={Math.round(value * 100)}
                  tone={completionTone(settings.measure === 'Percentage remaining' ? 1 - value : value, thresholds)} />}</td>
            })}</tr>)}</tbody></table></div>
      </Panel>
      <Panel title="Outstanding equipment work orders" action={<ViewActions name="open" view="outstanding" params={params}/>}>
        <Select label="Equipment technician drill-down" value={settings.technician} options={[{ value: '', label: 'All technicians' },
          ...data.technicians.map(row => row.technician).filter(Boolean)]} onChange={value => update('technician', value)} />
        <form className="filterbar" onSubmit={event => { event.preventDefault(); setStore(''); update('q', search.trim()) }}>
          <label className="select-control">Outstanding work order number<input value={search} maxLength={120}
            onChange={event => setSearch(event.target.value)} /></label>
          <Button type="submit">Find order</Button>
          {(settings.q || search) && <Button type="button" onClick={() => { setStore(''); setSearch(''); update('q', '') }}>Clear order search</Button>}
          {!unapplied && selectedStore && <>
            <Select label="Outstanding store to view" value={selectedStore} options={data.stores} onChange={setStore} />
            <Button type="button" onClick={() => onStore(selectedStore, data.source)}>View outstanding store</Button>
          </>}
        </form>
        {unapplied ? <p role="status">Select Find order to update results and downloads.</p> : <>
        {message && <p role="status">{message}</p>}
        <Grid id="wo" rows={data.orders.map(row => ({ ...row, scheduled_month: row.scheduled_month ? formatReleaseMonth(row.scheduled_month) : 'Unscheduled' }))}
          columns={{ wo: 'Work order', store: 'Store', equipment: 'Equipment', scheduled_month: 'Scheduled month', description: 'Description',
            status: 'Status', priority: 'Priority', technician: 'Technician', vendor: 'Vendor' }}
          action={row => <><Button onClick={async () => {
            try { await navigator.clipboard.writeText(row.wo); setMessage('Copied ' + row.wo + '.') }
            catch { setMessage('Select and copy ' + row.wo + ' from the table.') }
          }}>Copy {row.wo}</Button><Button onClick={() => onStore(row.store, data.source)}>View equipment store {row.store}</Button></>} />
        <Pager page={page} total={data.total} setPage={setPage} />
        {data.total > 0 && <EquipmentDownloads parts={data.parts} query={query} label="Outstanding Equipment" />}
        </>}
      </Panel>
    </> : <p className="empty">No outstanding equipment work orders match this population.</p>}
  </>
}

function EquipmentStoreProgress({ rows, action, showEquipment }) {
  const rate = value => value == null ? '—' : (value * 100).toFixed(1) + '%'
  return <Grid action={action} rows={rows.map(row => ({ ...row,
    scheduled_month: row.scheduled_month ? formatReleaseMonth(row.scheduled_month) : 'Unscheduled',
    completion: rate(row.completion), assigned_completion: rate(row.assigned_completion),
    assignment_mismatch: row.assignment_mismatch ? 'Review' : '—',
    ambiguous_schedule: row.ambiguous_schedule ? 'Review' : '—',
  }))} columns={{ store: 'Store', scheduled_month: 'Scheduled month', scheduled_technician: 'Scheduled technician',
    completion_status: 'Store status', completion: 'Store completion', closed: 'Completed orders', eligible: 'Eligible orders',
    open: 'Open orders', total: 'All orders', cancelled: 'Cancelled', unknown: 'Unknown', other_assignee_wos: 'Orders with another assignee',
    total_assigned: 'Assigned orders', eligible_assigned: 'Eligible assigned', closed_assigned: 'Completed assigned',
    open_assigned: 'Open assigned', assigned_completion: 'Assigned completion', assignment_mismatch: 'Assignment mismatch',
    ambiguous_schedule: 'Ambiguous schedule', ...(showEquipment && { outstanding_equipment: 'Outstanding equipment' }) }} />
}

function EquipmentStoreLookup({ path, selectedStore, onExpired, referenceRevision }) {
  const heading = useRef(null)
  const [scope, setScope] = useState({})
  const [expanded, setExpanded] = useState(false)
  const [input, setInput] = useState('')
  const [store, setStore] = useState('')
  const [mode, setMode] = useState('all')
  const [page, setPage] = useState(1)
  const [message, setMessage] = useState('')
  const [source, setSource] = useReportingSchedule(() => { setPage(1); setMessage('') })
  const startLookup = number => { setStore(number); setPage(1); setMessage('') }
  useEffect(() => {
    if (!selectedStore) return
    setExpanded(true)
    setScope({ equipment: selectedStore.equipment || '', status: selectedStore.status || '' })
    setMode('all')
    heading.current?.focus()
    setInput(selectedStore.number)
    startLookup(selectedStore.number)
  }, [selectedStore])
  const params = new URLSearchParams({ ...scope, store, source, mode, page, rev: referenceRevision })
  const query = path + '?' + params
  const { data, error } = useResource(store ? query : null, onExpired)
  const totals = data?.totals
  return <details className="panel" open={expanded} onToggle={event => setExpanded(event.currentTarget.open)}>
    <summary ref={heading}>Find a store in Equipment Reporting</summary>
    <form className="filterbar" onSubmit={event => { event.preventDefault(); setScope({}); setMode('all'); startLookup(input.trim()) }}>
      <label className="select-control">Equipment store number
        <input value={input} inputMode="numeric" maxLength={32} required onChange={event => setInput(event.target.value)} />
      </label>
      <Button type="submit" variant="primary">Find equipment store</Button>
    </form>
    {(scope.equipment || scope.status) && <p>Store scope · {[scope.equipment, scope.status].filter(Boolean).join(' · ')}
      <Button onClick={() => { setScope({}); setMode('all'); setPage(1) }}>Show all store orders</Button></p>}
    {store && input.trim() !== store ? <p role="status">Search for the new store number before viewing or exporting orders.</p> : store && (data ? <>
      <h3>Store {data.number}</h3><ViewActions name="store" view="store" params={params}/>
      {data.location && <p>{data.location.address} · Current PMT: {data.location.current_pmt || 'Unassigned'}</p>}
      <div className="filterbar">
        <Select label="Store detail schedule" value={data.source} options={data.sources} onChange={value => { setSource(value); setPage(1) }} />
        <Select label="Store work order status" value={mode} options={[{ value: 'all', label: 'All work orders' },
          { value: 'open', label: 'Open only' }, { value: 'closed', label: 'Closed Complete' }]}
          onChange={value => { setMode(value); setPage(1); setMessage('') }} />
      </div>
      <p>{totals.eligible} eligible · {totals.closed} complete · {totals.open} open · {totals.cancelled} cancelled · {totals.unknown} unknown</p>
      <Grid rows={[{ ...totals, completion: totals.completion == null ? '—' : (totals.completion * 100).toFixed(1) + '%',
        workload: totals.workload?.toFixed(1) }]} columns={{ total: 'Work orders', wip: 'In progress', completion: 'Completion',
        technicians: 'Technicians', workload: 'Average workload', stores: 'Reporting stores', other: 'Other orders' }} />
      {!!data.schedule.length && <EquipmentStoreProgress rows={data.schedule} />}
      <Grid id="wo" rows={data.orders} columns={{ wo: 'Work order', description: 'Description', equipment: 'Equipment',
        technician: 'Technician', reported_technician: 'Workbook assignee', status: 'Status', raw_status: 'Source status', priority: 'Priority',
        asm: 'ASM', rsm: 'RSM', vendor: 'Vendor', dispatched: 'Month dispatched' }}
        action={row => <Button onClick={async () => {
          try { await navigator.clipboard.writeText(row.wo); setMessage('Copied ' + row.wo + '.') }
          catch { setMessage('Copy the work-order number from the table.') }
        }}>Copy {row.wo}</Button>} />
      {message && <p role="status">{message}</p>}
      <Pager page={page} total={data.total} setPage={setPage} />
      {data.total > 0 && <EquipmentDownloads parts={data.parts} query={query} label="Store" />}
    </> : <Pending error={error} />)}
  </details>
}

function EquipmentReportSection({ section, path, onExpired }) {
  const [page, setPage] = useState(1)
  const { data, error } = useResource(page > 1 ? path + '&preview_section=' + encodeURIComponent(section.title) + '&page=' + page : null, onExpired)
  const view = page === 1 ? section : data
  return <details>
    <summary>{section.title} · {section.total.toLocaleString()} rows</summary>
    <SectionActions title={section.title} workspace={path.split('/')[1]} id={'templates.'+section.title}
      filters={{...exportFilters(new URLSearchParams(path.split('?')[1])), snapshot:path.split('/')[3]}}/>
    {view ? <Grid rows={view.display} columns={view.labels} /> : <Pending error={error} />}
    {section.total > 20 && <Pager page={page} total={section.total} size={20} setPage={setPage} allowJump />}
  </details>
}

function EquipmentReports({ activation, path, filters, referenceRevision, onExpired, preset, population, setPopulation }) {
  const [open, setOpen] = useSectionLoad(activation, Boolean(preset))
  const [settings, setSettings] = useState({
    template: preset ? 'Individual Technician Action Report' : 'Team Performance Report', scope: 'Current filters',
    month: '', store: '', dimension: '',
  })
  const [technicians, setTechnicians] = useState(preset ? [preset.technician] : [])
  const [sections, setSections] = useState(['Executive Summary'])
  const [preview, setPreview] = useState(null)
  const [source, setSource] = useReportingSchedule(sourceChanged => {
    setPreview(null)
    if (sourceChanged) setSettings(current => ({ ...current, month: '' }))
  }, population)
  const optionsQuery = new URLSearchParams({ ...filters, source, rev: referenceRevision })
  const { data, error } = useResource(open ? path + '?' + optionsQuery : null, onExpired)
  const scope = settings.template === 'Individual Technician Action Report' ? 'Individual technician'
    : settings.template === 'Regional Management Overview' ? 'Authorized comparison' : settings.scope
  const params = new URLSearchParams({ ...filters, ...settings, population, source, scope })
  for (const name of technicians) params.append('technician', name)
  if (settings.template === 'Custom Report') for (const section of sections) params.append('section', section)
  const previewPath = path + '?' + params
  const report = useResource(preview?.path === previewPath ? preview.path + '&refresh=' + preview.refresh : null, onExpired)
  const reviewedPath = previewPath + '&review=' + report.data?.review
  const update = (key, value) => { setSettings(current => ({ ...current, [key]: value })); setPreview(null) }
  const selectedValues = event => Array.from(event.target.selectedOptions, option => option.value)
  if (!open) return <p><Button onClick={() => setOpen(true)}>Load equipment report options</Button></p>
  if (!data) return <Pending error={error} />
  return <>
    <div className="filterbar">
      <Select label="Equipment report template" value={settings.template} options={data.templates}
        onChange={value => { update('template', value); setTechnicians([]) }} />
      <Select label="Equipment report schedule source" value={data.source} options={data.sources}
        onChange={setSource} />
      {scope !== 'Individual technician' && settings.template !== 'Regional Management Overview' &&
        <Select label="Equipment report scope" value={scope}
          options={['Current filters', 'Multiple technicians', 'ASM', 'RSM', 'Director', 'Authorized comparison', 'Individual store', 'Scheduled month']}
          onChange={value => { setTechnicians([]); setSettings(current => ({ ...current, scope: value, dimension: '' })); setPreview(null) }} />}
      <Select label="Equipment population" value={population}
        options={['Partially completed stores only', 'All incomplete scheduled stores', 'All outstanding work orders in reporting scope']}
        onChange={setPopulation} />
      <small>Also used in Outstanding equipment.</small>
      {(settings.template === 'Team Performance Report' || (settings.template === 'Custom Report' && sections.includes('Team Performance'))) &&
        <Select label="Team report ranking population" value={settings.roster || data.rosters[0]} options={data.rosters}
          onChange={value => update('roster', value)} />}
      {scope === 'Individual technician' && <Select label="Report technician" value={technicians[0] ?? ''}
        options={[{ value: '', label: 'Choose a technician' }, ...data.choices.technicians]}
        onChange={value => { setTechnicians(value ? [value] : []); setPreview(null) }} />}
      {scope === 'Multiple technicians' && <label className="select-control">Report technicians
        <select multiple value={technicians} onChange={event => { setTechnicians(selectedValues(event)); setPreview(null) }}>
          {data.choices.technicians.map(name => <option key={name}>{name}</option>)}
        </select></label>}
      {['ASM', 'RSM', 'Director'].includes(scope) && <Select label={'Report ' + scope} value={settings.dimension}
        options={[{ value: '', label: 'Choose a group' }, ...data.choices[scope.toLowerCase()]]} onChange={value => update('dimension', value)} />}
      {scope === 'Scheduled month' && <Select label="Report scheduled month" value={settings.month}
        options={[{ value: '', label: 'Choose a month' }, ...data.months.map(month => ({ value: month, label: formatReleaseMonth(month) }))]}
        onChange={value => update('month', value)} />}
      {scope === 'Individual store' && <label className="select-control">Report store number
        <input value={settings.store} onChange={event => update('store', event.target.value)} /></label>}
      {settings.template === 'Custom Report' && <label className="select-control">Report sections
        <select multiple value={sections} onChange={event => { setSections(selectedValues(event)); setPreview(null) }}>
          {data.sections.map(name => <option key={name}>{name}</option>)}
        </select></label>}
      <Button variant="primary" disabled={report.pending} onClick={() => setPreview({ path: previewPath, refresh: Date.now() })}>Preview equipment report</Button>
    </div>
    {preview && (report.data ? <>
      <h3>{report.data.title}</h3><p>{report.data.context}</p>
      {report.data.has_data ? <EquipmentDownloads parts={report.data.parts} query={reviewedPath} label="equipment" />
        : <p>No report data matches the selected options.</p>}
      {report.data.sections.map(section => <EquipmentReportSection key={section.title + report.data.review}
        section={section} path={reviewedPath} onExpired={onExpired} />)}
      <SectionCenter context={'equipment-'+report.data.title} workspace={path.split('/')[1]}
        filters={{...exportFilters(params), snapshot:path.split('/')[3], review:report.data.review}}
        sections={Object.fromEntries(report.data.sections.map(section=>['templates.'+section.title, section.title]))}/>
    </> : <Pending error={report.error} />)}
  </>
}

function EquipmentSnapshotHistory({ initial, onMap, activation, navigate, preferred, path, snapshot, snapshots, filters, onExpired, initialTech }) {
  const restored = useRef(initial)
  const [technician, setTechnician] = useState(initial?.technician ?? initialTech)
  const [status, setStatus] = useState(initial?.status ?? filters.status ?? '')
  const compatible = snapshots.filter(row => ['cycle', 'scope', 'label'].every(key => row[key] === snapshot[key]))
  const peers = compatible.filter(row => row.date < snapshot.date || (row.date === snapshot.date && row.id < snapshot.id))
  const [peer, setPeer] = useState(() => peers.some(row => String(row.id) === initial?.peer)
    ? initial.peer : String(peers[0]?.id || ''))
  useEffect(() => {
    if (!activation?.comparisonTech) return
    setTechnician(activation.comparisonTech)
    setStatus(filters.status || '')
    setPeer(String(peers[0]?.id || ''))
  }, [activation])
  const params = new URLSearchParams({ ...filters, ...(technician && { technician }), ...(status && { status }) })
  if (!status) params.delete('status')
  const [expanded, setExpanded] = useState(false)
  const trend = useResource(expanded && peers.length ? path + '/history?' + params : null, onExpired)
  const [chosenRun,setChosenRun] = useState(initial?.run || '')
  const {runs,error:runError} = useProgressRuns(navigate && expanded && peer ? path.split('/')[1] : '',snapshot,onExpired,true)
  const published = runs?.filter(r=>r.status.trim().toLowerCase()==='published') || []
  const saved = runs?.filter(r=>r.status.trim().toLowerCase()!=='published') || []
  const run = runs?.some(r=>String(r.id)===chosenRun) ? chosenRun :
    String((published.find(r=>String(r.id)===preferred)||published[0])?.id||'')
  const historical = saved.some(r=>String(r.id)===run)
  const comparisonPath = path + '/compare/' + peer + '?' + params + (run ? '&visit_run='+run : '') +
    (historical ? '&visit_history=1' : '')
  const { data, error } = useResource(expanded && peer && (!navigate || runs || runError) ? comparisonPath : null, onExpired)
  useEffect(() => {
    if (data || error) restored.current = null
  }, [data, error])
  const percent = value => value == null ? '—' : (value * 100).toFixed(1) + '%'
  return <details id="equipment-history" className="panel" onToggle={event => setExpanded(event.currentTarget.open)}><summary>Snapshot history and comparison<SectionHint title="Snapshot history and comparison"/></summary>
    <ViewActions name="history" view="history" params={{...exportFilters(params),peer}}/>
    {peer && <ViewActions name="peer" view="history" params={{...exportFilters(params),peer}}/>}
    {expanded && peers.length > 0 && <>
      <h3>Completion through {snapshot.date}</h3>
      <p className="thresholds">Each snapshot shows closed orders out of eligible orders in the selected scope. Choose a previous snapshot to compare it with #{snapshot.id}.</p>
      {trend.data ? <div className="rankings" aria-label="Snapshot completion history">
        {trend.data.map(row => <button key={row.id} className="rank-row equipment-rank"
          disabled={row.id === snapshot.id} aria-pressed={String(row.id) === peer} onClick={() => setPeer(String(row.id))}>
          <b>{row.date} · #{row.id}</b>
          <span className="progress" aria-hidden="true"><span style={{ width: (row.completion ?? 0) * 100 + '%' }} /></span>
          <strong>{row.completion == null ? 'Unavailable' : percent(row.completion)}</strong>
          <small>{row.total ? row.closed + ' of ' + row.eligible + ' eligible · ' + row.open + ' open' : 'No matching orders'}</small>
        </button>)}
      </div> : <Pending error={trend.error} />}
      <h3>Workbook totals before filters</h3>
    </>}
    <Grid id="id" rows={compatible.map((row, index) => ({ ...row, state: index === 0 ? 'Active' : 'Historical',
      imported_at: row.imported_at ? new Date(row.imported_at).toLocaleString() : null }))}
      columns={{ date: 'Data as of', id: 'Snapshot', state: 'Status', work_orders: 'Work orders',
        file: 'Workbook', imported_by: 'Imported by', imported_at: 'Imported at' }} />
    {peers.length ? <Select label="Comparison snapshot" value={peer}
      options={[{ value: '', label: 'Choose a snapshot' }, ...peers.map(row => ({ value: String(row.id), label: `${row.date} · #${row.id}` }))]}
      onChange={setPeer} /> : <p>This is the baseline for this cycle and scope. {compatible.length > 1
        ? 'Choose a later Snapshot above to compare it with this baseline.'
        : 'A second report with the same cycle and dataset scope is needed to measure change.'}</p>}
    {compatible.length < snapshots.length && <p>Reports from other cycles or scopes are excluded. Switch Reporting cycle or Dataset scope above to review those reports.</p>}
    {expanded && peer && (data ? <>
      <div className="filterbar">
        <Select label="Comparison technician" value={technician} onChange={setTechnician}
          options={[{ value: '', label: 'All technicians' }, ...data.filters.technician.filter(Boolean)]} />
        <Select label="Comparison status" value={status} onChange={setStatus}
          options={[{ value: '', label: 'All statuses' }, ...data.filters.status.filter(Boolean)]} />
      </div>
      {!!runs?.length && <Select label="Comparison schedule" value={run} onChange={setChosenRun}
        options={[...(!published.length?[{value:'',label:'No published schedule'}]:[]),
          ...[...published,...saved].map(r=>({value:String(r.id),label:r.status+' · #'+r.id+' · '+r.run_name}))]} />}
      {runError && <p>Scheduled visits unavailable. {runError}</p>}
      <EquipmentChanges key={comparisonPath} onExpired={onExpired} data={data}
        initial={restored.current?.peer === peer && restored.current.run === run ? restored.current.results : undefined}
        mapLink={run && !historical && ((detail, results) => <Button onClick={() => onMap(run, {...Object.fromEntries(params), ...detail},
          {peer, technician, status, run, results})}>Map matching stores</Button>)}
        path={comparisonPath} previous={peers.find(row => String(row.id) === peer)} current={snapshot} />
      <Grid id="version" rows={data.totals.map(row => ({ ...row, date: row.date.slice(0, 10), completion: percent(row.completion) }))}
        columns={{ version: 'Snapshot', date: 'Data as of', total: 'Work orders', eligible: 'Eligible', closed: 'Completed', open: 'Open',
          accepted: 'Accepted', wip: 'In progress', cancelled: 'Cancelled', unknown: 'Unknown', completion: 'Completion',
          technicians: 'Technicians', workload: 'Workload', open_per_tech: 'Open per technician', stores: 'Stores' }} />
      <p>{data.changed_assignees} common work orders changed assignee. Technician–ASM relationships: {data.relationships_added} added, {data.relationships_absent} absent.</p>
      <p>Absence from a workbook does not establish completion or employment status.</p>
      {data.new_people.length > 0 && <p>Newly listed: {data.new_people.join(', ')}</p>}
      {data.missing_people.length > 0 && <p>No longer listed: {data.missing_people.join(', ')}</p>}
      <h3>ASM rank changes</h3>
      <Grid id="asm_key" rows={data.ranks.map(row => ({ ...row, completion_previous: percent(row.completion_previous), completion_current: percent(row.completion_current) }))}
        columns={{ asm_key: 'ASM', completion_rank_previous: 'Prior completion rank', completion_rank_current: 'Current completion rank',
          workload_rank_previous: 'Prior workload rank', workload_rank_current: 'Current workload rank',
          completion_previous: 'Prior completion', completion_current: 'Current completion', total_previous: 'Prior work orders', total_current: 'Current work orders' }} />
    </> : <Pending error={error} />)}
  </details>
}

const storeStates = { fully_complete: ['Complete', '#00b86b'], partial: ['Partial', '#06b6d4'], not_started: ['Not started', '#ef4444'],
  in_progress: ['In progress', '#ff7a00'], no_data: ['Missing reporting', '#8893a3'] }
const storeRate = value => value == null ? '—' : (value * 100).toFixed(1) + '%'

function EquipmentMonthlyStores({ monthly }) {
  const [month, setMonth] = useState('')
  const [page, setPage] = useState(1)
  const rows = monthly.filter(row => !month || row.scheduled_month.startsWith(month))
  const totals = new Map()
  for (const row of rows) {
    const name = row.scheduled_technician
    if (!totals.has(name)) totals.set(name, { name })
    const group = totals.get(name)
    for (const key of Object.keys(storeStates)) group[key] = (group[key] || 0) + row[key]
  }
  return <Panel title="Monthly store totals">
    <Select label="Store completion chart month" value={month} onChange={value => { setMonth(value); setPage(1) }}
      options={[{ value: '', label: 'All selected months' }, ...[...new Set(monthly.map(row => row.scheduled_month.slice(0, 10)))].sort()
        .map(value => ({ value, label: formatReleaseMonth(value) }))]} />
    <EquipmentStack rows={[...totals.values()]} name="name" fields={storeStates} />
    <Grid rows={rows.slice((page - 1) * 25, page * 25).map(row => ({ ...row, scheduled_month: formatReleaseMonth(row.scheduled_month),
      completion: storeRate(row.completion), store_completion: storeRate(row.store_completion) }))} columns={monthlyFields} />
    {rows.length > 25 && <Pager total={rows.length} page={page} setPage={setPage} allowJump />}
  </Panel>
}

function EquipmentCoverage({ path, scope, kind, onExpired, onStore }) {
  const [open, setOpen] = useState(false)
  const [page, setPage] = useState(1)
  const { data, error } = useResource(open ? path + '?' + new URLSearchParams({ ...scope, page, detail: kind }) : null, onExpired)
  const reported = kind === 'reported'
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>{reported ? 'All reported store progress' : 'Unscheduled stores with work orders'}</summary>
    {open && (!data ? <Pending error={error} /> : <>
      {reported && <>
        <p>{data.total} reported stores · {data.pairs} technician/store pairs · {data.matched} scheduled · {data.mismatches} assignment discrepancies</p>
        <EquipmentStack rows={Object.entries(data.states).map(([status, stores]) => ({ status, stores }))}
          name="status" fields={{ stores: ['Stores', '#2563eb'] }} />
      </>}
      <Grid rows={data.rows.map(row => ({ ...row, completion: storeRate(row.completion),
        scheduled_month: row.scheduled_month ? formatReleaseMonth(row.scheduled_month) : 'Unscheduled',
        assignment_mismatch: row.assignment_mismatch ? 'Review' : '—' }))}
        columns={{ store: 'Store', ...(reported ? { reported_technician: 'Reported technician', current_pmt: 'Current PMT',
          scheduled_technician: 'Scheduled technician', scheduled_month: 'Scheduled month', completion_status: 'Status',
          assignment_mismatch: 'Assignment mismatch' } : { technician: 'Technician' }),
          total: 'Orders', eligible: 'Eligible', closed: 'Complete', open: 'Remaining', completion: 'Completion',
          wip: 'In progress', cancelled: 'Cancelled', unknown: 'Unknown' }}
        action={row => <Button onClick={() => onStore(row.store, scope.source)}>Inspect store {row.store}</Button>} />
      <Pager page={page} total={data.total} setPage={setPage} allowJump />
    </>)}
  </details>
}

function EquipmentPlannedProgress({ activation, path, filters, referenceRevision, thresholds, onExpired, onStore, overviewTech }) {
  const [open, setOpen] = useSectionLoad(activation)
  const [mode, setMode] = useState('Work orders')
  const [selection, setSelection] = useState(null)
  const [page, setPage] = useState(1)
  const [detailKind, setDetailKind] = useState('stores')
  const [storeStatus, setStoreStatus] = useState('')
  const [priority, setPriority] = useState('')
  const [earliest, setEarliest] = useState(false)
  const reset = () => { setSelection(null); setDetailKind('stores'); setStoreStatus(''); setPriority(''); setPage(1); setEarliest(false) }
  const [source, setSource] = useReportingSchedule(reset)
  const params = new URLSearchParams({ ...filters, page, rev: referenceRevision, detail: detailKind, ...(source && { source }),
    ...(overviewTech && { overview_technician: overviewTech }),
    ...(earliest && { earliest: 1 }),
    ...(priority && { priority }),
    ...(storeStatus && detailKind === 'stores' && { store_status: storeStatus }),
    ...(selection?.month && { month: selection.month }), ...(selection?.technician && { technician: selection.technician }) })
  const { data, error } = useResource(open ? path + '?' + params : null, onExpired)
  if (!open) return <p><Button onClick={() => setOpen(true)}>Load schedule progress</Button></p>
  if (!data) return <Pending error={error} />
  const completionField = mode === 'Work orders' ? 'completion' : 'store_completion'
  const run = data.sources.find(row => row.value === data.source)
  const technicians = new Map(data.applicable_pmts.map(name => [name, new Map()]))
  for (const row of data.monthly) {
    if (!technicians.has(row.scheduled_technician)) technicians.set(row.scheduled_technician, new Map())
    technicians.get(row.scheduled_technician).set(row.scheduled_month.slice(0, 10), row)
  }
  return <>
    <div className="filterbar">
      <Select label="Schedule source" value={data.source} options={data.sources} onChange={setSource} />
      <Select label="Completion measure" value={mode} options={['Work orders', 'Fully completed stores']} onChange={setMode} />
    </div>
    {data.source === 'combined' && <p>Current runs {data.sources.find(s=>s.value==='combined').runs.map(id=>'#'+id).join(', ')}.
      Each store counts once using the scheduler’s active-stop, current-owner and recency rules. Review duplicate stops in the store details.
      Historical versions and reference uploads are separate.</p>}
    {data.source !== 'none' && <p><strong>{data.coverage.scheduled_technicians} scheduled technicians · {data.coverage.scheduled_stores} stores</strong>
      {' · '}{data.coverage.unmatched_scheduled_stores} stores without matching reporting records. Not Assigned applies only to this schedule.</p>}
    {data.coverage.inferred_area_stores > 0 && <p role="status">Area inferred from technician for {data.coverage.inferred_area_stores} scheduled stores without a store-level area match.</p>}
    {data.coverage.uncertain_area_stores > 0 && <p role="status">Area unclear for {data.coverage.uncertain_area_stores} scheduled stores assigned to technicians working across areas. Clear organization filters to review them.</p>}
    <ViewActions name="planned" view="planned" params={params}/>
    <p>Uses months from the PMT schedule. Stores without eligible reporting work orders are excluded from the store completion percentage.</p>
    {data.source !== 'none' && <Panel title="Operational priorities" action={<ViewActions name="priorities" view="planned" params={params}/>}>
      <div className="stats">{Object.entries(data.priorities).map(([label, value]) =>
        <Stat key={label} label={label} value={value} detail={priority === label ? 'Filter applied' : 'View scheduled stores'}
          icon={ClipboardList} tone={value ? 'orange' : 'blue'} onClick={() => { reset(); setPriority(priority === label ? '' : label) }} />)}</div>
      {!!data.frequently_unfinished.length && <p>Frequently unfinished equipment: {data.frequently_unfinished.join(', ')}.</p>}
    </Panel>}
    {data.source === 'none' && <p className="empty">Choose a schedule source to see planned completion.</p>}
    <div className="table-wrap"><table><thead><tr><th scope="col">Scheduled technician</th>{data.months.map(month =>
      <th scope="col" key={month}>{formatReleaseMonth(month)}</th>)}</tr></thead>
      <tbody>{Array.from(technicians, ([technician, months]) => <tr key={technician}><th scope="row">{technician}</th>{data.months.map(month => {
        const row = months.get(month)
        const completion = row?.[completionField]
        const value = completion == null ? null : Math.round(completion * 100)
        const selected = selection?.month === month && selection.technician === technician
        return <td key={month}>{row ? <button type="button" className="equipment-heatmap-cell" aria-pressed={selected}
          aria-label={`${technician}, ${formatReleaseMonth(month)} scheduled, ${value == null ? 'No reporting data' : value + '% complete'}`}
          onClick={() => { reset(); if (!selected) setSelection({ month, technician }) }}>
          <strong>{value == null ? 'No Reporting Data' : value + '%'}</strong>
          <Progress value={value} tone={completionTone(completion, thresholds)} />
          <small>{row.scheduled_stores} scheduled · {row.no_data} without data</small>
        </button> : data.source === 'none' ? 'No schedule selected' : 'Not Assigned'}</td>
      })}</tr>)}</tbody>
    </table></div>
    {!!data.monthly.length && <EquipmentMonthlyStores key={data.source} monthly={data.monthly} />}
    <h3>Earlier unfinished months</h3><ViewActions name="earlier" view="planned" params={params}/>
    <Grid id="technician" rows={data.earlier.map(row => ({ ...row, earliest_month: formatReleaseMonth(row.earliest_month) }))}
      columns={{ technician: 'Technician', earliest_month: 'Earliest month', remaining_stores: 'Remaining stores',
        open: 'Open work orders', later_completed_wos: 'Work orders completed in later months' }}
      action={row => <Button onClick={() => {
        reset(); setEarliest(true)
        setSelection({ technician: row.technician, month: data.earlier.find(item => item.technician === row.technician).earliest_month.slice(0, 10) })
      }}>Review earliest for {row.technician}</Button>} />
    {!!data.earlier.length && <label className="checkbox-row"><input type="checkbox" checked={earliest}
      onChange={event => { setEarliest(event.target.checked); setPage(1) }} />Show earliest unfinished months only</label>}
    <h3>{detailKind === 'stores' ? 'Scheduled store details' : 'Outstanding work at scheduled stores'}</h3><ViewActions name="detail" view="planned" params={params}/>
    {priority && <p>{priority} <Button onClick={reset}>Clear operational priority</Button></p>}
    <div className="filterbar">
      <Select label="Scheduled month filter" value={selection?.month || ''} options={[{ value: '', label: 'All months' },
        'Prior months', 'Current month', 'Future months', ...data.months.map(value => ({ value, label: formatReleaseMonth(value) }))]}
        onChange={month => { setSelection({ ...selection, month }); setDetailKind('stores'); setPage(1) }} />
      <Select label="Scheduled technician filter" value={selection?.technician || ''}
        options={[{ value: '', label: 'All technicians' }, ...Array.from(technicians.keys()).filter(Boolean)]}
        onChange={technician => { setSelection({ ...selection, technician }); setDetailKind('stores'); setPage(1) }} />
      {selection?.month && selection.technician && <Select label="Scheduled detail" value={detailKind} options={[{ value: 'stores', label: 'Scheduled stores' },
        { value: 'orders', label: 'Outstanding work orders' }]} onChange={value => { setDetailKind(value); setPage(1) }} />}
      <Button onClick={reset}>Show all scheduled stores</Button>
    </div>
    {detailKind === 'stores' ? <>
    <div className="filterbar">{Object.entries(data.states).map(([state, count]) => <Button key={state}
      variant={storeStatus === state ? 'primary' : 'secondary'} onClick={() => { setStoreStatus(storeStatus === state ? '' : state); setPage(1) }}>
      {state} · {count}</Button>)}</div>
    <Select label="Scheduled store status" value={storeStatus} options={[{ value: '', label: 'All statuses' }, ...data.store_statuses]}
      onChange={value => { setStoreStatus(value); setPage(1) }} />
    <EquipmentStoreProgress rows={data.stores} action={row => <Button onClick={() => onStore(row.store, data.source)}>View scheduled store {row.store}</Button>} />
    </> : <Grid id="wo" rows={data.orders} columns={{ store: 'Store', wo: 'Work order', description: 'Description',
      equipment: 'Equipment', technician: 'Technician', reported_technician: 'Workbook assignee', status: 'Status', raw_status: 'Source status',
      priority: 'Priority', asm: 'ASM', vendor: 'Vendor', dispatched: 'Month dispatched' }}
      action={row => <Button onClick={() => onStore(row.store, data.source)}>View scheduled store {row.store}</Button>} />}
    <Pager page={page} total={data.total} setPage={setPage} />
    <details>
      <summary>Schedule and reporting reconciliation<SectionHint title="Schedule and reporting reconciliation"/></summary>
      {run?.start && <p>{run.label} · {run.start} to {run.end} · Revised {run.revised || 'date unavailable'}.
        Saved totals · {run.technicians ?? '—'} PMTs and {run.stores ?? '—'} stores. The table shows the selected reporting scope.</p>}
      <p>A store can match even when its reported work-order assignee differs from the scheduled technician.</p>
      <Grid rows={[data.coverage]} columns={{ scheduled_technicians: 'Scheduled technicians', reporting_technicians: 'Reporting technicians',
        matched_technicians: 'Matched technicians', scheduled_stores: 'Scheduled stores', matched_stores: 'Matched stores',
        unmatched_scheduled_stores: 'Unmatched scheduled stores', unscheduled_reporting_stores: 'Reporting stores without a schedule' }} />
      <Grid id="technician_key" rows={data.reconciliation} columns={{ technician: 'Technician', scheduled_technician: 'Scheduled as',
        reporting_technician: 'Reported as', current_pmt: 'Current PMT', scheduled_stores: 'Scheduled stores',
        reporting_stores: 'Reporting stores', reporting_wos: 'Reported work orders', current_roster_stores: 'Current roster stores',
        reconciliation: 'Match status' }} />
    </details>
    {['reported', 'unscheduled'].map(kind => <EquipmentCoverage key={kind + data.source + overviewTech} path={path}
      kind={kind} scope={{ ...filters, source: data.source, rev: referenceRevision, overview_technician: overviewTech }}
      onStore={onStore} onExpired={onExpired} />)}
  </>
}

function EquipmentReferenceImport({ busy, setBusy, setPending, importing, path, cycle, onExpired, onSaved }) {
  const [kind, setKind] = useState('organization')
  const [file, setFile] = useState(null)
  const [sheet, setSheet] = useState('')
  const [preview, setPreview] = useState(null)
  const input = useRef(null)
  const [notice, setNotice] = useState(null)
  function clear() {
    input.current.value = ''
    setFile(null)
    setPreview(null)
    setSheet('')
    setNotice(null)
    setPending(false)
  }

  async function upload(confirm) {
    if (!file || busy || importing) return
    setBusy(true)
    setNotice(null)
    const params = new URLSearchParams({ name: file.name, sheet, kind })
    if (!confirm) {
      setPending(true)
      setPreview(previous => previous && { sheets: previous.sheets })
    }
    if (confirm) {
      params.set('confirm', 'true')
      params.set('digest', preview.digest)
    }
    try {
      const result = await api(path + '?' + params, {
        method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file,
      })
      if (confirm) {
        clear()
        setNotice({ text: `Saved ${result.count} reference ${result.count === 1 ? 'row' : 'rows'}.` })
        onSaved()
      } else {
        setPreview(result)
        if (result.sheet) setSheet(result.sheet)
      }
    } catch (error) {
      if (error.status === 401) onExpired()
      else setNotice({ error: true, text: error.message })
    } finally { setBusy(false) }
  }

  return <details id="equipment-references" className="panel"><summary>Organization and schedule references</summary>
    <p>Save supplemental reporting or read-only schedule references for {cycle}.</p>
    <div className="filterbar">
      <Select label="Reference type" disabled={busy || importing} value={kind} options={[{ value: 'organization', label: 'Organization' },
        { value: 'schedule', label: 'Schedule' }]} onChange={value => { if (!file || window.confirm('Discard unsaved reference and change its type?')) { setKind(value); clear() } }} />
      <label>Reference workbook or CSV<input ref={input} type="file" accept=".xlsx,.xlsm,.csv" disabled={busy || importing}
        onChange={event => {
          const next = event.target.files[0] ?? null
          setFile(next); setPending(Boolean(next)); setPreview(null); setSheet(''); setNotice(null)
        }} /></label>
      {preview?.sheets.length > 1 && <Select label="Reference worksheet" disabled={busy || importing} value={sheet}
        options={[{ value: '', label: 'Choose a worksheet' }, ...preview.sheets]}
        onChange={value => { if (!busy) { setSheet(value); setPreview({ sheets: preview.sheets }) } }} />}
      <Button disabled={!file || busy || importing} onClick={() => upload(false)}>Validate reference</Button>
      {file && <Button disabled={busy} onClick={() => {
        if (window.confirm('Discard unsaved reference file and validation preview?')) clear()
      }}>Clear reference file</Button>}
    </div>
    {preview?.digest && <>
      <p>{preview.count.toLocaleString()} valid {preview.count === 1 ? 'row' : 'rows'} in {preview.sheet}. Saving makes this the selected reference type’s latest file for the cycle.</p>
      <Grid id="row" rows={preview.sample} columns={kind === 'schedule' ? { store: 'Store', technician: 'Technician', month: 'Scheduled month' }
        : { store: 'Store', technician: 'Technician', asm: 'ASM', rsm: 'RSM', area: 'Area' }} />
      <Button variant="primary" disabled={busy} onClick={() => upload(true)}>Save reporting reference</Button>
    </>}
    {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.text}</p>}
  </details>
}

function EquipmentReleaseHeatmap({ data, release, onSelect, exportsFor }) {
  const technicians = new Map(data.reported_people.map(name => [name, new Map()]))
  for (const row of data.released_progress) {
    if (!technicians.has(row.technician)) technicians.set(row.technician, new Map())
    technicians.get(row.technician).set(row.release_month.slice(0, 10), row)
  }
  for (const name of Object.keys(data.scheduled_evidence)) {
    if (!technicians.has(name)) technicians.set(name,new Map())
  }
  const missing = (name, month) => data.release_matrix[name]?.[month] ?? 'No Reporting Data'
  const selectedRow = release && technicians.get(release.technician)?.get(release.month)
  return <Panel title="Work order completion by release month" action={<SectionActions {...exportsFor}
    id="equipment.release" title="Work order completion by release month"/>}>
    <p>Uses the workbook’s Month Dispatched field, independent of schedule month. Not Assigned means no assignment in this filtered snapshot for a reported month. Scheduled work without a matching release, missing months and unclear dispatch dates show No Reporting Data. Schedule dates never supply a release date. Select a cell to inspect its work orders.</p>
    {!!technicians.size && <div className="filterbar">
      <Select label="Reported technician for release" value={release?.technician ?? ''}
        options={[{ value: '', label: 'All technicians' }, ...Array.from(technicians.keys()).filter(Boolean)]}
        onChange={technician => onSelect(technician ? { technician, month: [...technicians.get(technician).keys()].sort()[0] || data.release_months[0] } : null)} />
      {release && <Select label="Release month" value={release.month}
        options={data.release_months.map(value => ({ value, label: formatReleaseMonth(value) }))}
        onChange={month => onSelect({ ...release, month })} />}
    </div>}
    {release && (selectedRow ? <p role="status">{selectedRow.total} assigned · {selectedRow.closed} completed · {selectedRow.open} open · {selectedRow.stores} stores
      {' · '}{selectedRow.completion == null ? 'No eligible work orders' : storeRate(selectedRow.completion) + ' complete'}</p>
      : <p>{missing(release.technician, release.month)}</p>)}
    {!technicians.size ? <p className="empty">No work orders have a release month in this cycle for the selected scope.</p> :
      <div className="table-wrap"><table><thead><tr><th scope="col">Reported technician</th>{data.release_months.map(month =>
        <th scope="col" key={month}>{formatReleaseMonth(month)}</th>)}</tr></thead>
        <tbody>{Array.from(technicians, ([technician, months]) => <tr key={technician}>
          <th scope="row">{technician || 'Unassigned'}</th>{data.release_months.map(month => {
            const row = months.get(month)
            const selected = release?.month === month && release.technician === technician
            return <td key={month}>{row ? <button type="button" className="equipment-heatmap-cell" aria-pressed={selected}
              aria-label={`${technician || 'Unassigned'}, ${formatReleaseMonth(month)}, ${row.closed} of ${row.eligible} eligible complete, ${row.open} open`}
              onClick={() => onSelect(selected ? null : { technician, month })}>
              <strong>{row.completion == null ? 'No eligible WOs' : Math.round(row.completion * 100) + '%'}</strong>
              <Progress value={row.completion == null ? null : Math.round(row.completion * 100)} tone={completionTone(row.completion, data.thresholds)} />
              <small>{row.open} open · {row.stores} stores</small></button> : missing(technician, month)}</td>
          })}</tr>)}</tbody>
      </table></div>}
  </Panel>
}

const operationPages = {
  followups: { title: 'Follow-Ups', attachment: true, columns: { issue_title: 'Issue', type: 'Type', store_number: 'Store',
    category: 'Category', priority: 'Priority', owner: 'Responsible employee', person: 'Contact', organization: 'Organization',
    vendor: 'Vendor', date_opened: 'Opened', next_followup_date: 'Next follow-up', due_date: 'Due date',
    completed_date: 'Completed on', status: 'Status' } },
  deferred: { title: 'Deferred Work Orders', attachment: true, columns: { work_order_number: 'Work order', title: 'Title', priority: 'Priority', status: 'Status', due_date: 'Due date' } },
  visits: { title: 'Site Visits', columns: { store_id: 'Store ID', visit_type: 'Visit type', scheduled_date: 'Scheduled', visit_date: 'Visited', status: 'Status' } },
  attendance: { title: 'Call-Off & PTO', columns: { employee_id: 'Employee ID', event_type: 'Event', event_date: 'Start', end_date: 'End', status: 'Status' } },
}

export function OperationsRegister({ workspace, register, role, onExpired, initial, rememberView }) {
  const config = operationPages[register]
  const [lastSearch,rememberSearch]=usePageState('registerSearch',initial?.query || '')
  const [text, setText, query] = useSearch(lastSearch)
  React.useLayoutEffect(()=>rememberSearch(text),[text])
  const [page, setPage] = usePageState('registerPage',1)
  const sorting = useReportOrder(setPage)
  const [selected, setSelected] = useState(null)
  const [editing, setEditing] = useState(initial?.view === 'add' ? 'new' : null)
  const [collapsed, setCollapsed] = useState(false)
  const [dirty, setDirty] = useState(false)
  const [uploadPending, setUploadPending] = useState(false)
  const [saving, setSaving] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [importPending, setImportPending] = useState(false)
  const [scheduleDrafts, setScheduleDrafts] = useState({})
  const [lookupPending, setLookupPending] = useState(false)
  useDraftGuard(() => dirty || uploadPending || importPending || lookupPending)
  function edit(target) {
    if (saving) return
    if (target !== editing && dirty && !window.confirm('Discard unsaved record changes and any selected attachment?')) return
    if (target !== editing) setDirty(false)
    setEditing(target)
    setCollapsed(false)
    setManageLookups(false)
    setDeferredView('')
    setNotice('')
  }
  function attachments(row) {
    if (uploading || selected?.id === row?.id) return
    if (uploadPending && !window.confirm('Discard unsaved attachment selection?')) return
    setUploadPending(false)
    setSelected(row)
  }
  const [manageLookups, setManageLookups] = useState(false)
  const [showHistory, setShowHistory] = useState(false)
  const [attachmentRevision, setAttachmentRevision] = useState(0)
  const [revision, setRevision] = useState(0)
  const [notice, setNotice] = useState('')
  const [queue, setQueue] = usePageState('registerQueue','all')
  const [managed, setManaged] = useState(Boolean(initial?.managed))
  const [deferredView, setDeferredView] = useState(register === 'deferred' &&
    ['scheduled','available','assign','completed','import','reports'].includes(initial?.view) ? initial.view : '')
  useEffect(() => {
    if (managed) rememberView?.('managed')
    else if (register === 'deferred') rememberView?.(editing === 'new' && !collapsed ? 'add' : deferredView)
    else rememberView?.('')
  }, [register, managed, editing, collapsed, deferredView, rememberView])
  const [filters, setFilters] = usePageState('registerFilters',initial?.filters || {})
  const base = 'workspaces/' + workspace + '/operations/' + register
  const params = new URLSearchParams({ q: query, page, revision })
  if (sorting.order) params.set('order', sorting.order)
  if (register === 'followups') {
    params.set('queue', queue)
    appendFollowupFilters(params, filters)
  }
  const { data, error, pending } = useResource(managed ? null : base + '?' + params, onExpired, true)
  const changing = pending || text !== query
  useEffect(() => { if (!uploadPending) setSelected(null) }, [text, page, queue, filters, managed, deferredView, editing, sorting.order])
  const filter = (key, value) => { setFilters(previous => ({ ...previous, [key]: value })); setPage(1) }
  const scopeSwitch = ['followups', 'deferred'].includes(register) && ['Admin', 'Manager'].includes(role) &&
    <Button onClick={() => setManaged(value => !value)}>{managed ? 'Return to workspace' : 'Managed areas'}</Button>
  return <><h1>{config.title}</h1>
    <p>{register==='deferred'?'Review available orders, assign work and track completion and attachments.':'Review open and overdue tasks, update owners and record outcomes.'}</p>
    {managed && <>{scopeSwitch}
    {register === 'followups' ? <ManagedFollowups onExpired={onExpired} /> : <ManagedDeferred onExpired={onExpired} />}
    </>}
    <div hidden={managed}>
    <SectionPage group={register} workspace={workspace} ready={!!config.attachment && !managed && !!data && !changing && !error}
      filters={register==='followups' ? exportFilters(params) : {}}>
    {register === 'followups' && <div className="filterbar">
      <Button variant="primary" disabled={saving} aria-expanded={editing === 'new' && !collapsed} onClick={() => edit('new')}>Add follow-up</Button>
      <Button disabled={editing !== null} aria-expanded={manageLookups} onClick={() => setManageLookups(open => !open)}>
        Manage follow-up dropdowns
      </Button>
      <Button aria-expanded={showHistory} onClick={() => setShowHistory(open => !open)}>Attachment history</Button>
      {scopeSwitch}
    </div>}
    {register === 'deferred' && <div className="filterbar">
      <Button variant="primary" disabled={saving} aria-expanded={editing === 'new' && !collapsed} onClick={() => edit('new')}>Add work order</Button>
      {[['scheduled', 'Scheduled work'], ['available', 'Available work'], ['assign', 'Assign work'],
        ['completed', 'Completed work'], ['import', 'Upload work orders'], ['reports', 'Reports']].map(([value, label]) =>
        <Button key={value} aria-pressed={deferredView === value} onClick={() => {
          if (editing !== null) setCollapsed(true)
          setDeferredView(current => current === value ? '' : value)
        }}>{label}</Button>)}
      {scopeSwitch}
    </div>}
    {['scheduled', 'assign'].map(view => (deferredView === view || scheduleDrafts[view] != null) &&
      <div key={view} hidden={deferredView !== view}>
        <DeferredSchedule base={base + '/schedule'} view={view} revision={scheduleDrafts[view] ?? revision}
          dirty={scheduleDrafts[view] != null}
          retain={keep => setScheduleDrafts(previous => ({...previous, [view]: keep ? previous[view] ?? revision : null}))}
          onExpired={onExpired} onSaved={() => setRevision(value => value + 1)} />
      </div>)}
    {['available', 'completed', 'reports'].includes(deferredView) &&
      <DeferredWorkView key={deferredView} base={base + '/schedule'} view={deferredView} revision={revision} onExpired={onExpired} />}
    {(deferredView === 'import' || importPending) && <div hidden={deferredView !== 'import'}>
      <DeferredImport retain={setImportPending} path={base + '/import'} onExpired={onExpired}
      onSaved={() => { setPage(1); setRevision(value => value + 1) }} />
    </div>}
    {(manageLookups || lookupPending) && <div hidden={!manageLookups}>
      <FollowupLookups retain={setLookupPending} dirty={lookupPending} base={base} onExpired={onExpired} />
    </div>}
    {showHistory && <FollowupAttachmentHistory base={base} revision={revision + attachmentRevision} onExpired={onExpired} />}
    {notice && <p role="status">{notice}</p>}
    {collapsed && editing !== null && <Button onClick={() => edit(editing)}>
      {editing === 'new' ? 'Resume new record' : 'Resume edit'}</Button>}
    {editing !== null && <div hidden={collapsed}>
      <OperationForm focus={editing==='new' ? initial?.focus : null} markDirty={setDirty} setSaving={setSaving} collapse={() => setCollapsed(true)} key={editing} path={base + (editing === 'new' ? '/form' : '/' + editing + '/form')} register={register}
      creating={editing === 'new'} onExpired={onExpired} onClose={() => edit(null)} onSaved={() => {
        setDirty(false); setEditing(null); setNotice(register === 'deferred' ? 'Work order saved.' : 'Follow-up saved.')
        setPage(1); setRevision(value => value + 1)
      }} />
    </div>}
    <Panel title="Workspace records" action={<>
      {register==='deferred' && <ViewActions name="records" view="records" params={params}/>}
      {register==='followups' && queue!=='all' && <ViewActions name="records" only="pdf"/>}
      <SearchBox value={text} onChange={value => { setText(value); setPage(1) }} placeholder="Search records…" /></>}>
      {register === 'followups' && <div className="filterbar">
        <Select label="Follow-up queue" value={queue} options={[
          { value: 'all', label: 'All follow-ups' }, { value: 'open', label: 'Open' },
          { value: 'attention', label: 'Needs attention' }, { value: 'completed', label: 'Completed' },
        ]} onChange={value => { setQueue(value); setFilters({}); setPage(1) }} />
        <details className="extra-tools followup-options">
          <summary>More filters · {followupSummary(filters)}</summary>
          <div className="filterbar">
            <FollowupFilters choices={data?.choices} filters={filters} onChange={filter} />
          </div>
        </details>
        <Button onClick={() => { setFilters({}); setText(''); setPage(1) }}>Clear filters</Button>
        {!changing && !error && (queue === 'all' ? ['csv', 'xlsx', 'pdf'] : ['csv', 'xlsx']).map(format =>
          <a key={format} className="button secondary" href={'/api/' + base + '?' + params + '&format=' + format}>
            <Download size={16} />{format === 'xlsx' ? 'Excel' : format.toUpperCase()}</a>)}
      </div>}
      {data && !error && !changing ? <><Grid {...sorting} rows={data.rows} id="id" columns={config.columns} action={config.attachment ? row => <>
        <Button disabled={saving} onClick={() => edit(row.id)}>Edit {row.issue_title ?? row.title}</Button>
        <Button disabled={uploading} onClick={() => attachments(row)}>Attachments</Button>
      </> : null} />
        <Pager page={page} total={data.total} setPage={setPage} /></> : <Pending error={error} />}
    </Panel>
    </SectionPage>
    {/* Keep the original record mounted through an upload even if a search is
        still resolving when it finishes. Filter changes close idle panels above. */}
    {selected &&
      <Attachments retain={setUploadPending} setUploading={setUploading} key={selected.id} path={base + '/' + selected.id + '/attachments'}
      title={selected.issue_title ?? selected.title} spreadsheets={register === "followups"}
      onUploaded={() => setAttachmentRevision(value => value + 1)} onClose={() => attachments(null)} onExpired={onExpired} />}
    </div>
  </>
}

function DeferredImport({ retain, path, onExpired, onSaved }) {
  const input = useRef(null)
  function clearFile() {
    if (!result && !window.confirm('Discard unsaved work order file and preview?')) return
    input.current.value = ''
    retain(false)
    setPreview(null)
    setFile(null)
    setError('')
  }
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const send = async confirm => {
    if (!file?.size || file.size > 10 * 1024 * 1024) {
      setError('Choose a nonempty Excel or CSV file up to 10 MB.')
      return
    }
    const params = new URLSearchParams({ name: file.name })
    if (confirm) {
      params.set('confirm', 'true')
      params.set('digest', preview.digest)
    } else {
      setPreview(null)
      setResult(null)
    }
    setError('')
    setBusy(true)
    try {
      const data = await api(path + '?' + params, {
        method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file,
      })
      if (confirm) {
        setResult(data)
        retain(false)
        setPreview(null)
        onSaved()
      } else setPreview(data)
    } catch (error) {
      if (error.status === 401) onExpired()
      else setError(error.message)
    } finally {
      setBusy(false)
    }
  }
  return <Panel title="Upload deferred work orders" subtitle="Work order number is required. Existing numbers update the matching work order.">
    <div className="filterbar">
      <a className="button secondary" href={'/api/' + path + '/template'}><Download size={16} />Download upload template</a>
      <label className="select-control">Work order file<input ref={input} type="file" accept=".xlsx,.csv" disabled={busy}
        onChange={event => { retain(Boolean(event.target.files[0])); setFile(event.target.files[0] ?? null); setPreview(null); setResult(null); setError('') }} /></label>
      <Button disabled={!file || busy} onClick={() => send(false)}>Preview work orders</Button>
      {file && <Button disabled={busy} onClick={clearFile}>Clear file</Button>}
    </div>
    {error && <p role="alert">{error}</p>}
    {preview && <>
      {preview.errors.map(message => <p key={message} role="alert">{message}</p>)}
      <p>Showing {preview.preview.length} of {preview.rows} rows</p>
      <Grid rows={preview.preview} columns={Object.fromEntries(preview.columns.map(column => [column, column]))} />
      <Button variant="primary" disabled={!preview.rows || !!preview.errors.length || busy} onClick={() => send(true)}>Import work orders</Button>
    </>}
    {result && <>
      <h3>Last import</h3>
      <DeferredMetrics metrics={result} labels={{ created: 'Created', updated: 'Updated', skipped: 'Skipped' }} />
      {result.errors.length > 0 && <ul aria-label="Skipped row errors">{result.errors.map(message => <li key={message}>{message}</li>)}</ul>}
      {result.warnings.length > 0 && <ul aria-label="Import warnings">{result.warnings.map(message => <li key={message}>{message}</li>)}</ul>}
    </>}
  </Panel>
}

function deferredPeriod(today, period) {
  const day = new Date(today + 'T00:00:00Z')
  const end = new Date(day)
  if (period === 'This week') {
    day.setUTCDate(day.getUTCDate() - ((day.getUTCDay() + 6) % 7))
    end.setTime(day.getTime())
    end.setUTCDate(end.getUTCDate() + 6)
  } else if (period === 'This month') {
    day.setUTCDate(1)
    end.setUTCMonth(end.getUTCMonth() + 1, 0)
  }
  return { start: day.toISOString().slice(0, 10), end: end.toISOString().slice(0, 10) }
}

function DeferredExports({ path, formats }) {
  return <div className="filterbar">{formats.map(format =>
    <a className="button secondary" key={format} href={'/api/' + path + '&format=' + format}>
      <Download size={16} />{format === 'xlsx' ? 'Excel' : format.toUpperCase()}
    </a>)}</div>
}

function DeferredMetrics({ metrics, labels }) {
  return <div className="stats">{Object.entries(labels).map(([key, label]) =>
    <Stat key={key} label={label} value={metrics[key]} icon={ClipboardList} tone={key === 'completed' ? 'green' : 'blue'} />)}
  </div>
}

function DeferredWorkView({ base, view, revision, onExpired }) {
  const [page, setPage] = useState(1)
  const sorting = useReportOrder(setPage)
  const [text, setText, query] = useSearch()
  const path = base + '/' + view + '?' + new URLSearchParams({ page, revision, q: query, order: sorting.order })
  const { data, error } = useResource(text === query ? path : null, onExpired)
  const titles = { available: 'Available deferred work', completed: 'Completed deferred work', reports: 'Deferred work order report' }
  const shared = { work_order_number: 'Work order', store_number: 'Store', title: 'Title', work_order_type: 'Type' }
  const details = {
    available: { ...shared, city: 'City', description: 'Description', priority: 'Priority', status: 'Status',
      assigned_team: 'Assigned team', due_date: 'Due date' },
    completed: { ...shared, completed_date: 'Completed on', assigned_team: 'Assigned team', completed_team: 'Completed team',
      assigned_to: 'Technician', notes: 'Notes' },
    reports: { ...shared, city: 'City', priority: 'Priority', assigned_to: 'Technician', assigned_team: 'Assigned team',
      completed_team: 'Completed team', status: 'Status', due_date: 'Due date', completed_date: 'Completed on' },
  }
  const sectionProps = {view,params:{q:query,order:sorting.order},disabled:!data || text!==query}
  return <Panel title={titles[view]} action={<>{view!=='reports' && <ViewActions {...sectionProps} name={view}/>}
    <SearchBox value={text} placeholder="Search deferred work…"
    onChange={value => { setText(value); setPage(1) }} /></>}>
    {data && text === query ? <>
      {data.metrics && <DeferredMetrics metrics={data.metrics} labels={{ total: 'Total work orders', completed: 'Completed',
        active: 'Open or active', types: 'Work order types' }} />}
      {view === 'reports' && <DeferredExports path={path} formats={['csv', 'xlsx', 'pdf']} />}
      {data.by_type && <Panel title={view === 'completed' ? 'Completed by work order type' : 'Count by work order type'}
        action={<ViewActions {...sectionProps} name={view==='completed'?'completed_type':'by_type'}/>}>
        <Grid rows={data.by_type} columns={{ work_order_type: 'Work order type',
          ...(view === 'reports' ? { status: 'Status' } : {}), count: 'Count' }} />
      </Panel>}
      {data.by_team && <Panel title="Count by assigned and completed team" action={<ViewActions {...sectionProps} name="by_team"/>}>
        <Grid rows={data.by_team} columns={{ assigned_team: 'Assigned team', completed_team: 'Completed team',
          work_order_type: 'Work order type', status: 'Status', count: 'Count' }} />
      </Panel>}
      <Grid {...sorting} rows={data.rows.map(row => ({ ...row, due_date: row.due_date?.slice(0, 10),
        completed_date: row.completed_date?.slice(0, 10) }))} columns={details[view]} />
      <Pager page={page} total={data.total} setPage={setPage} allowJump />
    </> : <Pending error={error} />}
  </Panel>
}

function DeferredSchedule({ base, view, revision, onExpired, onSaved, dirty, retain }) {
  useDraftGuard(() => dirty)
  function clearSelection() {
    if (dirty && !window.confirm('Discard unsaved selections, assignment details and notes?')) return false
    retain(false)
    setSelected([])
    return true
  }
  const assigning = view === 'assign'
  const [period, setPeriod] = useState('This week')
  const [range, setRange] = useState(null)
  const [selected, setSelected] = useState([])
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState(null)
  const query = new URLSearchParams({ revision, ...(range ?? {}) })
  const { data, error, pending } = useResource(base + '/' + view + '?' + query, onExpired, true)
  const toggle = id => setSelected(ids => ids.includes(id) ? ids.filter(value => value !== id) : [...ids, id])
  const save = async event => {
    event.preventDefault()
    if (busy || pending || error || !selected.length) return
    const fields = Object.fromEntries(new FormData(event.currentTarget))
    const ids = selected
    const payload = { ids, date: fields.date, notes: fields.notes }
    if (assigning) {
      payload.employee_id = fields.employee_id ? Number(fields.employee_id) : null
      payload.team_id = fields.team_id ? Number(fields.team_id) : null
      payload.versions = Object.fromEntries(data.work_orders.filter(row => ids.includes(row.id)).map(row => [row.id, row.version]))
    }
    setBusy(true)
    setNotice(null)
    try {
      const result = await post(base + (assigning ? '/assign' : '/complete'), payload)
      setNotice({ text: assigning ? `Assigned ${result.count} work orders.` : `Completed ${result.count} work orders.` })
      setSelected([])
      retain(false)
      onSaved()
    } catch (error) {
      if (error.status === 401) onExpired()
      else setNotice({ error: true, text: error.message })
    } finally {
      setBusy(false)
    }
  }
  return <Panel title={assigning ? 'Assign deferred work' : 'Scheduled deferred work'}
    subtitle={assigning ? 'Select orders and a date. Assign selected work publishes these orders to the schedule, even if you leave the technician and team unassigned.' :
      'Choose a period, then select only the work that has been completed.'}
    action={!assigning && <ViewActions name="scheduled" view="scheduled" only="pdf" disabled={pending || !data || !!error}
      params={range || (data && {start:data.start,end:data.end})}/>}>
    {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.text}</p>}
    {data ? <>
      {!assigning && <div className="filterbar">
        <Select label="Time period" value={period} options={['Today', 'This week', 'This month', 'Custom']} disabled={busy}
          onChange={value => {
            if (!clearSelection()) return
            setPeriod(value)
            if (value !== 'Custom') setRange(deferredPeriod(data.today, value))
          }} />
        {period === 'Custom' && <form className="filterbar" onSubmit={event => {
          event.preventDefault(); if (clearSelection()) setRange(Object.fromEntries(new FormData(event.currentTarget)))
        }}>
          <label className="select-control">Start date<input name="start" type="date" defaultValue={data.start} required /></label>
          <label className="select-control">End date<input name="end" type="date" defaultValue={data.end} required /></label>
          <Button type="submit" disabled={busy}>Apply date range</Button>
        </form>}
      </div>}
      {pending || error ? <Pending error={error} /> : <>
      {!assigning && <>
        <DeferredMetrics metrics={data.metrics} labels={{ scheduled: 'Scheduled work orders', completed: 'Completed',
          active: 'Assigned or active', stores: 'Stores' }} />
        {!error && <DeferredExports path={base + '/scheduled?' + query} formats={['csv', 'xlsx']} />}
      </>}
      <form onSubmit={save} onChange={() => retain(true)}>
        {assigning ? <Grid id="id" rows={data.work_orders} columns={{ number: 'Work order', title: 'Title', status: 'Status' }}
          action={row => <label><input type="checkbox" checked={selected.includes(row.id)} onChange={() => toggle(row.id)} disabled={busy} />
            Select {row.title}</label>} />
          : <Grid id="id" rows={data.rows} columns={{ schedule_date: 'Date', stop: 'Stop', work_order_number: 'Work order',
            title: 'Title', store_number: 'Store', priority: 'Priority', assigned_to: 'Technician', assigned_team: 'Team',
            wo_status: 'Work order status', schedule_status: 'Schedule status', notes: 'Notes' }}
            action={row => row.work_order_id && row.wo_status !== 'Completed' && <label>
              <input type="checkbox" checked={selected.includes(row.work_order_id)} onChange={() => toggle(row.work_order_id)} disabled={busy} />
              Complete {row.title}
            </label>} />}
        <p role="status">{selected.length} {selected.length===1?'work order':'work orders'} selected for {assigning?'assignment':'completion'}</p>
        <div className="filterbar form-fields">
          {assigning && [['employee_id', 'Technician', data.employees], ['team_id', 'Team', data.teams]].map(([name, label, rows]) =>
            <label className="select-control" key={name}>{label}<select name={name} aria-label={label}>
              <option value="">Unassigned</option>{rows.map(row => <option key={row.id} value={row.id}>{row.label}</option>)}
            </select></label>)}
          <label className="select-control">{assigning ? 'Schedule date' : 'Completed date'}
            <input name="date" type="date" defaultValue={assigning ? data.date : data.today} required />
          </label>
          <label className="select-control">{assigning ? 'Assignment notes' : 'Completion note'}<textarea name="notes" maxLength={8000} /></label>
          <Button type="submit" variant="primary" disabled={!selected.length || busy}>{assigning ? 'Assign selected work' : 'Complete selected work'}</Button>
        </div>
      </form>
      </>}
    </> : <Pending error={error} />}
  </Panel>
}

function followupSummary(filters) {
  const labels = { status:'Status', priority:'Priority', vendor:'Vendor', owner:'Assigned to', store:'Store' }
  return Object.entries(filters).filter(([, value]) => value).map(([key, value]) => {
    if (key === 'overdue') return 'Overdue only'
    if (key === 'category') return value === 'blank' ? 'Uncategorized' : 'Category · ' + value.slice('category:'.length)
    return labels[key] + ' · ' + value
  }).join(' / ') || 'Priority, store, owner and more'
}

function appendFollowupFilters(params, filters) {
  for (const [key, value] of Object.entries(filters)) {
    if (key === 'category' && value) params.set(key, value === 'blank' ? '' : value.slice('category:'.length))
    else if (value) params.set(key, value)
  }
}

function FollowupFilters({ choices, filters, onChange, managed = false }) {
  const fields = { ...(managed ? { area: 'Managed area' } : {}), status: 'Status filter', priority: 'Priority filter',
    vendor: 'Vendor filter', owner: 'Assigned to' }
  return <>
    {Object.entries(fields).map(([key, label]) => <Select key={key} label={label} value={filters[key] ?? ''}
      onChange={value => onChange(key, value)} options={[{ value: '', label: 'All' }, ...(choices?.[key] ?? [])]} />)}
    <Select label="Category filter" value={filters.category ?? ''} onChange={value => onChange('category', value)}
      options={[{ value: '', label: 'All' }, { value: 'blank', label: 'Uncategorized' },
        ...(choices?.category ?? []).map(label => ({ value: 'category:' + label, label }))]} />
    <label className="select-control">Store number<input value={filters.store ?? ''} onChange={event => onChange('store', event.target.value)} /></label>
    <label><input type="checkbox" checked={filters.overdue === 'true'} onChange={event => onChange('overdue', event.target.checked ? 'true' : '')} /> Overdue only</label>
  </>
}

export function ManagedFollowups({ onExpired, scope = {} }) {
  const [input, setInput, query] = useSearch()
  const [page, setPage] = useState(1)
  const [filters, setFilters] = useState({})
  const sorting = useReportOrder(setPage)
  const params = new URLSearchParams({ ...scope, q: query, page, order: sorting.order })
  appendFollowupFilters(params, filters)
  const path = 'managed-followups?' + params
  const { data, error, pending } = useResource(path, onExpired, true)
  const changing = pending || input !== query
  return <Panel title="Managed follow-ups" subtitle="Select an individual workspace to make changes."
    action={<><SectionActions id="managed_followups.records" title="Managed follow-ups" filters={exportFilters(params)}/>
      <SearchBox value={input} placeholder="Search managed follow-ups…" onChange={value => { setInput(value); setPage(1) }} /></>}>
    <div className="filterbar">
      <FollowupFilters managed choices={data?.choices} filters={filters} onChange={(key, value) => {
        setFilters(previous => ({ ...previous, [key]: value })); setPage(1)
      }} />
      <Button onClick={() => { setFilters({}); setInput(''); setPage(1) }}>Clear filters</Button>
      {!changing && !error && ['csv', 'xlsx'].map(format => <a key={format} className="button secondary" href={'/api/' + path + '&format=' + format}>
        <Download size={16} />{format === 'csv' ? 'CSV' : 'Excel'}</a>)}
    </div>
    {data && !changing && !error ? <>
      {!!data.totals.unavailable.length && <p role="status">Follow-ups unavailable for {data.totals.unavailable.join(', ')}.</p>}
      <div className="stats">{[['areas', 'Managed areas'], ['open', 'Open follow-ups'], ['overdue', 'Overdue follow-ups'], ['completed', 'Completed']]
        .map(([key, label]) => <Stat key={key} label={label} value={data.totals[key]} icon={ClipboardList} tone={key === 'overdue' ? 'orange' : 'blue'} />)}</div>
      <Grid {...sorting} rows={data.rows.map(row => ({ ...row, date_opened: row.date_opened?.slice(0, 10),
        next_followup_date: row.next_followup_date?.slice(0, 10), due_date: row.due_date?.slice(0, 10),
        completed_date: row.completed_date?.slice(0, 10) }))} columns={{ 'Roll-Up Manager': 'Roll-up manager', 'Managed Area': 'Managed area',
        ...operationPages.followups.columns }} />
      <Pager page={page} total={data.total} setPage={setPage} />
    </> : <Pending error={error} />}
  </Panel>
}

export function ManagedDeferred({ onExpired, scope = {} }) {
  const [text, setText, query] = useSearch()
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)
  const sorting = useReportOrder(setPage)
  const path = 'managed-deferred?' + new URLSearchParams({ ...scope, q: query, status, page, order: sorting.order })
  const { data, error, pending } = useResource(path, onExpired, true)
  const changing = pending || text !== query
  const columns = { 'Roll-Up Manager': 'Roll-up manager', 'Managed Area': 'Managed area',
    work_order_number: 'Work order', store_number: 'Store', city: 'City', title: 'Title', description: 'Description',
    priority: 'Priority', status: 'Status', date_created: 'Created', due_date: 'Due date',
    completed_date: 'Completed on', notes: 'Notes' }
  return <Panel title="Managed deferred work" subtitle="Select an individual workspace to make changes."
    action={<><SectionActions id="managed_deferred.records" title="Managed deferred work"
      filters={{...scope,q:query,status,order:sorting.order}}/>
      <SearchBox value={text} placeholder="Search managed work orders…" onChange={value => { setText(value); setPage(1) }} /></>}>
    {data ? <>
      <div className="filterbar">
        <Select label="Managed work status" value={status} options={[{ value: '', label: 'All' }, ...data.choices.status]}
          onChange={value => { setStatus(value); setPage(1) }} />
        {!changing && !error && <DeferredExports path={path} formats={['csv', 'xlsx']} />}
      </div>
      {changing || error ? <Pending error={error} /> : <>
      {!!data.totals.unavailable.length && <p role="status">Deferred work unavailable for {data.totals.unavailable.join(', ')}.</p>}
      <DeferredMetrics metrics={data.totals} labels={{ areas: 'Managed areas', available: 'Available',
        in_progress: 'In progress', completed: 'Completed' }} />
      <Grid {...sorting} columns={columns} rows={data.rows.map(row => ({ ...row, date_created: row.date_created?.slice(0, 10),
        due_date: row.due_date?.slice(0, 10), completed_date: row.completed_date?.slice(0, 10) }))} />
      <Pager page={page} total={data.total} setPage={setPage} />
      </>}
    </> : <Pending error={error} />}
  </Panel>
}

function FollowupAttachmentHistory({ base, revision, onExpired }) {
  const [input, setInput, query] = useSearch()
  const [page, setPage] = useState(1)
  const params = new URLSearchParams({ q: query, page, revision })
  const { data, error } = useResource(base + '/attachment-history?' + params, onExpired)
  return <Panel title="Follow-up attachment history" action={<SearchBox value={input} placeholder="Search files or follow-ups…"
    onChange={value => { setInput(value); setPage(1) }} />}>
    {input !== query ? <Pending /> : data ? <>
      <Grid id="id" rows={data.rows} columns={{ file_name: 'File', issue_title: 'Follow-up', file_type: 'Type', uploaded_at: 'Uploaded' }}
        action={row => row.available
          ? <a className="button" href={`/api/${base}/${row.related_id}/attachments/${row.id}`}><Download size={16} />Download</a>
          : <span>File unavailable</span>} />
      <Pager page={page} total={data.total} setPage={setPage} />
    </> : <Pending error={error} />}
  </Panel>
}

function FollowupLookups({ retain, dirty, base, onExpired }) {
  const [kind, setKind] = useState('followup_type')
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState(null)
  const path = base + '/options/' + kind
  const { data, error } = useResource(path + '?revision=' + revision, onExpired)
  const labels = { followup_type: 'Follow-up type', category: 'Category', vendor: 'Vendor / person / company' }
  const change = async (payload, form) => {
    setBusy(true)
    setNotice(null)
    try {
      await post(path, payload)
      if (form) { form.reset(); retain(false) }
      setNotice({ text: payload.deactivate ? 'Option deactivated.' : 'Option saved.' })
      setRevision(value => value + 1)
    } catch (error) {
      if (error.status === 401) onExpired()
      else setNotice({ text: error.message, error: true })
    } finally {
      setBusy(false)
    }
  }
  return <Panel title="Follow-up dropdown options">
    <p>Options belong to this workspace. Built-in defaults and values already used on follow-ups stay available.</p>
    <Select label="Dropdown to manage" value={kind} disabled={busy}
      options={Object.entries(labels).map(([value, label]) => ({ value, label }))}
      onChange={value => {
        if (dirty && !window.confirm('Discard unsaved dropdown option?')) return
        retain(false); setKind(value); setNotice(null)
      }} />
    <form key={kind} onChange={() => retain(true)} className="filterbar" onSubmit={event => {
      event.preventDefault()
      change(Object.fromEntries(new FormData(event.currentTarget)), event.currentTarget)
    }}>
      <label className="select-control">Option name<input name="value" required /></label>
      <label className="select-control">Option notes<input name="notes" maxLength={3000} /></label>
      <Button type="submit" variant="primary" disabled={busy}>Add dropdown option</Button>
    </form>
    {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.text}</p>}
    {data ? <Grid id="id" rows={data.map(row => ({ ...row, status: row.active ? 'Active' : 'Inactive' }))}
      columns={{ value: 'Option', status: 'Status', notes: 'Notes' }} action={row => row.active ?
        <Button disabled={busy} onClick={() => change({ deactivate: row.id })}>Deactivate {row.value}</Button> :
        <Button disabled={busy} onClick={() => change({ value: row.value, notes: row.notes ?? '' })}>Reactivate {row.value}</Button>} />
      : <Pending error={error} />}
  </Panel>
}

function OperationForm({ focus, markDirty, setSaving, collapse, path, creating, register, onExpired, onClose, onSaved }) {
  const deferred = register === 'deferred'
  const { data, error } = useResource(path, onExpired)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState('')
  const save = async event => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const file = form.get('attachment')
    form.delete('attachment')
    const values = Object.fromEntries(form)
    for (const field of ['store_id', 'assigned_employee_id']) {
      if (field in values) values[field] = values[field] ? Number(values[field]) : null
    }
    if (file?.size > 10 * 1024 * 1024) {
      setFailure('Attachments must be 10 MB or smaller.')
      return
    }
    setBusy(true)
    setSaving(true)
    setFailure('')
    try {
      const record = { ...values, version: data.values.version }
      if (!creating) {
        for (const key of Object.keys(selections)) {
          if (record[key] === '' && data.values[key] === null) record[key] = null
        }
      }
      if (file?.name) {
        const body = new FormData()
        body.set('record', JSON.stringify(record))
        body.set('attachment', file)
        await api(path, { method: 'POST', body })
      } else {
        await post(path, record)
      }
      onSaved()
    } catch (error) {
      if (error.status === 401) onExpired()
      else setFailure(error.message)
    } finally {
      setSaving(false)
      setBusy(false)
    }
  }
  const fields = deferred ? { work_order_number: 'Work order number', title: 'Work order title', due_date: 'Due date' }
    : { issue_title: 'Follow-up title', organization: 'FM / Facilities Manager',
      date_opened: 'Date submitted/opened', next_followup_date: 'Next follow-up', due_date: 'Due date' }
  const selections = deferred ? { work_order_type: data?.types, priority: data?.priorities }
    : { ...data?.lookups, priority: data?.priorities, status: data?.statuses }
  const labels = { followup_type: 'Follow-up type', category: 'Category', vendor: 'Vendor / person / company',
    priority: 'Priority', status: 'Status', work_order_type: 'Work order type' }
  const description = deferred ? 'description' : 'issue_description'
  const notes = deferred ? 'notes' : 'internal_notes'
  const subject = deferred ? 'work order' : 'follow-up'
  return <Panel title={(creating ? 'New ' : 'Edit ') + subject} action={<div className="filterbar">
    <Button disabled={busy} onClick={collapse}>Collapse form</Button>
    <Button disabled={busy} onClick={onClose}>Close form</Button>
  </div>}>
    {data ? <form onChange={() => markDirty(true)} onSubmit={save}>
      <fieldset disabled={busy} style={{margin:0,padding:0,border:0,minWidth:0}}>
      <div className="filterbar">
        {Object.entries(fields).map(([name, label]) => <label className="select-control" key={name}>{label}
          <input name={name} type={['date_opened', 'next_followup_date', 'due_date'].includes(name) ? 'date' : 'text'}
            required={name === 'issue_title' || name === 'title'} defaultValue={creating && name==='issue_title' && focus?.issue_title || data.values[name] || ''} />
        </label>)}
        {Object.entries(selections).map(([name, options]) => {
          const existing = data.values[name]
          const optional = name === 'vendor' || (!creating && !existing)
          const choices = existing && !options.includes(existing) ? [existing, ...options] : options
          return <label className="select-control" key={name}>{labels[name]}
            <select name={name} aria-label={labels[name]} defaultValue={existing ?? (optional ? '' : choices[0])}>
              {optional && <option value="">{name === 'vendor' ? 'None' : 'Not recorded'}</option>}
              {choices.map(value => <option key={value}>{value}</option>)}
            </select>
          </label>
        })}
        {Object.entries(deferred ? { store_id: data.stores } : { store_id: data.stores, assigned_employee_id: data.employees }).map(([name, options]) =>
          <label className="select-control" key={name}>{name === 'store_id' ? 'Store' : 'Responsible employee'}
            <select name={name} aria-label={name === 'store_id' ? 'Store' : 'Responsible employee'} required={deferred && creating}
              defaultValue={data.values[name] ?? (options.some(row=>row.id===focus?.[name])?focus[name]:'')}>
              <option value="">{name === 'store_id' ? (deferred ? 'Choose a store' : 'No specific store') : 'Unassigned'}</option>
              {options.map(row => <option key={row.id} value={row.id}>{row.label}</option>)}
            </select>
          </label>)}
      </div>
      <div className="filterbar">
        <label className="select-control">{deferred ? 'Description' : 'Comments / details'}<textarea name={description}
          aria-label={deferred ? 'Description' : 'Comments / details'} defaultValue={data.values[description] ?? ''} /></label>
        <label className="select-control">{deferred ? 'Notes' : 'Internal notes'}<textarea name={notes}
          aria-label={deferred ? 'Notes' : 'Internal notes'} defaultValue={data.values[notes] ?? ''} /></label>
        {creating && <label className="select-control">Attachment
          <input name="attachment" type="file" accept={deferred ? '.png,.jpg,.jpeg,.pdf' : '.png,.jpg,.jpeg,.pdf,.xlsx,.csv'} />
        </label>}
        <Button type="submit" variant="primary" disabled={busy}>{busy ? 'Saving…' : 'Save ' + subject}</Button>
      </div>
      </fieldset>
      {failure && <p role="alert">{failure}</p>}
    </form> : <Pending error={error} />}
  </Panel>
}

function Attachments({ retain, setUploading, path, title, spreadsheets, onUploaded, onClose, onExpired }) {
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState(null)
  const { data, error } = useResource(path + '?rev=' + revision, onExpired)
  const upload = async event => {
    event.preventDefault()
    const form = event.currentTarget
    const file = new FormData(form).get('attachment')
    if (!file?.size) { setNotice({ error: true, text: 'Choose a file that is not empty.' }); return }
    if (file.size > 10 * 1024 * 1024) { setNotice({ error: true, text: 'Attachments must be 10 MB or smaller.' }); return }
    setBusy(true)
    setUploading(true)
    setNotice(null)
    try {
      await api(path + '?' + new URLSearchParams({ name: file.name }), {
        method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file,
      })
      form.reset()
      retain(false)
      setRevision(value => value + 1)
      onUploaded?.()
      setNotice({ error: false, text: 'Attachment saved.' })
    } catch (error) {
      if (error.status === 401) onExpired()
      else setNotice({ error: true, text: error.message })
    } finally { setUploading(false); setBusy(false) }
  }
  return <Panel title="Attachments" subtitle={title} action={<Button disabled={busy} onClick={onClose}>Close attachments</Button>}>
    {data ? <div className="attachment-list">{data.length ? data.map(file => <div className="attachment-row" key={file.id}>
      <div><strong>{file.file_name}</strong><br />
        <small>{file.uploaded_at ? new Date(file.uploaded_at + 'Z').toLocaleString() : 'Upload date unavailable'}
          {file.byte_count != null && ' · ' + file.byte_count.toLocaleString() + ' bytes'}</small>
      </div>{file.available
        ? <a className="button" href={'/api/' + path + '/' + file.id}><Download size={16} />Download</a>
        : <span className="badge gray">File unavailable</span>}
    </div>) : <p>No attachments yet.</p>}</div> : <Pending error={error} />}
    <form className="inline-edit" onSubmit={upload}>
      <label>{spreadsheets ? 'Add PDF, photo, or spreadsheet' : 'Add PDF, PNG, or JPEG'}<input type="file" name="attachment" onChange={event => retain(!!event.target.files.length)} accept={spreadsheets ? '.pdf,.png,.jpg,.jpeg,.xlsx,.csv' : '.pdf,.png,.jpg,.jpeg'} required disabled={busy} /></label>
      <Button variant="primary" type="submit" disabled={busy}>{busy ? 'Saving…' : 'Save attachment'}</Button>
      {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.text}</p>}
    </form>
  </Panel>
}

function EquipmentImport({ canImport, setImporting, path, onImported, onExpired }) {
  const [file, setFile] = useState(null)
  const [sheet, setSheet] = useState('')
  const [preview, setPreview] = useState(null)
  const [cycle, setCycle] = useState('')
  const [date, setDate] = useState('')
  const [region, setRegion] = useState('')
  const [fullRegion, setFullRegion] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState(null)

  const [dirty, setDirty] = useState(false)
  useDraftGuard(() => dirty)
  async function run(confirm = false) {
    if (confirm && !canImport) return
    if (!file || busy) return
    if (file.size > 32 * 1024 * 1024) {
      setMessage({ error: true, text: 'The workbook must be 32 MB or smaller.' })
      return
    }
    setBusy(true)
    setMessage(null)
    if (confirm) setImporting(true)
    else { setPreview(previous => previous && { sheets: previous.sheets }); setDirty(true) }
    const params = new URLSearchParams({ name: file.name, sheet })
    if (confirm) {
      for (const [key, value] of Object.entries({
        confirm: 'true', digest: preview.digest, cycle, date, label: region, full_region: String(fullRegion),
      })) params.set(key, value)
    }
    try {
      const result = await api(path + '?' + params, {
        method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file,
      })
      if (confirm) {
        setMessage({ error: false, text: (result.created ? 'Reporting snapshot saved.' : 'This snapshot was already imported.') + ' Snapshot #' + result.id })
        setDirty(false)
        if (result.historical) setMessage({error:false, text:'Saved historical snapshot #' + result.id + '. Current evidence remains #' + result.active + '.'})
        onImported(result)
      } else {
        setPreview(result)
        if (result.sheet) {
          setSheet(result.sheet)
          setCycle(result.cycle)
          setDate(result.date)
        }
      }
    } catch (error) {
      if (error.status === 401) onExpired()
      else setMessage({ error: true, text: error.message })
    } finally {
      setBusy(false)
      if (confirm) setImporting(false)
    }
  }

  return <Panel title="Import equipment workbook" help="Preview the workbook, check its scope and reporting date, then save the snapshot. For example, compare two January uploads for the same area. A missing order needs review. Saving evidence leaves published visits unchanged.">
    <details id="equipment-import" className="import-controls"><summary>Upload and validate a reporting workbook</summary>
      <div className="inline-edit"><label>Workbook<input type="file" accept=".xlsx,.xlsm,.csv" disabled={busy} onChange={event => {
        setDirty(!!event.target.files.length); setFile(event.target.files[0] ?? null); setSheet(''); setPreview(null); setMessage(null); setFullRegion(false); setRegion('')
      }} /></label>
      {preview?.sheets?.length > 1 && <Select label="Worksheet" disabled={busy} value={sheet} onChange={value => {
        setDirty(true); setSheet(value); setFullRegion(false); setRegion(''); setMessage(null); setPreview({ sheets: preview.sheets })
      }} options={[{ label: 'Choose worksheet', value: '' }, ...preview.sheets]} />}
      <Button variant="primary" disabled={!file || busy} onClick={() => run()}>{busy ? 'Processing…' : 'Validate workbook'}</Button></div>
      {preview && !preview.digest && <p>Choose the worksheet and validate it.</p>}
      {preview?.digest && <>
        <p>{file.name} · {preview.sheet} · Detected cycle {preview.detected_cycles.join(', ') || 'not found'}</p>
        <p>As of {preview.date} · {preview.date_source} · {preview.scope} · {preview.label}</p>
        <Grid rows={[preview.counts]} columns={{ total_rows: 'Source rows', assignees: 'Assignees', named_asms: 'ASMs',
          rsms: 'RSMs', directors: 'Directors', 'Closed Complete': 'Completed', Accepted: 'Accepted',
          'Work In Progress': 'In progress', Other: 'Unmapped', Cancelled: 'Cancelled' }} />
        <div className="import-counts">{[['Work orders', 'unique_work_orders'], ['Stores', 'unique_stores'], ['Invalid rows', 'invalid_rows'], ['Identical duplicates', 'identical_duplicates'], ['Conflicting duplicates', 'conflicting_duplicates']].map(([label,key]) =>
          <span key={key}><b>{preview.counts[key]}</b>{label}</span>)}</div>
        {preview.issues.length > 0 && <details><summary>Validation details</summary>
          <p>Up to 100 source rows shown. Identical duplicates count once. Correct invalid or conflicting rows before importing.</p>
          <Grid rows={preview.issues.map(([row, wo, issue]) => ({ row, wo, issue }))} columns={{ row: 'Source row', wo: 'Work order', issue: 'Issue' }} />
        </details>}
        {preview.valid ? <form className="inline-edit" onChange={() => { setDirty(true); setMessage(null) }} onSubmit={event => { event.preventDefault(); run(true) }}>
          <label>Workbook reporting cycle<input disabled={busy} value={cycle} readOnly={Boolean(preview.cycle)} onChange={event => setCycle(event.target.value)} pattern="20[0-9]{2} H[12]" placeholder="2027 H1" required /></label>
          <label>As-of date<input disabled={busy} type="date" value={date} onChange={event => setDate(event.target.value)} required /></label>
          {preview.scope !== 'ASM-only report' && <label className="checkbox-row"><input disabled={busy} type="checkbox" checked={fullRegion} onChange={event => setFullRegion(event.target.checked)} /> Covers the full named region</label>}
          {fullRegion && <label>Regional series<input disabled={busy} value={region} onChange={event => setRegion(event.target.value)} required maxLength={120} /></label>}
          <Button type="submit" variant="primary" disabled={busy || !canImport}>Import snapshot</Button>
          {!canImport && <span role="status">Save or clear the pending organization or schedule reference before importing another snapshot.</span>}
        </form> : <p role="alert">Correct invalid or conflicting work orders before importing.</p>}
      </>}
      {message && <p role={message.error ? 'alert' : 'status'}>{message.text}</p>}
    </details>
  </Panel>
}

const CARRYOVER_STATUSES = ['Open Carryover', 'Resolved / Completed', 'Excluded / Invalid']
const CarryoverPlanner = lazy(() => import('./PmtPlanning').then(module => ({ default: module.CarryoverPlanner })))

function CarryoverMap({ data, fitKey }) {
  const [only, setOnly] = useState(false)
  const points = new Map((only ? [] : data.territory).map(row => [row.id, row]))
  for (const row of data.details) {
    if (row.Coordinates === 'Available') points.set(row.store_id, {
      ...row, id: row.store_id, store_number: row.Store, evidence: true,
    })
  }
  const stores = Array.from(points.values())
  const color = name => data.colors[name] || '#9ca3af'
  return <>
    <div className="filterbar">
      <label className="checkbox-row"><input type="checkbox" checked={only} onChange={event => setOnly(event.target.checked)} />
        Show carryover only</label>
      <span>{stores.length} mapped stores · Orange ring indicates prior-cycle carryover</span>
      {Array.from(new Set(stores.map(row => row['Current PMT']))).sort().map(name =>
        <span className="legend" key={name}><i style={{background:color(name)}} />{name}</span>)}
    </div>
    {stores.length ? <Suspense fallback={<Pending />}><GeographicMap warehouses title="PMT carryover map" stores={stores}
      fitKey={fitKey + only} colorFor={row => color(row['Current PMT'])} haloFor={row => row.evidence && '#c2410c'}
      describe={row => [row.Address, row.City, row['Current PMT'], ...(row.evidence ? [
        'Source cycle · ' + row['Source Cycle'], 'Cancelled WOs · ' + row['Cancelled WOs'],
        'Previous PMT · ' + (row['Previous PM Tech'] || '—'), row['Current Schedule Status'],
        row.Priority ? 'Routing priority' : 'Priority paused',
      ] : ['Normal current-cycle store'])].filter(Boolean)} /></Suspense>
      : <p>No stores with usable coordinates match this view.</p>}
  </>
}

const BacklogRotation = lazy(() => import('./PmtRotation'))

export function PmtCarryover({ navigate, workspace, onExpired, initialTechnician = '', initialScope = 'all', rememberTechnician }) {
  const enabled = useEnabled()
  const [opened, setOpened] = useState(false)
  const [planning, setPlanning] = useState(false)
  const endpoint = 'workspaces/' + workspace + '/pmt-carryover'
  const [technician, setTechnician] = useState(initialTechnician)
  const [scope, setScope] = useState(initialScope)
  const [input, setInput, query] = useSearch()
  const [showMap, setShowMap] = useState(false)
  const [reviews, setReviews] = useState(false)
  const [imports, setImports] = useState(false)
  const [revision, setRevision] = useState(0)
  const params = { q: query, scope, ...(technician ? { technician } : {}) }
  const { data, error, pending } = useResource(endpoint + '?' + new URLSearchParams({ ...params, map: showMap, rev: revision }), onExpired, true)
  const changing = pending || input !== query
  const missing = technician && data && !pending && !error && !data.summary.some(row => String(row.employee_id) === technician)
  useEffect(() => {
    if (data && !pending && !error) rememberTechnician(missing ? '' : technician, scope)
  }, [rememberTechnician, data, pending, error, missing, technician, scope])
  const rows = data?.details ?? []
  const reports = scheduleReports(workspace,'backlog',params,
    ['summary','details',!!data?.unresolved.length && 'unresolved'], !!data && !changing && !missing && !error)
  return <>
    <h1>Carryover &amp; Backlog</h1>
    <p>Choose a technician to check unfinished stores. A store can have several cancelled work orders. Verify later visits before giving a return trip priority.</p>
    {enabled('Published schedules') && enabled('equipment') && <Suspense fallback={<Pending />}>
      <FinalEquipmentReview navigate={navigate} workspace={workspace} onExpired={onExpired} />
    </Suspense>}
    {enabled('PMT Monthly Scheduler') && <details className="help-section" onToggle={event => { if (event.currentTarget.open) setOpened(true) }}>
      <summary>Manage schedule backlog and rotation gaps<SectionHint title="Manage schedule backlog and rotation gaps"/></summary>
      {opened && <Suspense fallback={<Pending />}>
        <BacklogRotation workspace={workspace} endpoint={'workspaces/' + workspace + '/pmt-planning'} onExpired={onExpired} />
      </Suspense>}
    </details>}
    {!data ? <Pending error={error} /> : <>
      {error && <p role="alert">{error}</p>}
      <div className="stats">{Object.entries(data.totals).map(([label, value], i) =>
        <Stat key={label} icon={ClipboardList} tone={['blue','violet','orange','mint'][i % 4]} label={label} value={value} />)}</div>
      <Panel title="Current technician backlog" action={reports.action('summary')} subtitle="Prior-cycle cancelled work orders matched to current stores and assignments">
        <Grid rows={data.summary} id="employee_id" columns={{
          'Current PMT': 'Technician', 'Assigned Stores': 'Assigned', 'Carryover Stores': 'Carryover',
          'Cancelled WOs': 'Cancelled WOs', 'Normal Stores': 'Normal stores', 'Carryover Scheduled': 'Scheduled', '% Carryover': 'Carryover %',
        }} action={row => <Button onClick={() => {
          setScope('assigned'); setTechnician(String(row.employee_id)); setPlanning(false); setInput('')
        }}>Review {row['Current PMT']}</Button>} />
      </Panel>
      <Panel title="Carryover store evidence" action={<div className="filterbar">
        <SearchBox value={input} onChange={setInput} placeholder="Find store or technician…" />{reports.action('details')}</div>}>
        {missing && <p role="alert">The selected technician has no current assignments here. Choose another technician.</p>}
        <div className="filterbar">
          <Select label="Technician" value={technician} onChange={value => { setTechnician(value); setPlanning(false) }} options={[
            { value: '', label: 'All technicians' }, ...(missing ? [{ value: technician, label: 'Unavailable technician' }] : []),
            ...data.summary.map(row => ({ value: String(row.employee_id), label: row['Current PMT'] })),
          ]} />
          <Select label="Assignment status" value={scope} onChange={value => { setScope(value); setTechnician('') }}
            options={[{ value: 'all', label: 'All stores' }, { value: 'assigned', label: 'Assigned' }, { value: 'unassigned', label: 'Unassigned' }]} />
          <Button onClick={() => setShowMap(value => !value)}>{showMap ? 'Hide carryover map' : 'Show carryover map'}</Button>
          <Button onClick={() => setReviews(value => !value)}>{reviews ? 'Close carryover review' : 'Review status and routing priority'}</Button>
          {enabled('PMT Monthly Scheduler') && <Button disabled={!Number(technician) || pending || !!missing || !!error} onClick={() => setPlanning(value => !value)}>
            {planning && technician ? 'Close priority planner' : 'Build priority route'}
          </Button>}
          {enabled('PMT Monthly Scheduler') && !technician && <small>Select a technician to build a priority route.</small>}
        </div>
        {changing || error ? (!error && <Pending />) : <>
        {!missing && <div className="download-row">{['xlsx', 'pdf'].map(format => <a key={format} className="button"
          href={'/api/' + endpoint + '?' + new URLSearchParams({ ...params, format })}>
          <Download size={15} />{format === 'xlsx' ? 'Carryover Excel' : 'Carryover PDF'}
        </a>)}</div>}
        {showMap && data.territory && <CarryoverMap data={data} fitKey={JSON.stringify(params)} />}
        <Grid rows={rows.map(row => ({ ...row, Priority: row.Priority ? 'Priority' : 'Normal' }))} id="store_id"
          columns={{ Store: 'Store', Address: 'Address', City: 'City', 'Current PMT': 'Technician',
          'Cancelled WOs': 'Cancelled WOs', 'Source Cycle': 'Source cycle', 'Current Schedule Status': 'Schedule status',
          'Last Completed': 'Last completed', 'Previous PM Tech': 'Previous PMT', 'WO Numbers': 'Work orders',
          Priority: 'Priority', Status: 'Status', Coordinates: 'Coordinates' }} />
        </>}
      </Panel>
      {enabled('PMT Monthly Scheduler') && planning && !!Number(technician) && <Suspense fallback={<Pending />}>
        <CarryoverPlanner key={technician} workspace={workspace} technician={technician} onExpired={onExpired}
          refresh={() => setRevision(value => value + 1)} />
      </Suspense>}
      {!!data.unresolved.length && <Panel title="Unmatched or out-of-scope evidence" action={reports.action('unresolved')}>
        <Grid rows={data.unresolved} columns={{ Store: 'Store', 'Source Cycle': 'Source cycle', 'Raw Store Value': 'Original value',
          Location: 'Location', 'Previous PM Tech': 'Previous PMT', 'Cancelled WOs': 'Cancelled WOs', Reason: 'Reason' }} />
      </Panel>}
      {reports.center}
      <Panel title="Prior-cycle workbook uploads">
        <Button onClick={() => setImports(value => !value)}>{imports ? 'Close workbook import' : 'Import cancelled PM work orders'}</Button>
      </Panel>
      {imports && <CarryoverImport endpoint={endpoint + '/imports'} onExpired={onExpired}
        revision={revision} onSave={() => setRevision(value => value + 1)} />}
      {reviews && <CarryoverReview endpoint={endpoint} revision={revision} onExpired={onExpired}
        onSave={() => setRevision(value => value + 1)} />}
    </>}
  </>
}

function CarryoverReview({ endpoint, revision, onExpired, onSave }) {
  const path = endpoint + '/records'
  const { data, error } = useResource(path + '?rev=' + revision, onExpired)
  const [selected, setSelected] = useState('')
  const [notice, setNotice] = useState('')
  const row = data?.find(record => String(record.id) === selected)
  return <Panel title="Review carryover evidence" subtitle="A reason and confirmation are required for a status or routing-priority change.">
    {notice && <p role="status">{notice}</p>}
    {!data ? <Pending error={error} /> : <Select label="Store and source cycle" value={selected} onChange={value => { setSelected(value); setNotice('') }}
      options={[{ value: '', label: 'Choose a record' }, ...data.map(record => ({
        value: String(record.id), label: [record.store || 'Unidentified store', record.cycle, record.status].join(' · '),
      }))]} />}
    {row && <CarryoverReviewForm key={row.id + ':' + row.version} path={path} row={row} onExpired={onExpired}
      onSave={() => { setNotice('Carryover review saved.'); onSave() }} />}
  </Panel>
}

function CarryoverReviewForm({ path, row, onExpired, onSave }) {
  const [status, setStatus] = useState(row.status)
  const [priority, setPriority] = useState(row.priority)
  const [confirmed, setConfirmed] = useState(false)
  const [reason, setReason] = useState('')
  const [pending, setPending] = useState(false)
  const [problem, setProblem] = useState('')
  async function submit(event) {
    event.preventDefault()
    setPending(true)
    setProblem('')
    try {
      await post(path + '/' + row.id, { status, priority, confirm: confirmed, reason, version: row.version })
      onSave()
    } catch (error) {
      if (error.status === 401) onExpired()
      else setProblem(error.message)
    } finally { setPending(false) }
  }
  return <>
    {row.reason && <p>Last review by {row.reviewer || 'Unknown'} · {row.reason}</p>}
    <form className="inline-edit" onSubmit={submit}>
      <Select label="Review status" value={status} onChange={setStatus} options={CARRYOVER_STATUSES} />
      <label>Reason or completion reference<input value={reason} maxLength={1000} required onChange={event => setReason(event.target.value)} /></label>
      <label className="checkbox-row"><input type="checkbox" checked={priority} onChange={event => setPriority(event.target.checked)} />Use as routing priority while open</label>
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />Confirm carryover change</label>
      <Button variant="primary" type="submit" disabled={pending || !confirmed || !reason.trim()}>Save carryover review</Button>
    </form>
    {problem && <p role="alert">{problem}</p>}
  </>
}

function CarryoverImport({ endpoint, onExpired, revision, onSave }) {
  const { data, error } = useResource(endpoint + '?rev=' + revision, onExpired, true)
  const [file, setFile] = useState(null)
  const [cycle, setCycle] = useState('')
  const [customDates, setDates] = useState(null)
  const dates = customDates || data?.previous || { start: '', end: '' }
  const [preview, setPreview] = useState(null)
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState(null)
  const invalidRange = dates.start && dates.end && (dates.start > dates.end || dates.end > data?.latest)
  const valid = !!file && !!dates.start && !!dates.end && !invalidRange
  function resetReview() { setPreview(null); setConfirmed(false); setMessage(null) }
  function chooseCycle(value) {
    setCycle(value)
    const run = data.cycles.find(item => String(item.id) === value)
    setDates(run ? { start: run.start, end: run.end } : null)
    resetReview()
  }
  async function run(save, scope, page = 1) {
    if (busy) return
    setBusy(true)
    if (!save) setConfirmed(false)
    setMessage(null)
    try {
      const params = new URLSearchParams({
        name: file.name, ...dates, ...(save ? { confirm: 'true', review: preview.review }
          : scope ? { scope, page, review: preview.review } : {}),
      })
      const result = await api(endpoint + '?' + params, {
        method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file,
      })
      if (save) {
        setConfirmed(false)
        onSave()
        setMessage({ text: result.created ? 'Cancelled work order import saved. Import #' + result.id
          : 'This workbook was already imported for this cycle. Import #' + result.id })
      } else setPreview(result)
    } catch (error) {
      setConfirmed(false)
      if (error.status === 409) setPreview(null)
      if (error.status === 401) onExpired()
      else setMessage({ text: error.message, error: true })
    } finally { setBusy(false) }
  }
  return <Panel title="Import prior-cycle cancelled PM work orders" help="Choose the earlier period and check store matches before saving. For example, review a canceled January order against later visits before scheduling a return. Importing history alone adds no visits."
    subtitle="Validate cancelled planned-maintenance work orders and match them to current workspace stores.">
    {error && data && <p role="alert">{error}</p>}
    {!data ? <Pending error={error} /> : <>
      <div className="inline-edit">
        <Select label="Source cycle" value={cycle} onChange={chooseCycle} disabled={busy}
          options={[{ value: '', label: 'Enter prior cycle dates' }, ...data.cycles.map(run => ({
            value: String(run.id), label: run.name + ' · ' + run.start + ' to ' + run.end,
          }))]} />
        <label>Cycle start<input type="date" max={data.latest} value={dates.start} readOnly={!!cycle || busy}
          onChange={event => { setDates({ ...dates, start: event.target.value }); resetReview() }} /></label>
        <label>Cycle end<input type="date" max={data.latest} value={dates.end} readOnly={!!cycle || busy}
          onChange={event => { setDates({ ...dates, end: event.target.value }); resetReview() }} /></label>
        <label>Cancelled work order workbook<input type="file" accept=".xlsx,.xls,.csv" disabled={busy}
          onChange={event => { setFile(event.target.files[0] ?? null); resetReview() }} /></label>
        <Button variant="primary" disabled={!valid || busy} onClick={() => run(false)}>Preview cancelled work orders</Button>
      </div>
      {invalidRange && <p role="alert">Choose a cycle ending before today and on or after its start date.</p>}
      {busy && <p role="status">Checking the workbook against current assignments…</p>}
      {preview && <>
        <div className="import-counts">{Object.entries(preview.counts).map(([label,value]) => <span key={label}><b>{value}</b>{label}</span>)}</div>
        <p className="thresholds">Cancelled or canceled PM work only. A populated work type takes precedence over the fallback classifications.</p>
        <Grid rows={preview.filters.map(row => ({ ...row, fallback: row.fallback.join(', ') || '—' }))}
          columns={{ sheet: 'Worksheet', state: 'Status column', work_type: 'Work type column', fallback: 'Fallback classification columns' }} />
        <fieldset disabled={busy} style={{ border: 0, padding: 0, minWidth: 0 }}>
          <div className="filterbar">
            <Button aria-pressed={preview.scope === 'all'} disabled={preview.scope === 'all'}
              onClick={() => run(false, 'all')}>All identifiers ({preview.row_count})</Button>
            <Button aria-pressed={preview.scope === 'review'} disabled={preview.scope === 'review' || !preview.needs_review}
              onClick={() => run(false, 'review')}>Unmatched or assignment review ({preview.needs_review})</Button>
          </div>
          <Grid rows={preview.rows} id="key" columns={preview.scope === 'review'
            ? { 'Raw Store Value': 'Original value', Store: 'Store', Location: 'Location', 'Previous PM Tech': 'Previous PMT',
              'Cancelled WOs': 'Cancelled WOs', Reason: 'Review reason' }
            : { Store: 'Store', 'Cancelled WOs': 'Cancelled WOs', 'Current PMT': 'Current PMT',
              'Previous PM Tech': 'Previous PMT', Match: 'Match', Priority: 'Priority', Reason: 'Review reason' }} />
          {preview.total > 250 && <Pager page={preview.page} size={250} total={preview.total}
            setPage={page => run(false, preview.scope, page)} allowJump />}
        </fieldset>
        <p>Saving imports the complete workbook for {dates.start} through {dates.end}, including all {preview.needs_review} records flagged for review.</p>
        <div className="inline-edit">
          <label className="checkbox-row"><input type="checkbox" disabled={busy} checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />Confirm import for this source cycle</label>
          <Button variant="primary" disabled={!confirmed || !preview.row_count || busy} onClick={() => run(true)}>Save cancelled work order import</Button>
        </div>
      </>}
      {message && <p role={message.error ? 'alert' : 'status'}>{message.text}</p>}
      {!!data.history.length && <><h3>Import history</h3><Grid rows={data.history} id="id" columns={{ file: 'File', cycle: 'Source cycle',
        uploaded: 'Uploaded rows', cancelled: 'Cancelled PM rows', stores: 'Unique stores', matched: 'Matched', unmatched: 'Unmatched', imported: 'Imported', actor: 'Imported by' }} /></>}
    </>}
  </Panel>
}
