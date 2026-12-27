import {ToolPage, ToolAction} from './ToolExports'
import React, { useState } from 'react'
import { Cloud, CloudLightning, CloudRain, CloudSnow, Download, Sun, Wind } from 'lucide-react'
import { Button, Panel, Select, Stat } from './ui'
import { Pending, useResource } from './live'
import { Grid } from './RecordTable'
import {useEnabled} from './availability'
import SnowWatch from './SnowWatch'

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
const locations = ['owner', 'area', 'city', 'state']
const conditions = ['day', 'alert', 'forecast']

function nextFilters(previous, key, value) {
  const next = key === 'severity' ? { ...previous } : { ...previous, [key]: value }
  if (locations.includes(key)) {
    for (const field of locations.slice(locations.indexOf(key) + 1)) delete next[field]
  }
  if (locations.includes(key) || ['start', 'end', 'severity'].includes(key) || conditions.includes(key)) {
    for (const field of conditions.slice(conditions.indexOf(key) + 1)) delete next[field]
  }
  return next
}

function conditionIcon(description = '') {
  if (/thunder|storm/i.test(description)) return CloudLightning
  if (/snow|sleet/i.test(description)) return CloudSnow
  if (/rain|shower|drizzle/i.test(description)) return CloudRain
  return /clear|sun/i.test(description) ? Sun : Cloud
}

function dateLabel(value) {
  return value?.slice(0, 10) ?? '—'
}

function NoForecast({data, severity}) {
  if (data.options.severity) return <Panel title="No matching forecast">
    <p>{severity.length ? 'No forecast matches the selected scope and filters. Reset weather filters to see all available days.' :
      'Select a severity level to include forecast results.'}</p>
  </Panel>
  if (data.errors.length || data.unavailable.length) return <Panel title="Forecast unavailable">
    <p>Weather risk is unknown for this scope. Review the warnings above and try again.</p>
  </Panel>
  return <Panel title="No weather territories">
    <p>No active weather areas were found in this scope. Check Brand Enhancement teams and their locations.</p>
  </Panel>
}

export default function Weather({ workspace, role, navigate, onExpired, initial, manager, rememberView }) {
  const [filters, setFilters] = useState({ ...empty, ...initial })
  const [severity, setSeverity] = useState(Object.keys(bands))
  const [page, setPage] = useState(1)
  const [hourly, setHourly] = useState(false)
  const scope = filters.scope
  const enabled = useEnabled()
  React.useEffect(() => rememberView?.(scope === 'managed' ? 'managed' : ''), [scope, rememberView])
  const path = 'workspaces/' + workspace + '/weather'
  const base = { ...filters, ...(manager ? { reporting_manager: manager } : {}), severity: severity.join(',') }
  const { data, error, pending } = useResource(path + '?' + new URLSearchParams({ ...base, hourly }), onExpired, true)
  function focus(row) {
    const day = dateLabel(row.Date)
    setFilters(previous => ({ ...previous, owner: row['Owner / Managed User'], area: row['Area / Team'],
      city: row.City, state:row.State||'', start: day, end: day }))
    setHourly(false); setPage(1)
  }
  function set(key, value) {
    setFilters(previous => nextFilters(previous, key, value))
    setPage(1)
    if (['owner', 'area', 'city'].includes(key)) setHourly(false)
  }
  function reset(nextScope = 'workspace') {
    setFilters({ ...empty, scope: nextScope }); setPage(1); setSeverity(Object.keys(bands)); setHourly(false)
  }

  function filterChoice(key) {
    const options=data?.options[key] ?? []
    return <Select key={key} label={filterLabels[key]} value={filters[key] ?? ''}
      options={[{value:'',label:'All'}, ...options,
        ...(filters[key] && !options.includes(filters[key]) ? [{value:filters[key],label:filters[key]+' (unavailable)'}] : [])]}
      onChange={value=>set(key,value)}/>
  }

  return <ToolPage group="weather" workspace={workspace} filters={{...base,hourly}}
      names={['risk','daily','details',...(hourly && data?.hourly?.length ? ['hourly'] : [])]}>
    <Panel title="Weather outlook" subtitle="Review store snowfall and team forecasts before adjusting schedules."
      action={scope!=='managed' && !manager && <Button destination="BET Scheduler" navigate={navigate}>Open BET Scheduler</Button>}>
      {(scope==='managed' || manager) && <p>Select an individual workspace to open its BET Scheduler.</p>}
      {['Manager', 'Admin'].includes(role) && <Select label="Weather scope" value={scope}
          options={[{ value: 'workspace', label: 'Current workspace' }, { value: 'managed', label: 'All managed areas' }]}
          onChange={reset} />}
    </Panel>
    {enabled('Stores') && <SnowWatch key={[workspace,scope,manager].join('/')} path={path}
      {...{scope,manager,onExpired}} />}
    <Panel title="Team forecast" subtitle="These filters apply to team weather only.">
      {filters.coverage === 'dashboard' && <p>Dashboard coverage includes all active Brand Enhancement and Other teams. Reset weather filters to return to standard coverage.</p>}
      <div className="filterbar">
        {locations.map(filterChoice)}
        <label className="select-control">From <input aria-label="Weather from date" type="date" value={filters.start ?? ''}
          onChange={e => set('start', e.target.value)} /></label>
        <label className="select-control">Through <input aria-label="Weather through date" type="date" value={filters.end ?? ''}
          onChange={e => set('end', e.target.value)} /></label>
        <Button onClick={() => reset(scope)}>Reset weather filters</Button>
      </div>
      <details className="extra-tools weather-options">
        <summary>Forecast filters and sorting · {[...conditions.map(key=>filters[key]), filters.sort, filters.direction].filter(Boolean).join(' · ')}</summary>
        <div className="filterbar">
        {conditions.map(filterChoice)}
        <Select label="Sort by" value={filters.sort} options={data?.sorts ?? [filters.sort]} onChange={value => set('sort', value)} />
        <Select label="Sort direction" value={filters.direction} options={data?.directions ?? [filters.direction]} onChange={value => set('direction', value)} />
        </div>
      </details>
      <div className="filterbar" aria-label="Weather severity filters">
        {Object.keys(bands).map(value => <label className="checkbox-row" key={value}>
          <input type="checkbox" checked={severity.includes(value)} onChange={e => {
            setFilters(previous => nextFilters(previous, 'severity'))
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
      <div className="stats-grid compact-summary">
        {Object.entries(bands).map(([value, [tone, label]]) => <Stat key={value} label={label}
          value={data.rows.length ? data.totals[value] ?? 0 : '—'} icon={tone === 'red' ? CloudLightning : Wind} tone={tone} />)}
      </div>
      {data.risk.worst && <Panel action={<ToolAction name="risk"/>} className="weather-risk" title={'Areas checked · ' + data.risk.areas} subtitle="Distinct area owners and cities in the filtered forecast">
        {!!data.risk.expired && <p role="status">{data.risk.expired} forecast records are past their date or undated.
          <Button onClick={() => { setFilters(v => nextFilters({ ...v, end: '' }, 'start', data.risk.today)); setPage(1) }}>Show current and upcoming dates</Button>
        </p>}
        {[[data.risk.worst, 'Highest risk area'], [data.risk.upcoming, 'Next high-risk day'],
          [data.risk.first?.Date < data.risk.today && data.risk.first, 'First high-risk day in selection (past)']]
          .map(([row, title]) => row && <div className="filterbar" key={title}>
            <strong>{title}</strong><span className={'badge ' + bands[row.Severity][0]}>{row.Severity}</span>
            <Button onClick={() => focus(row)}>{row.Date} · {row.City} · {row['Area / Team']} · {row['Owner / Managed User']}</Button>
          </div>)}
      </Panel>}
      {data.rows.length ? <Panel action={<ToolAction name="daily"/>} title="Highest risk by day" subtitle="Open-Meteo daily forecast · Temperatures in °F">
        {!data.risk.daily?.length && <p role="status">No dated forecast is available for the calendar. See the detailed results below.</p>}
        <div className="weather-cards">{[...(data.risk.daily||[])]
          .sort((a,b) => dateLabel(data.rows[a].Date).localeCompare(dateLabel(data.rows[b].Date))).map(index => {
          const row = data.rows[index]
          const date = dateLabel(row.Date)
          const Icon = conditionIcon(row.Forecast)
          const [tone, label] = bands[row.Severity]
          return <button className="stat clickable" type="button" key={date} onClick={() => focus(row)}>
            <div className="stat-top"><span className={'stat-icon ' + tone}><Icon size={21} /></span><b>{row.Day}</b></div>
            <span className="stat-label">{date} · {[row.City,row.State].filter(Boolean).join(', ')}{date < data.risk.today ? ' · Past' : ''}</span>
            <strong>{row['High Temp'] ?? '—'}°</strong>
            <small>{label} · {row['Rain Chance %'] ?? '—'}% rain · Low {row['Low Temp'] ?? '—'}°</small>
            {row['Weather Alert'] && <small>{row['Weather Alert']}</small>}
            <small>{row.Forecast} · Gusts {row['Max Wind Gust'] ?? '—'} mph</small>
          </button>
        })}</div>
      </Panel> : <NoForecast data={data} severity={severity}/> }
      {!!data.rows.length && <Panel title={hourly ? 'Hourly forecast' : 'Forecast details'} action={<ToolAction name={hourly ? 'hourly' : 'details'}/>}>
        <div className="download-row">
          {['xlsx', 'csv'].map(format => <a key={format} className="button"
            href={'/api/' + path + '?' + new URLSearchParams({ ...base, format })}>
            <Download size={16} /> {format === 'xlsx' ? 'Daily forecast Excel' : 'Daily forecast CSV'}
          </a>)}
        </div>
        {hourly && !data.hourly.length ? <p role="status">Hourly details unavailable. Daily downloads are still available.</p>
          : hourly ? <Grid rows={data.hourly.slice((page - 1) * 25, page * 25)}
          columns={{ Hour: 'Eastern time', Forecast: 'Conditions', 'Rain Chance %': 'Rain chance %', 'Rain/Snow Total': 'Precipitation (in)' }} />
          : <Grid rows={data.rows.slice((page - 1) * 25, page * 25).map(row => ({
            ...row, Date: dateLabel(row.Date), Severity: <span className={'badge ' + (bands[row.Severity]?.[0] ?? 'gray')}>{row.Severity}</span>,
          }))} columns={dayColumns} />}
        <div className="pagination"><span>Page {page}</span><div>
          <Button disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
          <Button disabled={page * 25 >= (hourly ? data.hourly.length : data.rows.length)} onClick={() => setPage(page + 1)}>Next</Button>
        </div></div>
      </Panel>}
    </>}
  </ToolPage>
}
