import {ToolPage, ToolAction} from './ToolExports'
import React, { useEffect, useState } from 'react'
import { MapPin, Store, Users, Wrench } from 'lucide-react'
import { Pending, useResource } from './live'
import { Button, Panel, SearchBox, Select, Stat } from './ui'
import GeographicMap, { located } from './GeographicMap'
import { Grid, MapDownload, Pager } from './workflows'

const services = {
  bet: ['Brand Enhancement', 'brand_team'],
  pmt: ['PMT', 'pmt_technician'],
  calibration: ['Calibration', 'calibration_technician'],
}
const initial = { service: 'bet', city: '', owner: '', status: '' }
const owner = row => row['Managed Area']
const describe = row => [owner(row), row.address, [row.city, row.state].filter(Boolean).join(', '),
  ...Object.values(services).map(([name, key]) => name + ' · ' + (row[key] || 'Unassigned'))]

function StoreBreakdown({ totals }) {
  const areas = n => n + (n === 1 ? ' area' : ' areas')
  return <div role="group" aria-label="Active store records before filters">
    <strong>Active store records · before filters</strong>
    <div className="import-counts">
      <span>My stores<b>{totals.own_stores?.toLocaleString() ?? 'Unavailable'}</b></span>
      <span>Other managed stores · {areas(totals.managed_areas)}<b>{totals.managed_stores.toLocaleString()}</b></span>
      <span>Total · {areas(totals.areas)}<b>{totals.stores.toLocaleString()}</b></span>
    </div>
    {totals.unavailable.length > 0 && <p role="status">Totals exclude unavailable areas · {totals.unavailable.join(', ')}</p>}
  </div>
}

export default function ManagedMap({ workspace, onExpired, scope = {}, fromManager = false, includeOwn = false }) {
  const [filters, setFilters] = useState(initial)
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [query, setQuery] = useState('')
  useEffect(() => {
    const timer = setTimeout(() => setQuery(search), 250)
    return () => clearTimeout(timer)
  }, [search])
  const request = { ...filters, q: query, ...scope, ...(includeOwn && { include_own: '1' }) }
  const mapStart = React.useRef(null)
  const params = new URLSearchParams(request)
  const result = useResource(query === search ? 'managed-map?' + params : null, onExpired)
  const { data, error } = result
  const change = key => value => {
    setPage(1)
    setFilters(previous => ({ ...previous, [key]: value }))
  }
  const [service, field] = services[filters.service]
  const columns = { 'Roll-Up Manager': 'Manager', 'Managed Area': 'Area', store_number: 'Store',
    city: 'City', state: 'State', [field]: service, latitude: 'Latitude', longitude: 'Longitude' }
  const mapped = data?.rows.filter(located) || []
  const opened = React.useRef(false)
  useEffect(() => {
    if (data && (fromManager || includeOwn) && mapStart.current && !opened.current) {
      opened.current = true
      mapStart.current.scrollIntoView({ block: 'start' })
    }
  }, [fromManager, includeOwn, data])
  const colors = data?.choices.colors || {}
  const counts = new Map()
  for (const row of mapped) counts.set(owner(row), (counts.get(owner(row)) || 0) + 1)
  const color = row => colors[owner(row)]
  return <ToolPage group="managed_map" workspace={workspace} filters={request}>
  <Panel action={<ToolAction name="assignments" disabled={!data || search!==query}/>} title={includeOwn ? 'All active stores' : fromManager ? 'Stores across managed areas' : 'Managed area assignments'}
    subtitle={includeOwn ? 'Includes your own workspace. A store listed in two areas counts once in each.' :
      scope.reporting_manager ? 'Only areas reporting to this manager. The manager’s own workspace is excluded.' :
      'Managed areas only. Your own workspace is excluded. Each area counts its own store records.'}>
    <div ref={mapStart} style={{ scrollMarginTop: '90px' }}>
      {data && includeOwn && <StoreBreakdown totals={data.totals} />}
      {data && <p role="status">{mapped.length} of {data.total} matching stores mapped · {data.total - mapped.length} without usable coordinates</p>}
    </div>
    {data && !mapped.length && <p>{data.total ? 'These stores need valid coordinates before they can appear on the map.' : 'No active stores match this selection.'}</p>}
    {mapped.length > 0 && <>
      <GeographicMap title="Managed stores by area" stores={mapped} describe={describe} colorFor={color}
        clusterStores={mapped.length >= 75} fitKey={params.toString()} />
      <div className="map-legend" aria-label="Managed area legend">
        {[...counts].map(([name, count]) => <Button key={name} aria-pressed={filters.owner === name}
          onClick={() => change('owner')(filters.owner === name ? '' : name)}>
          <i style={{ background: colors[name] }} />{name} · {count}
        </Button>)}
      </div>
    </>}
    <div className="filterbar">
      <Select label="Work group" value={filters.service} onChange={change('service')}
        options={Object.entries(services).map(([value, [label]]) => ({ value, label }))} />
      {Object.entries({ owner: 'Managed area', city: 'City' }).map(([key, label]) =>
        <Select key={key} label={label} value={filters[key]} onChange={change(key)}
          options={[{ label: 'All', value: '' }, ...(data?.choices[key] || [])]} />)}
      <Select label="Assignment status" value={filters.status} onChange={change('status')} options={[
        { value: '', label: 'All' }, { value: 'assigned', label: 'Assigned' },
        { value: 'unassigned', label: 'Unassigned' }, { value: 'missing', label: 'Missing coordinates' }]} />
      <SearchBox placeholder="Find managed stores" value={search} onChange={value => { setPage(1); setSearch(value) }} />
      <Button onClick={() => { setFilters(initial); setSearch(''); setPage(1) }}>Reset filters</Button>
    </div>
    {error || !data ? <Pending error={error} /> : <>
      {!includeOwn && data.totals.unavailable.length > 0 && <p role="status">Unavailable areas · {data.totals.unavailable.join(', ')}</p>}
      <div className="stats">
        {!includeOwn && <Stat icon={Users} tone="violet" label="Managed areas with stores" value={data.totals.areas} />}
        {!includeOwn && <Stat icon={Store} tone="mint" label="Managed store records" value={data.totals.stores.toLocaleString()} />}
        <Stat icon={Wrench} tone="orange" label="PMT assigned" value={data.totals.pmt} />
        <Stat icon={MapPin} tone="mint" label="Calibration assigned" value={data.totals.calibration} />
      </div>
      <div className="filterbar">
        <MapDownload title="Managed store assignments" filename="manager_rollup_store_map.html"
          stores={mapped} color={color} label={owner} details={describe}>Export managed map</MapDownload>
        {data.total > 0 && ['xlsx', 'csv'].map(format => <a className="button secondary" key={format}
          href={'/api/managed-map?' + params + '&format=' + format}>Assignments {format === 'xlsx' ? 'Excel' : 'CSV'}</a>)}
      </div>
      <Grid columns={columns} rows={data.rows.slice((page - 1) * 25, page * 25)} />
      <Pager page={page} total={data.total} setPage={setPage} allowJump />
    </>}
  </Panel></ToolPage>
}
