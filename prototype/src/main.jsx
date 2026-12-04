import React, { lazy, Suspense, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Activity, ArrowRight, BarChart3, Building2, CalendarDays, ChevronDown, ChevronsLeft, CircleHelp, CloudSun, Eye, EyeOff, FileBarChart, LayoutDashboard, LogOut, Map, Menu, Moon, Shield, Store, Sun, Users, X } from 'lucide-react'
import { Brand, Button, IconButton, Select } from './ui'
import { people } from './data'
import './styles.css'

const Dashboard = lazy(() => import('./dashboard').then(module => ({ default: module.Dashboard })))
const Equipment = lazy(() => import('./equipment').then(module => ({ default: module.Equipment })))

const groups = [
  { name: 'Planning', links: [['PMT Monthly Scheduler', CalendarDays], ['Published schedules', CalendarDays], ['Schedule reconciliation', Activity], ['Carryover & Backlog', CalendarDays], ['Brand Enhancement', CalendarDays], ['Calibration', CalendarDays], ['Landscaping', Map]] },
  { name: 'Field operations', links: [['Employees', Users], ['Call-Off & PTO', CalendarDays], ['Stores', Store], ['Areas & Maps', Map], ['Site Visits', Map], ['Follow-Ups', Activity], ['Deferred Work Orders', Activity], ['Weather', CloudSun]] },
  { name: 'Analytics', links: [['Equipment Reporting', BarChart3, 'equipment'], ['Work Order Analytics', Activity], ['Report generation', FileBarChart]] },
  { name: 'Administration', links: [['Admin controls', Shield], ['Manager tools', Users], ['Manager Playbook', CircleHelp], ['Settings', Activity], ['Help', CircleHelp]] },
]
const workspaces = ['All workspaces', ...new Set(people.map(person => person.asm))]

function Login({ enter }) {
  const [show, setShow] = useState(false)
  const [error, setError] = useState('')
  return <main className="login">
    <section className="login-intro"><Brand /><div><p className="hero-label">FIELD OPERATIONS</p><h1>Plan the work.<br />See the progress.</h1><p>Scheduling, field operations, and equipment performance in one workspace.</p></div><span className="login-note">Field Planner 2.0 · Local preview</span></section>
    <section className="login-body"><form onSubmit={event => {
      event.preventDefault()
      const fields = new FormData(event.currentTarget)
      if (fields.get('email') !== 'demo@fieldplanner.test' || fields.get('password') !== 'fieldplanner-demo') {
        setError('Use the sample credentials shown below to open the preview.')
        return
      }
      enter()
    }}><span className="badge mint">Local preview</span><h2>Sign in to Field Planner</h2><p>Use the sample account to explore the prototype.</p>
    <label className="login-field">Email address<input type="email" name="email" required autoComplete="off" placeholder="demo@fieldplanner.test" /></label>
    <label className="login-field">Password<span className="password"><input type={show ? 'text' : 'password'} name="password" required autoComplete="off" placeholder="Enter the demo password" /><IconButton icon={show ? EyeOff : Eye} label={show ? 'Hide password' : 'Show password'} onClick={() => setShow(!show)} type="button" /></span></label>
    {error && <p role="alert" className="form-error">{error}</p>}
    <Button variant="primary" icon={ArrowRight} type="submit">Sign in</Button>
    <div className="demo-access"><div><b>Demo account</b><code>demo@fieldplanner.test</code><code>fieldplanner-demo</code></div><Button type="button" onClick={enter}>Open demo</Button></div>
    <p className="login-foot">Use sample credentials only. This preview has no connection to production.</p></form></section>
  </main>
}

function App() {
  const [signedIn, setSignedIn] = useState(false)
  const [page, setPage] = useState('dashboard')
  const [tab, setTab] = useState('Overview')
  const [theme, setTheme] = useState(() => localStorage.getItem('field-planner-preview-theme') === 'dark' ? 'dark' : 'light')
  const [collapsed, setCollapsed] = useState(false)
  const [mobile, setMobile] = useState(false)
  const [expanded, setExpanded] = useState({ Analytics: true })
  const [workspace, setWorkspace] = useState(workspaces[0])
  const [period, setPeriod] = useState('Last 6 months')
  const [profile, setProfile] = useState(false)
  const navigate = (target, view = 'Overview') => { setPage(target); setTab(view); setMobile(false); window.scrollTo({ top: 0 }) }
  const toggleTheme = () => { const next = theme === 'light' ? 'dark' : 'light'; setTheme(next); localStorage.setItem('field-planner-preview-theme', next) }
  React.useEffect(() => { document.documentElement.dataset.theme = theme }, [theme])
  if (!signedIn) return <Login enter={() => { setSignedIn(true); navigate('dashboard') }} />
  const title = page === 'equipment' ? 'Equipment Reporting' : page === 'dashboard' ? 'Dashboard' : page
  return <div className={'app' + (collapsed ? ' compact' : '') + (mobile ? ' menu-open' : '')}>
    {mobile && <button className="mobile-overlay" aria-label="Close navigation" onClick={() => setMobile(false)} />}
    <aside className="sidebar">
      <div className="sidebar-header"><Brand compact={collapsed && !mobile} /><IconButton icon={X} className="icon-button mobile-close" label="Close navigation" onClick={() => setMobile(false)} /></div>
      <button className="workspace-shortcut" title="Current workspace" onClick={() => document.querySelector('.top-workspace select')?.focus()}><span><Building2 size={17} /></span><div><b>Field Operations</b><small>{workspace}</small></div><ChevronDown size={15} /></button>
      <nav aria-label="Main navigation"><p className="nav-label">WORKSPACE</p><button className={'nav-link ' + (page === 'dashboard' ? 'active' : '')} aria-current={page === 'dashboard' ? 'page' : undefined} title="Dashboard" onClick={() => navigate('dashboard')}><LayoutDashboard size={19} /><span>Dashboard</span></button>
        {groups.map(group => <div className="nav-group" key={group.name}><button className="group-button" title={group.name} aria-expanded={!!expanded[group.name] && !collapsed} onClick={() => { if (collapsed) { setCollapsed(false); setExpanded({ ...expanded, [group.name]: true }) } else setExpanded({ ...expanded, [group.name]: !expanded[group.name] }) }}><span>{group.name}</span><ChevronDown size={15} /></button>{expanded[group.name] && group.links.map(([label, Icon, id = label]) => <button className={'nav-link ' + (page === id ? 'active' : '')} aria-current={page === id ? 'page' : undefined} key={id} title={label} onClick={() => navigate(id)}><Icon size={17} /><span>{label}</span></button>)}</div>)}
      </nav>
      <div className="sidebar-bottom"><button className="nav-link" title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} onClick={() => setCollapsed(!collapsed)}><ChevronsLeft size={19} /><span>Collapse sidebar</span></button></div>
    </aside>
    <div className="main-area">
      <header className="topbar"><div className="breadcrumbs"><IconButton icon={Menu} className="icon-button mobile-menu" label="Open navigation" onClick={() => setMobile(true)} /><span>Workspace</span><span className="slash">/</span><b>{title}</b></div><div className="top-actions"><div className="top-workspace"><Select label="Workspace" value={workspace} options={workspaces} onChange={setWorkspace} /></div><IconButton icon={theme === 'dark' ? Sun : Moon} label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'} onClick={toggleTheme} /><div className="profile"><button className="profile-trigger" aria-label="Account menu" aria-expanded={profile} onClick={() => setProfile(!profile)}><span className="avatar mint">DP</span><span><b>Demo Planner</b><small>Sample account</small></span><ChevronDown size={15} /></button>{profile && <div className="profile-menu"><Button icon={LogOut} onClick={() => { setProfile(false); setSignedIn(false) }}>Sign out</Button></div>}</div></div></header>
      <main className="content"><div className="contextbar"><span className="demo-label"><i /> Demonstration data</span>{page === 'dashboard' && <Select label="Period" value={period} options={['Last 6 months', 'Last 3 months']} onChange={setPeriod} />}</div>
        <Suspense fallback={<div className="panel loading" role="status">Loading view…</div>}>
        {page === 'dashboard' ? <Dashboard navigate={navigate} workspace={workspace} period={period} />
          : page === 'equipment' ? <Equipment key={workspace} workspace={workspace} tab={tab} setTab={setTab} />
            : <section className="panel staged"><h1>{title}</h1><p>This section is listed for navigation review. Its workflows are available in the current Field Planner application.</p><Button variant="primary" onClick={() => navigate('dashboard')}>Return to dashboard</Button></section>}
        </Suspense>
      </main>
    </div>
  </div>
}

createRoot(document.getElementById('root')).render(<App />)
