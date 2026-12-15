import React, { useMemo, useState } from 'react'
import GeographicMap, { located } from './GeographicMap'

import { savedRouteLayer } from './savedRouteLayer'

export default function PmtSavedMap({ title, rows, scope = rows, fitKey, badges, selected, onStore }) {
  const [connect, setConnect] = useState(false)
  const { routes, routeColors, stores, months, missing, legend, byMonth } = useMemo(
    () => savedRouteLayer(rows, scope, connect, located), [rows, scope, connect])
  if (!rows.length) return <p>No saved stops match the selected dates and technician.</p>
  return <>
    {months.size > 1 && <label className="checkbox-row"><input type="checkbox" checked={connect}
      onChange={event => setConnect(event.target.checked)} />Connect consecutive months for each technician</label>}
    <p className="thresholds">{stores.length} of {rows.length} stops located. Numbers show monthly order.
      Dashed lines show sequence only, not driving directions. Missing locations interrupt the line.</p>
    {!!missing.length && <details><summary>Missing locations · {missing.length}</summary>{missing.join(', ')}</details>}
    {!!stores.length && <div className="map-legend" role="group" aria-label="Saved route colors">
      <strong>{byMonth ? 'Month' : 'Technician'}</strong>
      {legend.map(item => <span className="checkbox-row" key={item.key}><i style={{background:item.color}} />{item.label}</span>)}
    </div>}
    {!!stores.length && <GeographicMap warehouses title={title} stores={stores} routes={routes} fitKey={fitKey}
      selected={selected} onStore={onStore} selectOnMarker={!!onStore} stopPopup={!!onStore}
      numberFor={row => badges ? badges[row.progress] + (row.stop ?? '') : row.stop} routeColors={routeColors} colorFor={row => row.color}
      describe={row => [row.technician, row.schedule_date.slice(0, 10), 'Stop ' + row.stop, row.status,
        row.progress, row.progress && (row.reason || (row.closed + '/' + row.eligible + ' complete')),
        row.prior_technician && 'Before reassignment · '+row.prior_technician,
        row.progress && 'Current owner · '+(row.assigned_technician||'Unknown'),
        ...(row.periods || []).map(p=>p.month+' · '+p.progress+' · '+p.open+' open'),
        ...(row.actions || []),row.next_visit && 'Next visit · '+row.next_visit.date+' · Run #'+row.next_visit.run,
        ...(row.outstanding || []).map(order => order.wo + ' · ' + order.equipment), row.address, row.city].filter(Boolean)} />}
  </>
}
