import React from 'react'
import { Bar, BarChart, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Button, Panel, Select } from './ui'

const colors = ['#00b86b', '#2563eb', '#ff7a00', '#06b6d4', '#9333ea']

export default function ReportChart({ tables, load, onExpired }) {
  const [table, setTable] = React.useState(tables[0])
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState('')
  async function change(name, page) {
    setError('')
    setBusy(true)
    try {
      setTable(page === 1 ? tables.find(item => item.name === name) : await load(name, page))
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally { setBusy(false) }
  }
  const labelColumns = table.columns.filter(column => column !== 'Count')
  const rows = table.rows.map(row => ({
    label: labelColumns.map(key => row[key] ?? 'Unspecified').join(' · '),
    Count: row.Count,
  }))
  const offset = (table.page - 1) * 25
  return <Panel title={table.name} subtitle={labelColumns.map(column => column.replaceAll('_', ' ')).join(' · ')}>
    <div className="filterbar">
      <Select label="Chart breakdown" disabled={busy} options={tables.map(item => item.name)}
        value={table.name} onChange={name => change(name, 1)} />
      <span role="status">{busy ? 'Loading groups…' : `Groups ${offset + 1}–${offset + rows.length} of ${table.total}`}</span>
      {table.total > 25 && <>
        <Button disabled={busy || table.page === 1} onClick={() => change(table.name, table.page - 1)}>Previous groups</Button>
        <Button disabled={busy || offset + rows.length >= table.total} onClick={() => change(table.name, table.page + 1)}>Next groups</Button>
      </>}
    </div>
    {error && <p role="alert">{error}</p>}
    <div style={{ height: Math.max(140, rows.length * 44 + 45) }}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart layout="vertical" data={rows} margin={{ top: 12, right: 36, bottom: 12, left: 0 }}>
          <XAxis type="number" axisLine={false} tickLine={false} allowDecimals={false} />
          <YAxis type="category" dataKey="label" tickLine={false} axisLine={false} width={135} interval={0}
            tick={{ fontSize: 12, fill: 'var(--ink)' }} tickFormatter={label => label.length > 38 ? label.slice(0, 37) + '…' : label} />
          <Tooltip cursor={{ fill: 'var(--hover)' }} contentStyle={{ background: 'var(--surface)', color: 'var(--ink)', borderRadius: 10 }} />
          <Bar dataKey="Count" maxBarSize={30} label={{ position: 'right', fill: 'var(--ink)' }}
            radius={[0, 6, 6, 0]}>{rows.map((row, index) => <Cell key={index} fill={colors[index % colors.length]} />)}</Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  </Panel>
}
