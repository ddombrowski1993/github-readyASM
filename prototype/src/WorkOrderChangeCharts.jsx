import React from 'react'
import { Bar, BarChart, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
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

export function WorkOrderOverviewCharts({ statuses, workTypes, drill }) {
  const totals = new Map()
  for (const row of workTypes) totals.set(row.work_type_group, (totals.get(row.work_type_group) ?? 0) + row.total)
  const counts = [...totals].map(([name, total]) => ({ name, total })).sort((a, b) => b.total - a.total)
  const technicians = group(workTypes.map(row => ({ ...row, event_type: row.work_type_group })), 'pm_technician')
  return <>
    <div className="dashboard-grid">
      <Panel title="Status breakdown"><ResponsiveContainer width="100%" height={250}>
        <PieChart><Pie data={statuses} dataKey="total" nameKey="status" innerRadius="42%" outerRadius="75%"
          cursor="pointer" onClick={(_, index) => drill({ normalized_status: [statuses[index].status] })}>
          {statuses.map((row, index) => <Cell key={row.status} fill={colors[index % colors.length]} />)}
        </Pie><Tooltip /><Legend /></PieChart>
      </ResponsiveContainer></Panel>
      <Panel title="Work type breakdown"><ResponsiveContainer width="100%" height={250}>
        <BarChart data={counts}><XAxis dataKey="name" /><YAxis allowDecimals={false} /><Tooltip />
          <Bar dataKey="total" name="Work orders" fill={colors[1]} radius={[4, 4, 0, 0]}
            cursor="pointer" onClick={(_, index) => drill({ work_type_group: [counts[index].name] })} />
        </BarChart>
      </ResponsiveContainer></Panel>
    </div>
    <Panel title="Work type by PM technician">
      <div className="table-wrap"><div style={{ minWidth: Math.max(320, technicians.length * 90) }}>
        <ResponsiveContainer width="100%" height={280}>
          <BarChart data={technicians}><XAxis dataKey="label" /><YAxis allowDecimals={false} /><Tooltip /><Legend />
            {counts.map(({ name }, index) => <Bar key={name} dataKey={name} stackId="types" fill={colors[index % colors.length]}
              cursor="pointer" onClick={(_, i) => drill({ pm_technician: [technicians[i].label], work_type_group: [name] })} />)}
          </BarChart>
        </ResponsiveContainer>
      </div></div>
    </Panel>
  </>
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
