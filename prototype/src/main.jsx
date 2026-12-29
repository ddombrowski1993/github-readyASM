import {DailyProvider, PageLinks, PageMemory, savedHome} from './everyday'
import {HelpScope, PageHint} from './ContextHelp'
import FieldSearch from './FieldSearch'
import { ServiceDrafts } from './ServiceDrafts'
import {mayLeavePage} from './draftGuard'
import { Availability, pageKey, label as moduleLabel } from './availability'
import React, { lazy, Suspense, useCallback, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ArrowRight, CircleHelp, Building2, ChevronDown, ChevronsLeft, Eye, EyeOff, LogOut, Menu, Moon, Settings as SettingsIcon, Shield, Sun, Undo2, Users, X } from 'lucide-react'
import { Navigation, landing, modernPages, permitted, sidebarState } from './navigation'
import Setup, {SetupBar} from './Setup'
import { Brand, Button, IconButton, Select } from './ui'
import { api, LiveDashboard, LiveDirectory, post } from './live'
import { MapWorkspace, PreferenceOwner, remember } from './preferences'
import './styles.css'
import Showcase from './Showcase'

// Keep specialist tools out of the login and dashboard bundle.
function workflow(name) {
  const Page = lazy(() => import('./workflows').then(module => ({default: module[name]})))
  return function WorkspacePage(props) {
    return <Suspense fallback={<p className="loading" role="status">Loading workspace…</p>}>
      <Page {...props} />
    </Suspense>
  }
}
const EquipmentReporting = workflow('EquipmentReporting')
const OperationsRegister = workflow('OperationsRegister')
const PmtCarryover = workflow('PmtCarryover')
const PublishedSchedules = workflow('PublishedSchedules')
const WorkOrderRegister = workflow('WorkOrderRegister')
const WorkspaceMap = workflow('WorkspaceMap')
const ModuleControls = lazy(() => import('./ModuleControls'))
const Help = lazy(() => import('./Help'))
const WorkspaceUndo = lazy(() => import('./WorkspaceUndo'))
const ManagerTools = lazy(() => import('./ManagerTools'))
const Attendance = lazy(() => import('./Attendance'))
const Forms = lazy(() => import('./forms/Workspace'))
const FormsNotice = lazy(() => import('./forms/Notice'))
const Turnover = lazy(() => import('./Turnover'))
const SiteVisits = lazy(() => import('./SiteVisits'))
const Landscaping = lazy(() => import('./Landscaping'))
const BetServices = lazy(() => import('./BetServices'))
const PmtReconciliation = lazy(() => import('./PmtReconciliation'))
const GpsActivity = lazy(() => import('./GpsActivity'))
const Reports = lazy(() => import('./Reports'))
const Weather = lazy(() => import('./Weather'))
const CalibrationPlanning = lazy(() => import('./CalibrationPlanning'))
const BetPlanning = lazy(() => import('./BetPlanning'))
const ViewSchedule = lazy(() => import('./ViewSchedule'))
const PmtPlanning = lazy(() => import('./PmtPlanning'))
const AccountProfile = lazy(() => import('./AccountProfile'))
const RegisterAccount = lazy(() => import('./RegisterAccount'))
const RecoverAccount = lazy(() => import('./RecoverAccount'))
const AdminAccounts = lazy(() => import('./AdminAccounts'))
const WorkspaceSettings = lazy(() => import('./WorkspaceSettings'))

const operations = { 'Follow-Ups': 'followups', 'Deferred Work Orders': 'deferred' }
const legacyPaths = {
  dashboard: '/', Employees: '/Employees', Stores: '/Stores', 'Areas & Maps': '/Map_Center',
  'View Schedule': '/View_Schedule', 'Published schedules': '/View_Schedule', 'PMT Monthly Scheduler': '/PMT_Monthly_Scheduler',
  'Schedule reconciliation': '/PMT_Monthly_Scheduler', 'Carryover & Backlog': '/PMT_Monthly_Scheduler',
  'Brand Enhancement': '/BET_Service_Tracker', 'BET Scheduler': '/Scheduler', Calibration: '/Calibration_Scheduler',
  Landscaping: '/Landscaping_Map', 'Call-Off & PTO': '/Call_Off_PTO', 'Site Visits': '/Site_Visits',
  'Follow-Ups': '/Follow_Ups', 'Deferred Work Orders': '/Deferred_Work_Orders', Weather: '/Weather',
  equipment: '/PM_Work_Order_Analytics', 'Work Order Analytics': '/PM_Work_Order_Analytics',
  'Report generation': '/Reports', 'Admin controls': '/Admin_Controls', 'Manager tools': '/',
  'My profile': '/My_Profile', Settings: '/Settings', Help: '/Help_How_It_Works',
}
const comparisonPages = new Set(['dashboard', 'Manager tools', 'Areas & Maps', 'Weather', 'BET Scheduler', 'View Schedule', 'Calibration', 'My profile', 'Help', 'Call-Off & PTO', 'Report generation', 'Follow-Ups', 'Deferred Work Orders', 'Site Visits', 'Landscaping', 'Brand Enhancement', 'Settings', 'Admin controls', 'Work Order Analytics', 'equipment', 'Carryover & Backlog'])
const servicePages = new Set(['BET Scheduler','Calibration'])
const planPages = new Set(['PMT Monthly Scheduler', 'Schedule reconciliation', 'Published schedules'])
for (const page of planPages) comparisonPages.add(page)
const legacyUrl = (page, workspace, run, history = false, technician, manager, route, directory) =>
  '/legacy' + legacyPaths[history && page === 'Published schedules' ? 'PMT Monthly Scheduler' : page] + '?' + new URLSearchParams({
  fp_page: page, ...(workspace ? { fp_workspace: workspace } : {}),
  ...(run && planPages.has(page) ? { fp_run: run } : {}),
  ...(history && page === 'Published schedules' ? { fp_history: '1' } : {}),
  ...(route?.employee ? { fp_technician: route.employee } : {}),
  ...(route?.month ? { fp_month: route.month } : {}),
  ...(route?.start ? { fp_start: route.start } : {}),
  ...(route?.end ? { fp_end: route.end } : {}),
  ...(route?.year ? { fp_year: route.year } : {}),
  ...(page === 'equipment' && route?.snapshot ? {fp_snapshot:route.snapshot} : {}),
  ...(technician && page === 'Carryover & Backlog' ? { fp_technician: technician } : {}),
  ...(manager && page === 'Manager tools' ? { fp_manager: manager } : {}),
  ...(directory && directory !== 'support' ? {fp_view: directory} : {}),
})
function browserSelection() {
  const params = new URLSearchParams(window.location.search)
  return { page: params.get('page') === 'Manager Playbook' ? 'Help' : pageKey(params.get('page')),
    guided:params.get('setup')==='1' && (params.get('guideService') || true), playbook: params.get('page')==='Manager Playbook', workspace: params.get('workspace'), run: params.get('run'), view: params.get('view'),
    technician: params.get('technician'), manager: params.get('manager'), history: params.get('history') === '1',
    month: params.get('month'), start: params.get('start'), end: params.get('end'), year: params.get('year'),
    report:Object.fromEntries(['director','rsm','asm','equipment','status','technician',
      ...(params.get('page')==='Published schedules'?['previous','assignment','measure','change']:[])].flatMap(key =>
      params.get('report_'+key) ? [[key,params.get('report_'+key)]] : [])),
    snapshot:params.get('snapshot') }
}
function scheduleDate(value) {
  if (!/^[1-9]\d{3}-\d{2}-\d{2}$/.test(value)) return ''
  const date = new Date(value)
  return Number.isFinite(date.valueOf()) && date.toISOString().startsWith(value) ? value : ''
}

function Login({ enter, startupError }) {
  const [show, setShow] = useState(false)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [mode, setMode] = useState('sign-in')
  const [notice, setNotice] = useState('')
  function backToSignIn(message) {
    setNotice(message || '')
    setError('')
    setMode('sign-in')
  }
  async function submit(event) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    setPending(true)
    setError('')
    try {
      await post('login', { identifier: fields.get('identifier'), password: fields.get('password') })
      await enter()
    } catch (error) {
      setError(error.message)
    } finally {
      setPending(false)
    }
  }
  return <main className="login">
    <section className="login-intro">
      <Brand />
      <h1>Plan the work.<br />See the progress.</h1>
      <Showcase />
    </section>
    <section className="login-body">{mode !== 'sign-in' ? <Suspense fallback={<p role="status">Loading account form…</p>}>
      {mode === 'register' ? <RegisterAccount enter={enter} onBack={backToSignIn} /> : <RecoverAccount onBack={backToSignIn} />}
    </Suspense> : <form onSubmit={submit}>
    <h2>Sign in to Field Planner</h2><p>Open your Field Planner workspace.</p>
    <label className="login-field">Username or email<input name="identifier" required autoComplete="username" /></label>
    <label className="login-field">Password<span className="password"><input type={show ? 'text' : 'password'} name="password" required autoComplete="current-password" /><IconButton icon={show ? EyeOff : Eye} label={show ? 'Hide password' : 'Show password'} onClick={() => setShow(!show)} type="button" /></span></label>
    {(error || startupError) && <p role="alert" className="form-error">{error || startupError}</p>}
    {notice && <p role="status">{notice}</p>}
    <Button variant="primary" icon={ArrowRight} type="submit" disabled={pending}>{pending ? 'Signing in…' : 'Sign in'}</Button>
    <div className="login-links"><Button type="button" onClick={() => setMode('register')}>Create an account</Button> <Button type="button" onClick={() => setMode('recover')}>Recover an account</Button></div>
    </form>}</section>
  </main>
}

function PageHelp({page,role}) {
  const [open,setOpen]=useState(false)
  return <>
    <Button icon={CircleHelp} aria-label="Help on this page" onClick={()=>setOpen(true)}><span>Help<span className="toolbar-detail"> on this page</span></span></Button>
    {open && <Suspense fallback={<span role="status">Loading help…</span>}>
      <Help page={page} role={role} close={()=>setOpen(false)}/>
    </Suspense>}
  </>
}

const availablePages=session=>[...modernPages].filter(id=>session.modules[id]===true && permitted(session,id))
function App() {
  const [session, setSession] = useState(null)
  const [checkingSession, setCheckingSession] = useState(true)
  const [startupError, setStartupError] = useState('')
  const [selectedPage, setPage] = useState('dashboard')
  const page = session && ['dashboard','No modules'].includes(selectedPage) ? landing(session) : selectedPage
  const enabled = key => session?.modules[key] !== false
  const standalone = page === 'Module management' && session?.user.role === 'Admin'
  const unavailable = !enabled(page)
  const changed = (choices,hidden) => setSession(old => old && ({...old,modules:choices,hiddenModules:hidden}))
  const personallyOff = session?.hiddenModules?.includes(page)
  const [theme, setTheme] = useState(() => {
    try { return localStorage.getItem('field-planner-preview-theme') === 'dark' ? 'dark' : 'light' }
    catch { return 'light' }
  })
  const [collapsed, setCollapsed] = useState(false)
  const [mobile, setMobile] = useState(false)
  const [undo, setUndo] = useState(null)
  const [restored, setRestored] = useState(null)
  const [expanded, setExpanded] = useState({})
  function toggleGroup(name) {
    const next = { ...expanded, [name]: (collapsed && !mobile) || !expanded[name] }
    if (!mobile) setCollapsed(false)
    setExpanded(next)
    remember(session.user.id, 'sidebar', { page, expanded: next })
  }
  const [workspace, setWorkspace] = useState(null)
  const [guided,setGuided] = useState(false)
  const [entry,setEntry] = useState(()=>Number.isSafeInteger(window.history.state?.index) ? window.history.state.index : 0)
  const [accessIssue,setAccessIssue] = useState('')
  const lastUrl = React.useRef('')
  const historyIndex = React.useRef(entry)
  const trail = React.useRef(new Map())
  const viewHistory = React.useRef(new Map())
  const keepDirectory = useCallback(value=>viewHistory.current.set(entry,value),[entry])
  function newEntry() {
    for (const id of trail.current.keys()) {
      if (id>historyIndex.current || id<historyIndex.current-50) trail.current.delete(id)
    }
    // A new departure from reporting supersedes the previous map drill-down.
    if (page === 'equipment') viewHistory.current.delete(historyIndex.current)
    for (const id of viewHistory.current.keys()) {
      if (id>historyIndex.current || id<historyIndex.current-50) viewHistory.current.delete(id)
    }
    window.history.pushState({index:++historyIndex.current},'',window.location.href)
    setEntry(historyIndex.current)
    setAccessIssue('')
    setDirectory(null)
  }
  function switchArea(value) {
    if (!mayLeavePage()) return
    newEntry()
    setUndo(null); setDrilldown(null); setScheduleLink(null); setGuided(false); setWorkspace(value)
  }
  const [profile, setProfile] = useState(false)
  const sidebar = React.useRef(null)
  const returnFocus = React.useRef(null)
  React.useLayoutEffect(() => {
    if (!mobile) {
      returnFocus.current?.focus()
      returnFocus.current = null
      return
    }
    const drawer = sidebar.current
    if (!drawer) return
    returnFocus.current = document.querySelector('.mobile-menu')
    drawer.querySelector('.mobile-close').focus()
    const desktop = window.matchMedia('(min-width: 761px)')
    function resize() {
      if (desktop.matches) {
        returnFocus.current = drawer.querySelector('.workspace-shortcut')
        setMobile(false)
      }
    }
    desktop.addEventListener('change', resize)
    return () => desktop.removeEventListener('change', resize)
  }, [mobile])
  function drawerKey(event) {
    if (event.key === 'Escape') {
      event.preventDefault()
      setMobile(false)
    } else if (event.key === 'Tab') {
      const controls = [...event.currentTarget.querySelectorAll('button:enabled,a[href],input:enabled,select:enabled')]
        .filter(item => item.getClientRects().length)
      const first = controls[0], last = controls.at(-1)
      if (event.target === (event.shiftKey ? first : last)) {
        event.preventDefault()
        ;(event.shiftKey ? last : first).focus()
      }
    }
  }
  function focusWorkspace() {
    const select = document.querySelector('.top-workspace select')
    if (mobile) {
      returnFocus.current = select
      setMobile(false)
    } else select?.focus()
  }
  const [scheduleLink, setScheduleLink] = useState(null)
  const initialRun = scheduleLink?.workspace === workspace ? scheduleLink.run : ''
  const savedHistory = page === 'Published schedules' && scheduleLink?.workspace === workspace && scheduleLink?.history === true
  const rememberRun = useCallback((run, history = false, route) => setScheduleLink(run || history ? { workspace, run: String(run || ''), history, route } : null), [workspace])
  const [drilldown, setDrilldown] = useState(null)
  const context = drilldown?.workspace === workspace ? drilldown : null
  const [directory, setDirectory] = useState(null)
  const currentDirectory = directory?.workspace === workspace && directory.page === page ? directory : null
  const view = currentDirectory?.view
  const comparison = comparisonPages.has(page) || currentDirectory?.storage === 'database'
  const route = ['Published schedules','PMT Monthly Scheduler'].includes(page) && scheduleLink?.workspace === workspace
    ? scheduleLink.route : currentDirectory?.dates
  const rememberView = useCallback((view, storage, dates) => setDirectory({workspace, page, view, storage, dates}), [workspace, page])
  const manager = page === 'Manager tools' ? context?.manager || '' : ''
  const rememberTechnician = useCallback((technician, scope) => {
    setDrilldown({ workspace, technician, scope })
  }, [workspace])
  const carryoverTech = page === 'Carryover & Backlog' && context?.technician
  const navigate = (target, run = '', context = null) => {
    if (page===target && !run && !context) { setMobile(false); return true }
    if (!mayLeavePage()) return false
    newEntry()
    setGuided(page==='Getting Started' || guided ? context?.guided || false : false)
    setUndo(null)
    setDrilldown(context ? { ...context, workspace } : null)
    rememberRun(run, target==='Published schedules' && context?.view==='history', context?.route)
    if (page !== target) setExpanded(sidebarState(session.user.id, target, {page, expanded}))
    setPage(target)
    setMobile(false)

    return true
  }
  useEffect(() => {
    if (!session || !workspace) return
    const parameters = new URLSearchParams({ page, workspace })
    if ((planPages.has(page) || servicePages.has(page)) && initialRun) parameters.set('run', initialRun)
    if (page === 'Published schedules' && route?.progress) {
      if (route.progressView) viewHistory.current.set(entry,{page,workspace,run:initialRun,progressView:route.progressView})
      parameters.set('view','remaining')
      if (route.snapshot) parameters.set('snapshot',route.snapshot)
    }
    if (page==='equipment' || (page==='Published schedules' && route?.progress))
      for (const [key,value] of Object.entries(route?.report || {})) parameters.set('report_'+key,value)
    if (savedHistory) parameters.set('history', '1')
    if (page==='View Schedule' && route?.team) parameters.set('team',route.team)
    if (route?.employee) parameters.set('technician', route.employee)
    if (route?.month) parameters.set('month', route.month)
    if (route?.start) parameters.set('start', route.start)
    if (route?.end) parameters.set('end', route.end)
    if (route?.year) parameters.set('year', route.year)
    if (page==='equipment' && route?.snapshot) parameters.set('snapshot', route.snapshot)
    if (carryoverTech) parameters.set('technician', carryoverTech)
    if (manager) parameters.set('manager', manager)
    if (view && (!['import','add'].includes(view) || guided)) parameters.set('view', view)
    else if (page==='PMT Monthly Scheduler' && ['download','resume'].includes(context?.view)) parameters.set('view',context.view)
    if (guided && enabled('Getting Started')) {
      parameters.set('setup','1')
      if (typeof guided==='string') parameters.set('guideService',guided)
    }
    lastUrl.current = '/?' + parameters
    window.history.replaceState({index:historyIndex.current}, '', lastUrl.current)
  }, [page, workspace, session, initialRun, savedHistory, carryoverTech, manager, route, view, guided, entry, context?.view])
  const expire = useCallback(() => { setUndo(null); setRestored(null); setSession(null); setWorkspace(null); viewHistory.current.clear(); trail.current.clear(); setDirectory(null); setGuided(false); setProfile(false); setMobile(false); setCollapsed(false); setScheduleLink(null); setDrilldown(null) }, [])
  const restore = useCallback(current => {
    const requested = browserSelection()
    if(!requested.workspace && current.workspaces.some(row=>row.id===String(current.user.id))) {
      requested.workspace=String(current.user.id)
    }
    const allowed = current.workspaces.some(row => row.id === requested.workspace)
    const denied = !allowed
    setWorkspace(denied ? '' : requested.workspace || String(current.user.id))
    setAccessIssue(!current.workspaces.length ? 'You have no authorized workspaces. Ask an administrator to review access.'
      : denied ? 'This workspace is unavailable. Select an authorized workspace to continue.'
      : requested.page && !permitted(current,requested.page) ? 'You do not have access to the requested page.'
      : requested.page && !modernPages.has(requested.page) && !['Module management','No modules'].includes(requested.page)
        ? 'This page is unavailable. Choose a page from navigation.' : '')
    setGuided(allowed && current.modules['Getting Started'] && requested.guided)
    setScheduleLink(null)
    setDirectory(null)
    setDrilldown(allowed && requested.playbook ? {workspace:requested.workspace,playbook:true} : null)
    if (allowed && requested.page==='equipment' && /^[1-9]\d{0,9}$/.test(requested.snapshot)
        && Number(requested.snapshot)<=2147483647) {
      const {technician, ...filters} = requested.report
      const saved = viewHistory.current.get(historyIndex.current)
      const comparison = saved?.workspace === requested.workspace && saved.page === requested.page &&
        saved.snapshot === requested.snapshot ? saved.comparison : undefined
      setDrilldown({workspace:requested.workspace, snapshot:requested.snapshot, view:comparison ? 'history' : requested.view,
        filters, overviewTech:technician, comparison})
    }
    if (allowed && requested.page === 'Areas & Maps' && ['pmt','bet','calibration','overview'].includes(requested.view)) {
      setDrilldown({workspace: requested.workspace, view: requested.view})
    }
    if (allowed && ['Brand Enhancement','Site Visits','Deferred Work Orders','Work Order Analytics','Landscaping'].includes(requested.page)) {
      setDrilldown({workspace: requested.workspace, view: requested.view,
        year: requested.page === 'Brand Enhancement' && /^(20\d\d|21\d\d|2200)$/.test(requested.year) ? requested.year : ''})
    }
    if (allowed && requested.view === 'managed' && ['Admin','Manager'].includes(current.user.role)
        && ['Site Visits','Follow-Ups','Deferred Work Orders','Areas & Maps','View Schedule','Weather','Report generation'].includes(requested.page)) {
      setDrilldown({ workspace: requested.workspace, managed: true, view: 'managed', filters: {scope: 'managed'} })
    }
    if (allowed && requested.page==='View Schedule' && requested.view!=='managed') {
      const saved=viewHistory.current.get(historyIndex.current)
      const start=scheduleDate(requested.start), end=scheduleDate(requested.end)
      const group=['pmt','bet','calibration'].includes(requested.view)?requested.view:'all'
      const team=new URLSearchParams(window.location.search).get('team')
      setDrilldown(saved?.workspace===requested.workspace && saved.page===requested.page ? saved : {
        workspace:requested.workspace, group,
        range:start && end && start<=end ? {start,end} : undefined,
        employee:group!=='all' && /^[1-9]\d{0,8}$/.test(requested.technician)?requested.technician:'',
        team:group!=='all' && /^[1-9]\d{0,8}$/.test(team)?team:'',
      })
    }
    if (allowed && requested.page === 'Call-Off & PTO') {
      const start = scheduleDate(requested.start)
      const end = scheduleDate(requested.end)
      setDrilldown({workspace: requested.workspace, view: requested.view,
        managed: requested.view === 'managed' && ['Manager', 'Admin'].includes(current.user.role),
        ...(start && end && start <= end && Date.parse(end)-Date.parse(start) <= 370*86400000 ? {start,end} : {}),
        month: /^[1-9]\d{3}-(0[1-9]|1[0-2])$/.test(requested.month) && requested.month >= '1900' && requested.month < '9999' ? requested.month : ''})
    }
    if (allowed && ['Stores','Employees'].includes(requested.page)) {
      const views = ['import','add',...(requested.page==='Stores'?['ownership','pending']:[])]
      if (requested.page === 'Employees') {
        views.push('teams','inactive','support')
        if (requested.view === 'claims' && ['Manager','Admin'].includes(current.user.role)) {
          requested.page = 'Manager tools'
          setDrilldown({workspace: requested.workspace, claims: true})
        }
      }
      const saved=viewHistory.current.get(historyIndex.current)
      if (requested.view==='managed' && ['Admin','Manager'].includes(current.user.role))
        setDrilldown({workspace:requested.workspace,managed:true})
      else if (saved?.workspace===requested.workspace && saved.page===requested.page)
        setDrilldown({...saved,view:requested.view})
      else if (views.includes(requested.view)) setDrilldown({workspace:requested.workspace, view:requested.view})
    }
    if (allowed && requested.page === 'Manager tools' && ['Manager','Admin'].includes(current.user.role)
        && /^[1-9]\d{0,9}$/.test(requested.manager) && Number(requested.manager) <= 2147483647) {
      setDrilldown({workspace: requested.workspace, manager: requested.manager})
    }
    if (allowed && requested.page === 'Carryover & Backlog' && /^[1-9]\d{0,9}$/.test(requested.technician)
        && Number(requested.technician) <= 2147483647) {
      setDrilldown({workspace: requested.workspace, technician: requested.technician, scope: 'assigned'})
    }
    if (allowed && requested.page==='Published schedules' && requested.history && !requested.run)
      setScheduleLink({workspace:requested.workspace, run:'', history:true})
    if (allowed && requested.page==='PMT Monthly Scheduler' && ['download','resume'].includes(requested.view))
      setDrilldown({workspace:requested.workspace,view:requested.view})
    if (allowed && (planPages.has(requested.page) || servicePages.has(requested.page)) && /^[1-9]\d{0,9}$/.test(requested.run) && Number(requested.run) <= 2147483647) {
      const saved = viewHistory.current.get(historyIndex.current)
      const progressView = saved?.workspace===requested.workspace && saved.page===requested.page && saved.run===requested.run
        ? saved.progressView : undefined
      setScheduleLink({workspace: requested.workspace, run: requested.run, history: requested.history,
        route: requested.page==='PMT Monthly Scheduler' && /^[1-9]\d{0,9}$/.test(requested.technician)
          && Number(requested.technician)<=2147483647 ? {
            employee:requested.technician,
            month:/^(all|\d{4}-(0[1-9]|1[0-2]))$/.test(requested.month)?requested.month:'',
          } : requested.page === 'Published schedules' ? {
          employee: /^[1-9]\d{0,8}$/.test(requested.technician) ? requested.technician : '',
          ...(requested.history ? {month: /^\d{4}-(0[1-9]|1[0-2])$/.test(requested.month) ? requested.month : ''}
            : {start: scheduleDate(requested.start), end: scheduleDate(requested.end),
               progress: requested.view === 'remaining', progressView, report:requested.report, snapshot: /^[1-9][0-9]{0,9}$/.test(requested.snapshot) ? requested.snapshot : ''}),
        } : undefined})
    }
    setSession(current)
    const home=allowed && !requested.page && savedHome(current,requested.workspace,availablePages(current))
    const destination = home || (requested.page === 'Module management' && current.user.role === 'Admin' ? requested.page
      : permitted(current,requested.page) && modernPages.has(requested.page) && requested.page !== 'dashboard' ? requested.page : landing(current))
    setExpanded(sidebarState(current.user.id, destination))
    setPage(destination)
    setStartupError('')
  }, [])
  const loadSession = useCallback(async () => restore(await api('session')), [restore])
  useEffect(()=>{
    if(!session) return
    let reverting=false
    function back(event) {
      if (reverting) { reverting=false; return }
      const index=event.state?.index ?? 0
      if (!mayLeavePage()) {
        const offset=historyIndex.current-index
        if (offset) { reverting=true; window.history.go(offset) }
        else window.history.replaceState({index},'',lastUrl.current)
        return
      }
      historyIndex.current=index
      setEntry(index)
      setUndo(null); setMobile(false); setProfile(false)
      restore(session)
    }
    window.addEventListener('popstate',back)
    return ()=>window.removeEventListener('popstate',back)
  },[session,restore])
  useEffect(() => {
    loadSession().catch(error => { if (error.status !== 401) setStartupError(error.message) })
      .finally(() => setCheckingSession(false))
  }, [loadSession])
  useEffect(() => {
    if (!session) return
    let live = true
    let latest = 0
    const refresh = async () => {
      if (document.hidden) return
      const request = ++latest
      try {
        const current = await api('session')
        if (!live || request !== latest) return
        if (current.user.id !== session.user.id || current.user.role !== session.user.role) { window.location.reload(); return }
        if (JSON.stringify(current.workspaces)!==JSON.stringify(session.workspaces)) {
          setSession(current)
          if (workspace && !current.workspaces.some(row=>row.id===workspace)) {
            setWorkspace('')
            setAccessIssue('Access to this workspace changed. Choose an authorized workspace.')
            setDrilldown(null);setScheduleLink(null);setGuided(false);setUndo(null)
          }
        } else if (JSON.stringify(current.modules) !== JSON.stringify(session.modules) ||
          JSON.stringify(current.hiddenModules) !== JSON.stringify(session.hiddenModules)) {
          changed(current.modules,current.hiddenModules)
        }
      } catch (error) { if (live && request === latest && error.status === 401) expire() }
    }
    const timer = setInterval(refresh, 60000)
    window.addEventListener('focus',refresh)
    return () => { live=false; clearInterval(timer); window.removeEventListener('focus',refresh) }
  }, [session,expire,workspace])
  async function signOut() {
    if (!mayLeavePage()) return
    try { await post('logout'); window.history.replaceState(null, '', '/'); expire() } catch (error) { setStartupError(error.message) }
  }
  const toggleTheme = () => { const next = theme === 'light' ? 'dark' : 'light'; setTheme(next); try { localStorage.setItem('field-planner-preview-theme', next) } catch { /* Use for this session. */ } }
  React.useEffect(() => { document.documentElement.dataset.theme = theme }, [theme])
  if (checkingSession) return <main className="content"><div role="status" className="panel loading">Opening Field Planner…</div></main>
  if (!session) return <Login enter={loadSession} startupError={startupError} />
  const workspaces = session.workspaces.map(row => ({ label: row.name, value: row.id }))
  const workspaceName = workspaces.find(row => row.value === workspace)?.label
  const initials = session.user.name.split(/\s+/).slice(0, 2).map(part => part.charAt(0)).join('').toUpperCase()

  const title = moduleLabel(page)
  return <Availability.Provider value={session.modules}><PreferenceOwner.Provider value={session.user.id}><MapWorkspace.Provider value={{workspace,onExpired:expire}}>
    <DailyProvider owner={session.user.id} workspace={workspace} pages={availablePages(session)} navigate={navigate}><div className={'app' + (collapsed && !mobile ? ' compact' : '') + (mobile ? ' menu-open' : '')}>
    {mobile && <div className="mobile-overlay" aria-hidden="true" onClick={() => setMobile(false)} />}
    <aside className="sidebar" ref={sidebar} id="main-sidebar" role={mobile ? 'dialog' : undefined}
      aria-modal={mobile || undefined} aria-label="Workspace navigation" onKeyDown={mobile ? drawerKey : undefined}>
      <div className="sidebar-header"><Brand compact={collapsed && !mobile} /><IconButton icon={X} className="icon-button mobile-close" label="Close navigation" onClick={() => setMobile(false)} /></div>
      <button className="workspace-shortcut" title="Current workspace" aria-label="Current workspace" onClick={focusWorkspace}><span><Building2 size={17} /></span><div><b>Field Operations</b><small>{workspaceName}</small></div><ChevronDown size={15} /></button>
      <nav aria-label="Main navigation">
        <Navigation key={workspace} session={session} page={page} navigate={navigate} expanded={expanded} toggleGroup={toggleGroup} compact={collapsed && !mobile}/>
        {session.user.role === 'Admin' && !enabled('Admin controls') &&
          <button className="nav-link" onClick={()=>navigate('Module management')}><Shield size={17}/>Module management</button>}
        {enabled('Undo last change') && <button className="nav-link" aria-label="Undo last change" title="Undo last change" onClick={() => {
          setUndo(workspace); setMobile(false); window.scrollTo({ top: 0 })
        }}><Undo2 size={19} /><span>Undo last change</span></button>}
      </nav>
      <button className={'nav-link'+(page==='My Settings'?' active':'')} title="My Settings" aria-label="My Settings"
        aria-current={page==='My Settings'?'page':undefined} onClick={()=>navigate('My Settings')}>
        <SettingsIcon size={19}/><span>My Settings</span>
      </button>
      <div className="sidebar-bottom">
        <button className="nav-link" title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} onClick={() => setCollapsed(!collapsed)}><ChevronsLeft size={19} /><span>{collapsed ? 'Expand sidebar' : 'Collapse sidebar'}</span></button></div>
    </aside>
    <div className="main-area" inert={mobile ? '' : undefined}>
      <header className="topbar"><div className="breadcrumbs"><IconButton icon={Menu} className="icon-button mobile-menu" label="Open navigation" aria-controls="main-sidebar" aria-expanded={mobile} onClick={() => { setProfile(false); setMobile(true) }} /><span>Workspace</span><span className="slash">/</span><b>{title}</b></div><div className="top-actions">{workspace && !standalone && <FieldSearch key={workspace} workspace={workspace} session={session} navigate={navigate} onExpired={expire}/>}<div className="top-workspace"><Select label="Workspace" value={workspace} options={workspace ? workspaces : [{label:'Select workspace',value:''},...workspaces]} onChange={switchArea} /></div><IconButton icon={theme === 'dark' ? Sun : Moon} label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'} onClick={toggleTheme} /><div className="profile" onKeyDown={event => {
        if (profile && event.key === 'Escape') {
          setProfile(false)
          event.currentTarget.querySelector('.profile-trigger').focus()
        }
      }}><button className="profile-trigger" aria-label="Account menu" aria-expanded={profile} onClick={() => setProfile(!profile)}><span className="avatar mint">{initials}</span><span><b>{session.user.name}</b><small>{session.user.role}</small></span><ChevronDown size={15} /></button>{profile && <div className="profile-menu">
        {enabled('My profile') && <Button icon={Users} onClick={() => {
          setProfile(false)
          const own = String(session.user.id)
          // Changing the owner on the same page still needs a draft check and history entry.
          if (page === 'My profile' && workspace !== own) switchArea(own)
          else if (navigate('My profile')) setWorkspace(own)
        }}>My own profile</Button>}
        <Button icon={SettingsIcon} onClick={()=>{setProfile(false);navigate('My Settings')}}>Manage my modules</Button>
        <Button icon={LogOut} onClick={signOut}>Sign out</Button>
      </div>}</div></div></header>
      <PageMemory key={entry+':'+workspace+':'+page} trail={trail.current} entry={entry} page={page} workspace={workspace}>
      <main className="content" key={entry+':'+restored?.revision}>
        <HelpScope page={standalone || (page==='Admin controls' && unavailable) ? 'Module management' : page} role={session.user.role}>
        {accessIssue && <p role="alert" className="panel">{accessIssue}</p>}
        {page==='My Settings' ? <Suspense fallback={<p>Loading my settings…</p>}>
          <ModuleControls personal session={session} onExpired={expire} onChanged={changed}/>
        </Suspense> : !workspace ? <p>Use the Workspace selector above or contact an administrator if your area is missing.</p> : <>
        {page === 'No modules' ? <h1>No modules are available for your account.</h1>
          : standalone || (page==='Admin controls' && unavailable && session.user.role==='Admin') ?
            <Suspense fallback={<p>Loading modules…</p>}><ModuleControls standalone onExpired={expire} onChanged={changed}/></Suspense>
          : unavailable && personallyOff ? <p role="status">{moduleLabel(page)} is turned off for your account. <Button onClick={()=>navigate('My Settings')}>Open My Settings</Button></p>
          : unavailable ? <p role="status">{moduleLabel(page)} is currently disabled by an administrator.</p> : <>
        {enabled('Undo last change') && undo === workspace && <Suspense fallback={<p role="status">Loading undo review…</p>}>
          <WorkspaceUndo key={workspace} workspace={workspace} name={workspaceName} onExpired={expire}
            onClose={() => setUndo(null)} onRestored={message => {
              setUndo(null); setDrilldown(null); setScheduleLink(null)
              setRestored({ workspace, message, revision: Date.now() })
            }} />
        </Suspense>}
        {restored?.workspace === workspace && <p role="status">{restored.message} <Button onClick={() => setRestored(value => ({ ...value, workspace: null }))}>Dismiss</Button></p>}
        {guided && enabled('Getting Started') && <SetupBar page={page} view={view} guide={guided} navigate={navigate}/>}
        <div className="legacy-toolbar">
          <PageLinks page={page} previous={trail.current.get(entry-1)?.workspace===workspace?trail.current.get(entry-1).page:null}/>
          {page!=='Help' && enabled('Help') && <PageHelp page={page} role={session.user.role}/>}
          {page!=='Help' && <PageHint/>}
          {view === 'managed' && session.user.role === 'Admin' &&
            <small>All managed areas are selected. The legacy comparison opens the individual workspace.</small>}
          {page === 'Manager tools' && session.user.role === 'Admin' && !manager &&
            <small>Choose a reporting manager to compare a roll-up. Otherwise the legacy dashboard opens your selected workspace.</small>}
          {page === 'Manager tools' && session.user.role === 'Manager' && manager &&
            <small>The legacy dashboard supports your own managed roll-up. Nested comparisons stay in React.</small>}
          {!comparison && view!=='support' && ['Employees','Stores'].includes(page) && <small>{({
            temporary: 'Workbook mappings are temporary. Back them up before a restart. Legacy import tools remain available.',
            readonly: 'Workbook mappings are read only. Legacy import tools remain available.',
            unavailable: 'Mapping storage needs review. Legacy import tools remain available.',
          })[currentDirectory?.storage] || 'Check mapping storage before relying on saved workbook formats. Legacy import tools remain available.'}</small>}
          {['import','add'].includes(view) && <small>Unsaved fields and files do not transfer.</small>}
          {!['Getting Started','GPS Activity & Store Visits','Forms & Assessments','New Site Turnover Survey'].includes(page) && <a className="button" href={legacyUrl(page, workspace, initialRun, savedHistory, carryoverTech, manager, route, view)}>{comparison ? 'View Legacy Interface' : 'Open remaining legacy workflow'}</a>}
        </div>
        {startupError && <p role="alert" className="panel">{startupError}</p>}
        {page === 'GPS Activity & Store Visits' && <Suspense fallback={<p role="status">Loading GPS activity…</p>}>
          <GpsActivity areas={workspaces} switchArea={switchArea} initial={context} key={context?.searchId || workspace} workspace={workspace} name={workspaceName} onExpired={expire} />
        </Suspense>}
        {page === 'Settings' && <Suspense fallback={<p role="status">Loading settings…</p>}>
          <WorkspaceSettings key={workspace} workspace={workspace} onExpired={expire} navigate={navigate}
            openWorkspace={identifier => { if(navigate('dashboard')) setWorkspace(identifier) }} />
        </Suspense>}
        {page === 'Admin controls' && <Suspense fallback={<p role="status">Loading account access…</p>}>
          <ModuleControls onExpired={expire} onChanged={changed}/>
          <AdminAccounts onExpired={expire} onSaved={loadSession} />
        </Suspense>}
        {page === 'My profile' && <Suspense fallback={<p role="status">Loading profile…</p>}>
          <AccountProfile own={workspace === String(session.user.id)} key={workspace} workspace={workspace} name={workspaceName} onExpired={expire} onSaved={loadSession} />
        </Suspense>}
        {enabled('Getting Started') && page==='Getting Started' &&
          <Setup key={workspace+JSON.stringify(session.modules)} session={session} workspace={workspace} name={workspaceName}
            dashboard={page==='dashboard'} navigate={navigate} onExpired={expire}/>}
        {page === 'dashboard' && enabled('Forms & Assessments') && workspace===String(session.user.id) && <Suspense fallback={null}><FormsNotice navigate={navigate}/></Suspense>}
        {page === 'dashboard' && <LiveDashboard key={workspace+JSON.stringify(session.modules)} workspace={workspace} ownWorkspace={String(session.user.id)===String(workspace)} role={session.user.role} navigate={navigate} onExpired={expire}>
          {enabled('Getting Started') && <Setup session={session} workspace={workspace} name={workspaceName}
            dashboard navigate={navigate} onExpired={expire}/>}
        </LiveDashboard>}
        {page === 'Manager tools' && ['Manager', 'Admin'].includes(session.user.role) && <Suspense fallback={<p role="status">Loading managed areas…</p>}>
          <ManagerTools key={JSON.stringify(session.modules)} actor={session.user} initialClaims={context?.claims} onClaimsChanged={loadSession} workspace={workspace} navigate={navigate} onExpired={expire}
            manager={manager} setManager={value => setDrilldown({workspace, manager: value})}
            openEquipment={source => {
              if(!navigate('equipment')) return
              setWorkspace(source.workspace)
              setDrilldown({ workspace: source.workspace, snapshot: source.snapshot })
            }}
            openArea={id => { if(navigate('dashboard')) setWorkspace(id) }} />
        </Suspense>}
        {(page === 'Employees' || page === 'Stores') && <LiveDirectory ownWorkspace={String(session.user.id) === String(workspace)} name={workspaceName} navigate={navigate} key={workspace + page + (context?.searchId||'')} workspace={workspace}
          initial={context} rememberView={rememberView} keepDirectory={keepDirectory} guide={guided || context?.suggestedRole}
          kind={page.toLowerCase()} role={session.user.role} onExpired={expire} />}
        {page === 'PMT Monthly Scheduler' && <Suspense fallback={<p role="status">Loading scheduler…</p>}>
          <PmtPlanning intent={context?.view} key={workspace+':'+enabled('PMT draft route editing')} workspace={workspace} role={session.user.role} navigate={navigate}
            area={workspaceName} initialRun={initialRun} route={route} rememberRun={rememberRun} onExpired={expire} />
        </Suspense>}
        {page === 'Schedule reconciliation' && <Suspense fallback={<p role="status">Loading reconciliation…</p>}>
          <PmtReconciliation scenario={context?.scenario} reviewRange={context?.reviewRange} effective={context?.effective} departing={context?.departing} key={workspace} workspace={workspace} navigate={navigate} initialRun={initialRun} rememberRun={rememberRun} onExpired={expire} />
        </Suspense>}
        {page === 'Carryover & Backlog' && <PmtCarryover navigate={navigate} key={workspace} workspace={workspace} onExpired={expire}
          initialTechnician={context?.technician} initialScope={context?.scope} rememberTechnician={rememberTechnician} />}
        {page === 'Report generation' && <Suspense fallback={<p role="status">Loading report generation…</p>}>
          <Reports key={workspace} availability={JSON.stringify(session.modules)} workspace={workspace} role={session.user.role} navigate={navigate} onExpired={expire}
            preset={context?.filters} rememberView={rememberView} />
        </Suspense>}
        {page === 'Weather' && <Suspense fallback={<p role="status">Loading weather…</p>}>
          <Weather key={workspace} workspace={workspace} role={session.user.role} navigate={navigate} onExpired={expire}
            initial={context?.filters} rememberView={rememberView} />
        </Suspense>}
        {page === 'Calibration' && <Suspense fallback={<p role="status">Loading Calibration scheduler…</p>}>
          <CalibrationPlanning initialRun={initialRun} rememberRun={rememberRun} key={context?.searchId || workspace} workspace={workspace} role={session.user.role} navigate={navigate} onExpired={expire} />
        </Suspense>}
        {page === 'BET Scheduler' && <Suspense fallback={<p role="status">Loading BET scheduler…</p>}>
          <BetPlanning initialRun={initialRun} rememberRun={rememberRun} key={context?.searchId || workspace} workspace={workspace} role={session.user.role} navigate={navigate} onExpired={expire} />
        </Suspense>}
        {page === 'View Schedule' && <Suspense fallback={<p role="status">Loading schedule views…</p>}>
          <ViewSchedule keepView={keepDirectory} key={workspace} workspace={workspace} role={session.user.role} navigate={navigate} onExpired={expire}
            initial={context} rememberView={rememberView} />
        </Suspense>}
        {page === 'Published schedules' && <PublishedSchedules key={workspace+':'+entry} workspace={workspace} initialRun={initialRun} initialHistory={savedHistory} route={route} rememberRun={rememberRun} navigate={navigate} onExpired={expire} />}
        {page === 'Areas & Maps' && <ServiceDrafts key={workspace}><WorkspaceMap navigate={navigate} workspace={workspace} role={session.user.role}
          initialLayer={context?.layer || context?.view} showCoverage={Boolean(context?.layer)} rememberView={rememberView} onExpired={expire} /></ServiceDrafts>}
        {page === 'equipment' && <EquipmentReporting keepView={keepDirectory} navigate={navigate} key={context?.searchId || workspace} workspace={workspace} onExpired={expire}
          initial={context} rememberView={rememberView} />}
        {page === 'Work Order Analytics' && <WorkOrderRegister initialQuery={context?.query} key={context?.searchId || workspace} workspace={workspace}
          initial={context?.view} rememberView={rememberView} onExpired={expire} />}
        {page === 'Help' && <Suspense fallback={<p role="status">Loading guide…</p>}>
          <Help key={context?.searchId || page} topic={context?.topic} navigate={navigate} role={session.user.role} playbook={context?.playbook} />
        </Suspense>}
        {page === 'Call-Off & PTO' && <Suspense fallback={<p role="status">Loading attendance…</p>}>
          <Attendance key={workspace} workspace={workspace} role={session.user.role} navigate={navigate} onExpired={expire} initial={context} rememberView={rememberView} />
        </Suspense>}
        {operations[page] && <OperationsRegister key={workspace + page + (context?.searchId||'')} workspace={workspace} register={operations[page]}
          role={session.user.role} onExpired={expire} initial={context} rememberView={rememberView} />}
        {page === 'Forms & Assessments' && <Suspense fallback={<p>Opening forms…</p>}><Forms key={session.user.id} navigate={navigate} initial={context?.forms}/></Suspense>}
        {page === 'New Site Turnover Survey' && <Suspense fallback={<p role="status">Loading surveys…</p>}>
          <Turnover key={context?.managed
              ? [workspace,'managed',context.manager,enabled('Manager tools'),...session.workspaces.map(w=>w.id)].join(':')
              : [workspace,'area',context?.storeNumber].join(':')} workspace={workspace} actor={session.user} onExpired={expire}
            initial={context} navigate={navigate} />
        </Suspense>}
        {page === 'Site Visits' && <Suspense fallback={<div className="panel">Loading site visits…</div>}>
          <SiteVisits key={workspace} workspace={workspace} role={session.user.role} onExpired={expire} initial={context} rememberView={rememberView} />
        </Suspense>}
        {page === 'Landscaping' && <Suspense fallback={<div className="panel">Loading landscaping…</div>}>
          <Landscaping key={workspace} workspace={workspace} onExpired={expire} initialView={context?.view} rememberView={rememberView} />
        </Suspense>}
        {page === 'Brand Enhancement' && <Suspense fallback={<div className="panel">Loading BET service tracker…</div>}>
          <ServiceDrafts key={workspace}><BetServices workspace={workspace} onExpired={expire} navigate={navigate} initial={context} rememberView={rememberView} /></ServiceDrafts>
        </Suspense>}

        </>}
      </>}</HelpScope></main></PageMemory>
    </div>
  </div></DailyProvider></MapWorkspace.Provider></PreferenceOwner.Provider></Availability.Provider>
}

// Some mobile readers encode the separator or append tracking parameters.
const collection = location.hash.match(/^#collect(?:=|%3[dD])([A-Za-z0-9_-]{43})(?:[?&].*)?$/)
const incompleteScan = !collection && (location.hash.startsWith('#collect') ||
  new URLSearchParams(location.search).get('respond') === '1')
const assignedForm = location.hash.match(/^#assignment=([0-9a-f]{32})\.([0-9a-f]{32})$/)
const portal = location.hash === '#portal'
const directForm = collection || portal || assignedForm || incompleteScan
const formAddress = /^#(?:portal$|collect|assignment=)/
window.addEventListener('hashchange', event => {
  if (formAddress.test(new URL(event.oldURL).hash) || formAddress.test(location.hash)) window.location.reload()
})
if (directForm) {
  document.documentElement.dataset.theme = matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'
  document.title = 'Forms · Field Planner'
}
createRoot(document.getElementById('root')).render(incompleteScan ?
  <main className="content"><section className="panel" role="alert">
    <h1>Incomplete form link</h1>
    <p>Open the full link from the sender in your browser. If you scanned a QR code, try your phone’s camera or ask the sender to use Copy link.</p>
  </section></main> : directForm ?
  <Suspense fallback={<p>Opening form…</p>}><Forms token={collection?.[1]} direct={assignedForm && {form:assignedForm[1],assignment:assignedForm[2]}} portal={portal}/></Suspense> : <App />)
