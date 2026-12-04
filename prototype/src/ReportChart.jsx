import React from 'react'
import { Bar, BarChart, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Panel } from './ui'

const colors = ['#00b86b', '#2563eb', '#ff7a00', '#06b6d4', '#9333ea']

export default function ReportChart({ table }) {
  const labelColumns = table.columns.filter(column => column !== 'Count')
  const rows = table.rows.slice(0, 12).map(row => ({
    label: labelColumns.slice(0, 2).map(key => row[key]).filter(Boolean).join(' · ') || 'Unspecified',
    Count: row.Count,
  }))
  return <Panel title={table.name}
    subtitle={table.total > rows.length ? 'Showing ' + rows.length + ' groups from the report preview' : undefined}>
    <div style={{ height: 290 }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} margin={{ top: 12, right: 10, bottom: 12, left: 0 }}>
          <XAxis dataKey="label" axisLine={false} tickLine={false} hide={rows.length > 6} />
          <YAxis tickLine={false} axisLine={false} allowDecimals={false} width={48} />
          <Tooltip cursor={{ fill: 'var(--hover)' }} contentStyle={{ background: 'var(--surface)', color: 'var(--ink)', borderRadius: 10 }} />
          <Bar dataKey="Count" radius={[6, 6, 0, 0]}>{rows.map((row, index) => <Cell key={index} fill={colors[index % colors.length]} />)}</Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  </Panel>
}
