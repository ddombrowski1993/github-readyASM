import React from 'react'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis, Pie, PieChart, Cell } from 'recharts'
import { ArrowDownRight, ArrowRight, CalendarDays, CircleCheck, ClipboardList, CloudLightning, Store, Users } from 'lucide-react'
import { Button, Panel, Progress, Stat } from './ui'
import { pct, people, total, trend } from './data'

export function Dashboard({ navigate, workspace, period }) {
  const active = workspace === 'All workspaces' ? people : people.filter(person => person.asm === workspace)
  const series = period === 'Last 3 months' ? trend.slice(-3) : trend
  const scale = active.length / people.length
  const activity = series.map(row => ({ ...row, scheduled: Math.round(row.scheduled * scale), completed: Math.round(row.completed * scale) }))
  const current = activity.at(-1)
  const rate = pct(current.completed, current.scheduled - current.completed)
  const results = [{ name: 'Completed', value: current.completed, color: '#04bb80' }, { name: 'Remaining', value: current.scheduled - current.completed, color: 'var(--track)' }]
  return <>
    <div className="hero">
      <div><p className="hero-label"><CalendarDays size={15} /> JUNE 2027 OPERATIONS</p><h1>Operations overview</h1><p>Track field activity, preventive maintenance, and the work your teams still have ahead.</p><Button icon={ArrowRight} variant="hero-button" onClick={() => navigate('equipment')}>Explore equipment reporting</Button></div>
      <div className="hero-art" aria-hidden="true"><svg viewBox="0 0 464 245" preserveAspectRatio="xMidYMid slice"><defs><pattern id="coordinate-grid" width="26" height="26" patternUnits="userSpaceOnUse"><path d="M26 0H0V26" fill="none" stroke="#75ffd8" strokeOpacity=".16" strokeWidth="1"/></pattern><linearGradient id="route" x2="1" y2="0"><stop stopColor="#42ffbd" stopOpacity=".35"/><stop offset="1" stopColor="#9affde"/></linearGradient></defs><rect width="464" height="245" fill="url(#coordinate-grid)"/><g fill="none" stroke="#54deb0" opacity=".16"><path d="M-10 175Q64 100 165 143T301 104T490 34"/><path d="M-10 191Q62 115 153 157T309 119T490 54"/><path d="M-10 206Q60 133 147 173T317 135T490 72"/><path d="M-10 219Q55 150 141 187T321 152T490 90"/></g><path d="M46 211L101 169 165 179 230 121 284 138 350 66 412 82 458 30" fill="none" stroke="url(#route)" strokeWidth="3" strokeLinejoin="round"/>{[[101,169],[230,121],[350,66],[412,82]].map(([x,y],i)=><g key={x}><circle cx={x} cy={y} r={i===2?20:11} fill="#30ffc4" opacity=".18"/><circle cx={x} cy={y} r={i===2?7:4} fill="#8fffd9"/></g>)}</svg></div>
    </div>
    <div className="stats">
      <Stat icon={Store} tone="blue" label="Total stores" value={total(active, 'stores')} detail="In the selected workspace" onClick={() => navigate('equipment', 'Work orders')} />
      <Stat icon={Users} tone="violet" label="Active technicians" value={active.length} detail="Across the selected territories" onClick={() => navigate('equipment', 'Technicians')} />
      <Stat icon={CircleCheck} tone="mint" label="PM completion" value={rate + '%'} detail={current.completed + ' of ' + current.scheduled + ' scheduled stores'} onClick={() => navigate('equipment')} />
      <Stat icon={ClipboardList} tone="orange" label="Open equipment work orders" value={total(active, 'open')} detail="Across all equipment types" onClick={() => navigate('equipment', 'Work orders')} />
    </div>
    <div className="dashboard-grid">
      <Panel title="Monthly schedule performance" subtitle="Completed stores compared with planned stops" action={<span className="legend"><i className="mint-dot" />Completed <i className="blue-dot" />Scheduled</span>}>
        <div className="chart"><ResponsiveContainer width="100%" height={245}><AreaChart data={activity} margin={{ top: 14, right: 8, left: -18, bottom: 0 }}><defs><linearGradient id="complete-fill" x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stopColor="#10b981" stopOpacity={.26} /><stop offset="100%" stopColor="#10b981" stopOpacity={.025} /></linearGradient></defs><CartesianGrid vertical={false} stroke="var(--track)" strokeDasharray="4 5" /><XAxis dataKey="month" axisLine={false} tickLine={false} /><YAxis axisLine={false} tickLine={false} allowDecimals={false} /><Tooltip contentStyle={{ background: 'var(--surface)', borderColor: 'var(--track)', borderRadius: 12 }} /><Area type="monotone" dataKey="scheduled" name="Scheduled" stroke="#3b82f6" strokeDasharray="6 4" fill="none" strokeWidth={2.5} /><Area type="monotone" dataKey="completed" name="Completed" stroke="#10b981" fill="url(#complete-fill)" strokeWidth={3} /></AreaChart></ResponsiveContainer></div>
      </Panel>
      <Panel title="June completion" subtitle="Scheduled store visits" action={<span className="badge mint">Current month</span>}>
        <div className="donut"><ResponsiveContainer width="100%" height={188}><PieChart><Pie data={results} dataKey="value" innerRadius={66} outerRadius={83} startAngle={90} endAngle={-270} stroke="none" cornerRadius={8} paddingAngle={3}>{results.map(row => <Cell key={row.name} fill={row.color} />)}</Pie><Tooltip contentStyle={{ background: 'var(--surface)', borderRadius: 10 }} /></PieChart></ResponsiveContainer><div className="donut-label"><strong>{rate}%</strong><span>Completed</span></div></div>
        <div className="donut-summary"><span><i className="mint-dot" /> Completed <b>{current.completed}</b></span><span><i className="gray-dot" /> Remaining <b>{current.scheduled - current.completed}</b></span></div>
      </Panel>
    </div>
    <div className="dashboard-grid">
      <Panel title="Operational priorities" subtitle="Items to review in the selected workspace"><div className="priority"><span className="stat-icon orange"><ClipboardList size={19} /></span><div><b>Review outstanding equipment work</b><small>{total(active, 'open')} equipment work orders remain open</small></div><Button icon={ArrowDownRight} onClick={() => navigate('equipment', 'Work orders')}>Review</Button></div><div className="priority"><span className="stat-icon blue"><CloudLightning size={19} /></span><div><b>Weather monitoring</b><small>No live weather feed is connected in this preview.</small></div></div></Panel>
      <Panel title="Team performance" subtitle="Equipment work order completion"><div className="mini-rank">{active.map(person => ({ ...person, rate: pct(person.done, person.open) })).sort((a,b) => b.rate - a.rate).slice(0,3).map(person => <div key={person.employee}><span>{person.name}</span><Progress value={person.rate} /><b>{person.rate}%</b></div>)}</div></Panel>
    </div>
  </>
}
