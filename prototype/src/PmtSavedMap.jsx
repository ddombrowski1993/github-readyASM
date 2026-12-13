import React, { useMemo, useState } from 'react'
import GeographicMap, { located, ROUTE_COLORS } from './GeographicMap'

export default function PmtSavedMap({ title, rows, fitKey }) {
  const [connect, setConnect] = useState(false)
  const { routes, stores, months, missing } = useMemo(() => {
    const groups = new Map(), months = new Set()
    for (const row of rows) {
      const month = row.schedule_date.slice(0, 7)
      months.add(month)
      const key = row.employee_id ?? 'unassigned'
      if (!groups.has(key)) groups.set(key, [])
      groups.get(key).push({ ...row, id: row.schedule_item_id, month, stop: row.stop_number ?? row.sequence_number })
    }
    const routes = [], stores = [], missing = []
    for (const group of groups.values()) {
      group.sort((a, b) => a.month.localeCompare(b.month) || a.stop - b.stop || a.schedule_date.localeCompare(b.schedule_date))
      let segment = [], previous = ''
      for (const row of group) {
        if (!located(row)) {
          missing.push(row.store_number)
          segment = []
          continue
        }
        if (!connect && previous !== row.month) segment = []
        if (!segment.length) routes.push(segment)
        stores.push({ ...row, segment: routes.length - 1 })
        segment.push([row.longitude, row.latitude])
        previous = row.month
      }
    }
    return { routes, stores, months, missing }
  }, [rows, connect])
  return <>
    {months.size > 1 && <label className="checkbox-row"><input type="checkbox" checked={connect}
      onChange={event => setConnect(event.target.checked)} />Connect consecutive months for each technician</label>}
    <p className="thresholds">{stores.length} of {rows.length} stops located. Numbers show monthly order.
      Dashed lines show sequence only, not driving directions. Missing locations interrupt the line.</p>
    {!!missing.length && <details><summary>Missing locations · {missing.length}</summary>{missing.join(', ')}</details>}
    {!!stores.length && <GeographicMap title={title} stores={stores} routes={routes} fitKey={fitKey}
      numberFor={row => row.stop} colorFor={row => ROUTE_COLORS[row.segment % ROUTE_COLORS.length]}
      describe={row => [row.technician, row.schedule_date.slice(0, 10), 'Stop ' + row.stop, row.status, row.address, row.city].filter(Boolean)} />}
  </>
}
