import React, { useState } from 'react'
import { Cloud, CloudLightning, CloudRain, CloudSnow, Download, Sun, Wind } from 'lucide-react'
import { Button, Panel, Select, Stat } from './ui'
import { Pending, useResource } from './live'
import { Grid } from './workflows'

const bands = {
  'Severe / Major Weather': ['red', 'Severe'],
  'High Weather Concern': ['orange', 'High concern'],
  'Possible Weather Concern': ['yellow', 'Possible concern'],
  'Good / Low Concern': ['mint', 'Low concern'],
}
const filterLabels = { owner: 'Area owner', area: 'Territory', city: 'City', state: 'State', day: 'Day of week',
  alert: 'Weather alert', forecast: 'Forecast type' }
const dayColumns = { Date: 'Date', Day: 'Day', 'Owner / Managed User': 'Area owner', 'Area / Team': 'Territory', City: 'City', State: 'State',
  Forecast: 'Forecast', Severity: 'Severity', 'Weather Alert': 'Alert', 'High Temp': 'High °F', 'Low Temp': 'Low °F',
  'Rain Chance %': 'Rain %', 'Rain/Snow Total': 'Precipitation (in)', 'Max Wind Gust': 'Gusts (mph)', 'Rain Timeframes': 'Rain windows',
  'Area Latitude': 'Latitude', 'Area Longitude': 'Longitude' }
const empty = { scope: 'workspace', sort: 'Severity', direction: 'Highest Risk First' }

function conditionIcon(description = '') {
  if (/thunder|storm/i.test(description)) return CloudLightning
  if (/snow|sleet/i.test(description)) return CloudSnow
  if (/rain|shower|drizzle/i.test(description)) return CloudRain
  return /clear|sun/i.test(description) ? Sun : Cloud
}

function dateLabel(value) {
  return value?.slice(0, 10) ?? '—'
}

function dailyHighlights(rows) {
  const days = new Map()
  for (const row of rows) {
    if (!row.Date) continue
    const date = dateLabel(row.Date)
    const priority = Object.keys(bands).indexOf(row.Severity)
    const old = days.get(date)
    if (!old || priority < Object.keys(bands).indexOf(old.Severity) ||
        (row.Severity === old.Severity && row['Rain Chance %'] > old['Rain Chance %'])) days.set(date, row)
  }
  return [...days.entries()].sort(([a], [b]) => a.localeCompare(b)).slice(0, 7)
}

export default function Weather({ workspace, role, navigate, onExpired, initial, manager }) {
  const [filters, setFilters] = useState({ ...empty, ...initial })
  const [severity, setSeverity] = useState(Object.keys(bands))
  const [page, setPage] = useState(1)
  const [hourly, setHourly] = useState(false)
  const scope = filters.scope
  const path = 'workspaces/' + workspace + '/weather'
  const base = { ...filters, ...(manager ? { reporting_manager: manager } : {}), severity: severity.join(',') }
  const { data, error, pending } = useResource(path + '?' + new URLSearchParams({ ...base, hourly }), onExpired, true)
  function focus(row) {
    const day = dateLabel(row.Date)
    setFilters(previous => ({ ...previous, owner: row['Owner / Managed User'], area: row['Area / Team'],
      city: row.City, start: day, end: day }))
    setHourly(false); setPage(1)
  }
  function set(key, value) {
    setFilters(previous => ({ ...previous, [key]: value }))
    setPage(1)
    if (key === 'city') setHourly(false)
  }
  function reset(nextScope = 'workspace') {
    setFilters({ ...empty, scope: nextScope }); setPage(1); setSeverity(Object.keys(bands)); setHourly(false)
  }

  return <>
    <Panel title="Weather outlook" action={<Button onClick={() => navigate('BET Scheduler')}>Open BET Scheduler</Button>}>
      {filters.coverage === 'dashboard' && <p>Dashboard coverage includes all active Brand Enhancement and Other teams. Reset weather filters to return to standard coverage.</p>}
      <div className="filterbar">
        {['Manager', 'Admin'].includes(role) && <Select label="Weather scope" value={scope}
          options={[{ value: 'workspace', label: 'Current workspace' }, { value: 'managed', label: 'All managed areas' }]}
          onChange={reset} />}
        {Object.entries(filterLabels).map(([key, label]) => <Select key={key} label={label} value={filters[key] ?? ''}
          options={[{ value: '', label: 'All' }, ...(data?.options[key] ?? [])]} onChange={value => set(key, value)} />)}
        <label className="select-control">From <input aria-label="Weather from date" type="date" value={filters.start ?? ''}
          onChange={e => set('start', e.target.value)} /></label>
        <label className="select-control">Through <input aria-label="Weather through date" type="date" value={filters.end ?? ''}
          onChange={e => set('end', e.target.value)} /></label>
        <Select label="Sort by" value={filters.sort} options={data?.sorts ?? [filters.sort]} onChange={value => set('sort', value)} />
        <Select label="Sort direction" value={filters.direction} options={data?.directions ?? [filters.direction]} onChange={value => set('direction', value)} />
        <Button onClick={() => reset(scope)}>Reset weather filters</Button>
      </div>
      <div className="filterbar" aria-label="Weather severity filters">
        {Object.keys(bands).map(value => <label className="checkbox-row" key={value}>
          <input type="checkbox" checked={severity.includes(value)} onChange={e => {
            setSeverity(e.target.checked ? [...severity, value] : severity.filter(item => item !== value)); setPage(1)
          }} /> {bands[value][1]}
        </label>)}
        {!!filters.city && <label className="checkbox-row"><input type="checkbox" checked={hourly}
          onChange={e => { setHourly(e.target.checked); setPage(1) }} /> Show hourly conditions</label>}
      </div>
    </Panel>
    {pending || error || !data ? <Pending error={error} /> : <>
      {!!data.errors.length && <Panel title="Forecast warnings">
        <p role="status">Weather data is unavailable for one or more territories.</p>
        <details open={hourly}><summary>Connection details</summary><ul>{data.errors.map((message, index) => <li key={index}>{message}</li>)}</ul></details>
      </Panel>}
      {!!data.unavailable.length && <p role="status">Unavailable workspaces: {data.unavailable.join(', ')}.</p>}
      <div className="stats-grid">
        {Object.entries(bands).map(([value, [tone, label]]) => <Stat key={value} label={label}
          value={data.rows.length ? data.totals[value] ?? 0 : '—'} icon={tone === 'red' ? CloudLightning : Wind} tone={tone} />)}
      </div>
      {data.risk.worst && <Panel className="weather-risk" title={'Areas checked · ' + data.risk.areas} subtitle="Distinct area owners and cities in the filtered forecast">
        {!!data.risk.expired && <p role="status">{data.risk.expired} forecast records are past their date or undated.
          <Button onClick={() => { setFilters(v => ({ ...v, start: data.risk.today, end: '' })); setPage(1) }}>Show current and upcoming dates</Button>
        </p>}
        {[[data.risk.worst, 'Highest risk area'], [data.risk.upcoming, 'Next high-risk day'],
          [data.risk.first?.Date < data.risk.today && data.risk.first, 'First high-risk day in selection (past)']]
          .map(([row, title]) => row && <div className="filterbar" key={title}>
            <strong>{title}</strong><span className={'badge ' + bands[row.Severity][0]}>{row.Severity}</span>
            <Button onClick={() => focus(row)}>{row.Date} · {row.City} · {row['Area / Team']} · {row['Owner / Managed User']}</Button>
          </div>)}
      </Panel>}
      {data.rows.length ? <Panel title="Highest risk by day">
        <div className="stats-grid weather-cards">{dailyHighlights(data.rows).map(([date, row]) => {
          const Icon = conditionIcon(row.Forecast)
          const [tone, label] = bands[row.Severity]
          return <button className="stat clickable" type="button" key={date} onClick={() => focus(row)}>
            <div className="stat-top"><span className={'stat-icon ' + tone}><Icon size={21} /></span><b>{row.Day}</b></div>
            <span className="stat-label">{date} · {row.City}{date < data.risk.today ? ' · Past' : ''}</span>
            <strong>{row['High Temp'] ?? '—'}°</strong>
            <small>{label} · {row['Rain Chance %'] ?? '—'}% rain · Low {row['Low Temp'] ?? '—'}°</small>
          </button>
        })}</div>
      </Panel> : <Panel title="Forecast unavailable"><p>No forecast matches the selected scope and filters.</p></Panel>}
      {!!data.rows.length && <Panel title={hourly ? 'Hourly forecast' : 'Forecast details'}>
        <div className="download-row">
          {['xlsx', 'csv'].map(format => <a key={format} className="button"
            href={'/api/' + path + '?' + new URLSearchParams({ ...base, format })}>
            <Download size={16} /> {format === 'xlsx' ? 'Daily forecast Excel' : 'Daily forecast CSV'}
          </a>)}
        </div>
        {hourly ? <Grid rows={data.hourly.slice((page - 1) * 25, page * 25)}
          columns={{ Hour: 'Local hour', Forecast: 'Conditions', 'Rain Chance %': 'Rain chance %', 'Rain/Snow Total': 'Precipitation (in)' }} />
          : <Grid rows={data.rows.slice((page - 1) * 25, page * 25).map(row => ({
            ...row, Date: dateLabel(row.Date), Severity: <span className={'badge ' + (bands[row.Severity]?.[0] ?? 'gray')}>{row.Severity}</span>,
          }))} columns={dayColumns} />}
        <div className="pagination"><span>Page {page}</span><div>
          <Button disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
          <Button disabled={page * 25 >= (hourly ? data.hourly.length : data.rows.length)} onClick={() => setPage(page + 1)}>Next</Button>
        </div></div>
      </Panel>}
    </>}
  </>
}
