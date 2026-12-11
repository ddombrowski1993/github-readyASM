import React, { useState } from 'react'
import { Download, MapPin } from 'lucide-react'
import GeographicMap, { located } from './GeographicMap'
import { Pending, useResource } from './live'
import { Button, Panel, Select, Stat } from './ui'
import { Grid, Pager } from './workflows'

const initial = { vendor: '', state: '', market: '', status: '', territories: true, labels: true, unassigned: true }
const describe = row => [row.address, [row.city, row.state, row.zip].filter(Boolean).join(' '),
  row.vendor_label, row.landscaping_schedule]
const vendorColor = row => row.color

export default function Landscaping({ workspace, onExpired }) {
  const [filters, setFilters] = useState(initial)
  const [query, setQuery] = useState('')
  const [dots, setDots] = useState(true)
  const [page, setPage] = useState(1)
  const path = 'workspaces/' + workspace + '/landscaping?' + new URLSearchParams({ ...filters, q: query })
  const { data, error } = useResource(path, onExpired, true)
  const change = (key, value) => { setFilters(current => ({ ...current, [key]: value })); setPage(1) }
  const columns = { 'Landscaping Vendor': 'Vendor', Stores: 'Stores', '% of Landscaping Stores': 'Share of stores' }
  const largest = data?.summary.find(row => row['Landscaping Vendor'] !== 'Unassigned')
  return <><h1>Landscaping</h1>
    {data && <div className="stats">{[
      ['Total stores', data.total, 'blue'], ['Vendors', data.vendors, 'teal'], ['Assigned', data.assigned, 'green'],
      ['Unassigned', data.total - data.assigned, 'orange'], ['Largest vendor', largest?.Stores ?? 0, 'violet', largest?.['Landscaping Vendor']],
    ].map(([label, value, tone, detail]) => <Stat key={label} label={label} value={value} icon={MapPin} tone={tone} detail={detail} />)}</div>}
    <Panel title="Landscaping assignments">
      <div className="filterbar">
        {Object.entries({ vendor: 'Landscaping vendor', state: 'State', market: 'Market' }).map(([key, label]) =>
          <Select label={label} key={key} value={filters[key]} onChange={value => change(key, value)}
            options={[{ value: '', label: 'All' }, ...(data?.choices[key] ?? [])]} />)}
        <Select label="Assignment status" value={filters.status} onChange={value => change('status', value)}
          options={[{ value: '', label: 'All' }, { value: 'assigned', label: 'Assigned' }, { value: 'unassigned', label: 'Unassigned' }]} />
      </div>
      <form className="filterbar" onSubmit={event => {
        event.preventDefault(); setQuery(String(new FormData(event.currentTarget).get('store')).trim()); setPage(1)
      }}>
        <label className="select-control">Find store on map<input name="store" maxLength={120} /></label>
        <Button type="submit">Find store</Button>
        <Button type="reset" onClick={() => { setQuery(''); setPage(1) }}>Clear search</Button>
      </form>
      <div className="filterbar">
        <label><input type="checkbox" checked={dots || !!query} disabled={!!query} onChange={event => setDots(event.target.checked)} /> Store dots</label>
        {Object.entries({ territories: 'Vendor territory shading', labels: 'Vendor labels', unassigned: 'Unassigned stores' })
          .map(([key, label]) => <label key={key}><input type="checkbox" checked={filters[key]}
            onChange={event => change(key, event.target.checked)} /> {label}</label>)}
        {['csv', 'xlsx'].map(format => <a key={format} className="button secondary" href={'/api/' + path + '&format=' + format}>
          <Download size={16} />{format === 'xlsx' ? 'Excel' : 'CSV'}</a>)}
      </div>
      {query && <p>Store search includes all active stores in this workspace.</p>}
      {error && data && <p role="alert">{error}</p>}
      {data ? <>
        {data.stores.some(located) ? <GeographicMap title="Landscaping territory map" stores={data.stores} areas={data.areas}
          describe={describe} colorFor={vendorColor} showMarkers={dots || !!query} fitKey={path} />
          : <p>No stores with coordinates match this view.</p>}
        <ul className="filterbar" aria-label="Vendor map legend">{data.legend.map(row => <li key={row['Landscaping Vendor']}>
          <span style={{ color: row.color }} aria-hidden="true">● </span>{row['Landscaping Vendor']} ({row.Stores})
        </li>)}</ul>
        <Grid id="id" rows={data.stores.slice((page - 1) * 25, page * 25)} columns={{ store_number: 'Store', address: 'Address',
          city: 'City', state: 'State', market: 'Market', vendor_label: 'Vendor', landscaping_schedule: 'Landscaping schedule' }} />
        <Pager page={page} total={data.stores.length} setPage={setPage} />
      </> : <Pending error={error} />}
    </Panel>
    {data && <Panel title="Vendor overview"><Grid rows={data.summary} columns={columns} id="Landscaping Vendor" /></Panel>}
  </>
}
