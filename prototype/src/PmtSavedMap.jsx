import React, { useMemo, useState } from 'react'
import GeographicMap, { located } from './GeographicMap'
import { Button } from './ui'

import { savedRouteLayer } from './savedRouteLayer'

export default function PmtSavedMap({ title, rows, scope = rows, fitKey, badges, selected, onStore, viewRef }) {
  const [connect, setConnect] = useState(false)
  const { routes, routeColors, stores, months, missing, legend, byMonth } = useMemo(
    () => savedRouteLayer(rows, scope, connect, located), [rows, scope, connect])
  if (!rows.length) return <p>No saved stops match the selected dates and technician.</p>
  return <>
    {months.size > 1 && <label className="checkbox-row"><input type="checkbox" checked={connect}
      onChange={event => setConnect(event.target.checked)} />Connect consecutive months for each technician</label>}
    <p className="thresholds">{stores.length} of {rows.length} stops located. Numbers show monthly order.
      Dashed lines show sequence only, not driving directions. Missing locations interrupt the line.</p>
    {!!missing.length && <details><summary>Missing locations · {missing.length}</summary>
      <ul>{rows.filter(row=>!located(row)).map((row,index)=>{
        const label = 'Store '+row.store_number+' · '+row.schedule_date.slice(0,10)+' · Stop '+row.sequence_number
        const reason = row.latitude == null && row.longitude == null ? 'No coordinates'
          : row.latitude == null ? 'Missing latitude' : row.longitude == null ? 'Missing longitude' : 'Invalid coordinates'
        return <li key={row.schedule_item_id ?? index}>
          {onStore ? <Button aria-pressed={selected?.includes(row.schedule_item_id)}
            onClick={()=>onStore(row.schedule_item_id)}>{label}</Button> : label} · {row.technician} · {reason}
        </li>
      })}</ul>
    </details>}
    {!!stores.length && <div className="map-legend" role="group" aria-label="Saved route colors">
      <strong>{byMonth ? 'Month' : 'Technician'}</strong>
      {legend.map(item => <span className="checkbox-row" key={item.key}><i style={{background:item.color}} />{item.label}</span>)}
    </div>}
    {!!stores.length && <GeographicMap viewRef={viewRef} warehouses title={title} stores={stores} routes={routes} fitKey={fitKey}
      selected={selected} onStore={onStore} selectOnMarker={!!onStore} stopPopup={!!onStore}
      numberFor={row => badges ? badges[row.store_progress || row.progress] + (row.stop ?? '') : row.stop} routeColors={routeColors} colorFor={row => row.color}
      describe={row => [row.technician, row.schedule_date.slice(0, 10), 'Stop ' + row.stop, row.status,
        row.store_progress && 'Whole store · '+row.store_progress,
        row.other_work?'Visit · '+row.progress:row.progress, row.progress && (row.reason || (row.closed + '/' + row.eligible + ' complete')),
        row.prior_technician && 'Before reassignment · '+row.prior_technician,
        row.progress && 'Current owner · '+(row.assigned_technician||'Unknown'),
        ...(row.periods || []).map(p=>p.month+' · '+p.progress+' · '+p.open+' open'),
        ...(row.other_work || []).map(o=>'Other work · '+(o.release||'Unknown release')+' · '+o.wo+' · '+o.equipment+' · '+o.status),
        row.receiving_visit && 'Receiving visit · '+row.receiving_visit.technician+' · Run #'+row.receiving_visit.run,
        ...(row.actions || []),row.next_visit && 'Next visit · '+row.next_visit.date+' · Run #'+row.next_visit.run,
        ...(row.outstanding || []).map(order => order.wo + ' · ' + order.equipment), row.address, row.city].filter(Boolean)} />}
  </>
}
