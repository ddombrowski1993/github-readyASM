import React from 'react'
import { Bar, BarChart, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Panel } from './ui'

const colors = ['#00b86b', '#2563eb', '#ff7a00', '#06b6d4', '#ef4444', '#a855f7']

function group(rows, key) {
  const data = new Map()
  for (const row of rows) {
    const label = row[key] || 'Unassigned'
    if (!data.has(label)) data.set(label, { label })
    data.get(label)[row.event_type] = row.total
  }
  return [...data.values()]
}

export default function WorkOrderChangeCharts({ daily, technicians }) {
  const labels = [...new Set(daily.map(row => row.event_type))]
  const technicianTypes = new Set(technicians.map(row => row.event_type))
  const color = key => colors[labels.indexOf(key) % colors.length]
  return <div className="dashboard-grid">
    <Panel title="Changes by upload date">
      <ResponsiveContainer width="100%" height={250}>
        <LineChart data={group(daily, 'day')}>
          <XAxis dataKey="label" /><YAxis allowDecimals={false} /><Tooltip /><Legend />
          {labels.map(key => <Line key={key} dataKey={key} name={key.replaceAll('_', ' ')} stroke={color(key)} strokeWidth={3} />)}
        </LineChart>
      </ResponsiveContainer>
    </Panel>
    <Panel title="Changes by technician" subtitle="Top technician and event-type combinations by count.">
      <ResponsiveContainer width="100%" height={250}>
        <BarChart data={group(technicians, 'pm_technician')}>
          <XAxis dataKey="label" /><YAxis allowDecimals={false} /><Tooltip /><Legend />
          {[...technicianTypes].map(key => <Bar key={key} dataKey={key} name={key.replaceAll('_', ' ')} fill={color(key)} radius={[4, 4, 0, 0]} />)}
        </BarChart>
      </ResponsiveContainer>
    </Panel>
  </div>
}
