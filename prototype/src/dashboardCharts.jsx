import { useEnabled } from './availability'
import {ToolAction} from './ToolExports'
import React from 'react'
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from 'recharts'
import { ArrowRight } from 'lucide-react'
import { Button, Panel, Progress } from './ui'

export function EquipmentStatusChart({ totals, select }) {
  const items = [
    ['Closed Complete', totals.closed, '#00b86b'], ['Accepted', totals.accepted, '#ff7a00'],
    ['Work In Progress', totals.wip, '#2563eb'], ['Other', totals.unknown, '#738197'], ['Cancelled', totals.cancelled, '#d34a45'],
  ].map(([name, value, color]) => ({ name, value, color })).filter(row => row.value > 0)
  return <Panel title="Work order status">
    {items.length ? <>
      <ResponsiveContainer width="100%" height={184}>
        <PieChart><Pie data={items} dataKey="value" innerRadius={48} outerRadius={80} stroke="none" cornerRadius={5}
          cursor="pointer" onClick={row => select(row.name)} isAnimationActive={false}>
          {items.map(row => <Cell key={row.name} fill={row.color} />)}
        </Pie><Tooltip contentStyle={{ background: 'var(--surface)', borderRadius: 10 }} /></PieChart>
      </ResponsiveContainer>
      <div className="filterbar">{items.map(row => <button key={row.name} className="scope-link"
        style={{ textDecorationColor: row.color }} onClick={() => select(row.name)}>{row.name} · {row.value}</button>)}</div>
    </> : <p>No work orders in this scope.</p>}
  </Panel>
}

export default function DashboardCharts({ data, navigate }) {
  const enabled = useEnabled()
  const overdue = Math.min(data.overdue_followups, data.open_followups)
  const items = [
    { name: 'Overdue', value: overdue, color: '#f97316' },
    { name: 'Other open follow-ups', value: data.open_followups - overdue, color: '#10b981' },
  ]
  const overdueRate = data.open_followups ? Math.round(100 * overdue / data.open_followups) : null
  return <div className="dashboard-grid">
    {enabled('Follow-Ups') && <Panel title="Follow-up status" subtitle="Open follow-ups in this workspace"
      action={<><ToolAction name="followup_status"/><Button icon={ArrowRight} onClick={() => navigate('Follow-Ups')}>Review</Button></>}>
      {overdueRate === null ? <p className="empty">There are no open follow-ups.</p> : <>
        <div className="donut">
          <ResponsiveContainer width="100%" height={188}>
            <PieChart><Pie data={items} dataKey="value" innerRadius={66} outerRadius={83} startAngle={90} endAngle={-270} stroke="none" cornerRadius={8}>
              {items.map(item => <Cell key={item.name} fill={item.color} />)}
            </Pie><Tooltip contentStyle={{ background: 'var(--surface)', borderColor: 'var(--track)', borderRadius: 10 }} /></PieChart>
          </ResponsiveContainer>
          <div className="donut-label"><strong>{data.open_followups}</strong><span>Open</span></div>
        </div>
        <Progress value={overdueRate} tone="orange" /><p className="thresholds">{overdue} overdue · {overdueRate}% of open follow-ups</p>
      </>}
    </Panel>}
    {(enabled('Deferred Work Orders') || enabled('View Schedule')) && <Panel action={<ToolAction name="priorities"/>} title="Operational priorities" subtitle="Work that needs a decision">
      {enabled('Deferred Work Orders') && <div className="priority"><div><b>{data.deferred_available} available deferred work orders</b><small>Review work available for assignment.</small></div><Button onClick={() => navigate('Deferred Work Orders')}>Review</Button></div>}
      {enabled('View Schedule') && <div className="priority"><div><b>{data.needs_rescheduled} schedule stops need rescheduling</b><small>Check the full schedule before updating dates.</small></div><Button onClick={() => navigate('View Schedule')}>Open schedules</Button></div>}
    </Panel>}
  </div>
}
