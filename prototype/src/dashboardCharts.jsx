import React from 'react'
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from 'recharts'
import { ArrowRight } from 'lucide-react'
import { Button, Panel, Progress } from './ui'

export default function DashboardCharts({ data, navigate }) {
  const overdue = Math.min(data.overdue_followups, data.open_followups)
  const items = [
    { name: 'Overdue', value: overdue, color: '#f97316' },
    { name: 'Other open follow-ups', value: data.open_followups - overdue, color: '#10b981' },
  ]
  const overdueRate = data.open_followups ? Math.round(100 * overdue / data.open_followups) : null
  return <div className="dashboard-grid">
    <Panel title="Follow-up status" subtitle="Open follow-ups in this workspace"
      action={<Button icon={ArrowRight} onClick={() => navigate('Follow-Ups')}>Review</Button>}>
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
    </Panel>
    <Panel title="Operational priorities" subtitle="Work that needs a decision">
      <div className="priority"><div><b>{data.deferred_available} available deferred work orders</b><small>Review work available for assignment.</small></div><Button onClick={() => navigate('Deferred Work Orders')}>Review</Button></div>
      <div className="priority"><div><b>{data.needs_rescheduled} schedule stops need rescheduling</b><small>Check the full schedule before updating dates.</small></div><Button onClick={() => navigate('View Schedule')}>Open schedules</Button></div>
    </Panel>
  </div>
}
