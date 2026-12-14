import {ToolAction} from './ToolExports'
import React, { useState } from 'react'
import { CloudLightning, CloudRain, CloudSun } from 'lucide-react'
import { Button, Panel, Select, Stat } from './ui'
import { Pending, useResource } from './live'

const alerts = [
  ['Severe Weather Watch', 'red', CloudLightning],
  ['High Rain Chance', 'orange', CloudRain],
  ['Medium Rain Chance', 'yellow', CloudRain],
  ['Small Rain Chance', 'blue', CloudSun],
]

export default function DashboardWeather({ workspace, role, onExpired, navigate }) {
  const [scope, setScope] = useState('workspace')
  const [request, setRequest] = useState(0)
  const path = 'workspaces/' + workspace + '/weather?' + new URLSearchParams({ view: 'alerts', scope, request })
  const { data, error } = useResource(request ? path : null, onExpired)
  const open = (selection = {}) => navigate('Weather', '', {
    filters: { coverage: 'dashboard', scope, start: data?.today || '', ...selection },
  })
  const incomplete = data && (data.failures || data.unavailable.length || data.covered < data.teams)
  return <Panel title="Brand Enhancement weather alerts" subtitle="Seven-day outlook for active Brand Enhancement and Other teams. Forecasts may be cached for up to an hour."
    action={<><ToolAction name="alerts" params={{scope}} disabled={!data}/><Button onClick={() => open()}>Open Weather</Button></>}>
    <div className="filterbar">
      {['Admin', 'Manager'].includes(role) && <Select label="Alert coverage" value={scope} onChange={setScope}
        options={[{ value: 'workspace', label: 'Current workspace' }, { value: 'managed', label: 'All managed areas' }]} />}
      <Button icon={CloudSun} variant="primary" onClick={() => setRequest(request + 1)}
        disabled={!!request && !data && !error}>{request ? 'Refresh weather alerts' : 'Check weather alerts'}</Button>
    </div>
    {!!request && !data && <Pending error={error} />}
    {data && <>
      {!!incomplete && <p role="alert">Coverage is incomplete. Forecasts are available for {data.covered} of {data.teams} teams.
        {data.unavailable.length > 0 && ' Unavailable workspaces · ' + data.unavailable.join(', ')}</p>}
      {data.expired > 0 && <p role="status">Outdated or undated forecasts were excluded.</p>}
      {data.missing_windows > 0 && <p role="status">Hourly rain windows are unavailable for some locations or dates.</p>}
      {!data.forecasts ? <p role="status">{data.teams ? 'No current forecast is available.' : 'No active weather teams available in this scope.'}</p> : <>
        <div className="stats">{alerts.map(([label, tone, icon]) =>
          <Stat key={label} label={label} icon={icon} tone={tone} value={data.totals[label] || 0}
            detail="Team forecast days" onClick={data.totals[label] ? () => open({ alert: label }) : undefined} />)}</div>
        {!data.count ? <p>No alerts in the available forecasts.</p> : <>
          <p>Showing {data.rows.length} of {data.count} affected team days, highest risk first. Select a location to see its forecast.</p>
          <div className="weather-alert-list">{data.rows.map((row, index) => {
            const date = row.Date.slice(0, 10)
            const area = row['Area / Team']
            const owner = row['Owner / Managed User']
            const tone = alerts.find(([name]) => name === row['Weather Alert'])?.[1] || 'gray'
            return <button key={index} onClick={() => open({ owner, area, city: row.City, state: row.State || '', start: date, end: date })}>
              <span className={'badge ' + tone}>{row['Weather Alert']}</span>
              <span><b>{row.City}</b><small>{area} · {owner}</small></span>
              <span>{date}<small>{row.Forecast} · {row['Max Wind Gust'] ?? '—'} mph gusts</small></span>
              <span>{row['Rain Chance %'] ?? '—'}% rain<small>{row['Rain Timeframes']}</small></span>
            </button>
          })}</div>
        </>}
      </>}
    </>}
  </Panel>
}
