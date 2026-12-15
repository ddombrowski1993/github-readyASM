import { shade } from './assignmentLayer.js'

const owner = row => String(row.employee_id ?? 'unassigned')
const month = row => row.schedule_date.slice(0, 7)

// Allocate from the schedule before filtering history to a single month.
// Coordinate gaps and line visibility must never allocate a new swatch.
export function savedRouteLayer(rows, scope, connect, located) {
  const groups = new Map()
  const months = new Set()
  for (const row of rows) {
    months.add(month(row))
    const key = owner(row)
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push({ ...row, id: row.schedule_item_id, month: month(row),
      stop: row.stop_number ?? row.sequence_number })
  }
  const owners = new Map(scope.map(row => [owner(row), row.technician || 'Unassigned']))
  const counts = new Map()
  for (const name of owners.values()) counts.set(name,(counts.get(name) || 0) + 1)
  const dates = new Set(scope.filter(row => groups.has(owner(row))).map(month))
  const byMonth = groups.size === 1 && dates.size > 1
  const keys = byMonth ? [...dates].sort() : [...owners.keys()].sort((a,b) => a.localeCompare(b,'en',{numeric:true}))
  const colors = new Map(keys.map((key,index) => [key, shade(index)]))
  const legend = keys.filter(key => byMonth ? months.has(key) : groups.has(key)).map(key => {
    const name = owners.get(key)
    const duplicate = !byMonth && counts.get(name) > 1
    return { key, label: byMonth ? key : name + (duplicate ? ' #' + key : ''), color: colors.get(key) }
  })
  const routes = [], routeColors = [], stores = [], missing = []
  for (const group of groups.values()) {
    group.sort((a, b) => a.month.localeCompare(b.month) || a.stop - b.stop || a.schedule_date.localeCompare(b.schedule_date))
    let previous
    for (const row of group) {
      if (!located(row)) {
        missing.push(row.store_number)
        if (!row.contextOnly) previous = undefined
        continue
      }
      const color = colors.get(byMonth ? row.month : owner(row))
      stores.push({ ...row, color })
      if (row.contextOnly) continue
      if (previous && (connect || previous.month === row.month)) {
        routes.push([[previous.longitude, previous.latitude], [row.longitude, row.latitude]])
        routeColors.push(color)
      }
      previous = row
    }
  }
  return { routes, routeColors, stores, months, missing, legend, byMonth }
}
