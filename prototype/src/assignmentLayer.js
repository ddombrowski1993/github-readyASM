// Build the palette from the entire layer before applying search or selection.
// The PMT editor can save both an employee and a backing team for one store.
const colors = ['#2563eb','#007d57','#9b46d5','#bd4c06','#078392','#b12667','#386514','#845121',
  '#db2828','#46529b','#ab7900','#008f89','#80224d','#5c6605','#0073aa','#624392']

export function shade(index) {
  if (colors[index]) return colors[index]
  const hue = (index * 137.508) % 360
  const channel = offset => {
    const k = (offset + hue / 30) % 12
    const v = .39 - .31 * Math.max(-1, Math.min(k - 3, 9 - k, 1))
    return Math.round(255 * v).toString(16).padStart(2, '0')
  }
  return '#' + channel(0) + channel(8) + channel(4)
}

export function assignmentLayer(data, service, type) {
  const bet = service === 'bet'
  const field = bet ? 'bet_team_id' : service + '_id'
  const key = id => id == null ? '' : (bet ? 'team:' : '') + id
  const owner = row => key(row[field])
  const labels = new Map()
  const teams = new Map()
  for (const row of data.stores) {
    if (owner(row)) labels.set(owner(row), row[bet ? 'bet_team' : service])
    const team = row[service + '_team_id']
    if (!bet && team != null && owner(row)) {
      if (!teams.has(team)) teams.set(team, new Set())
      teams.get(team).add(owner(row))
    }
  }
  const layer = data.areas.filter(area => area.area_type === type).map(area => {
    let value = key(bet ? area.team_id : area.employee_id)
    if (value) labels.set(value, bet ? area.team_name : area.employee_name)
    // Use an unambiguous paired assignment for team-only outlines, never a name match.
    const paired = teams.get(area.team_id)
    if (!value && paired?.size === 1) value = [...paired][0]
    return {...area, owner: value}
  })
  const palette = new Map([...labels.keys()].sort((a,b) => a.localeCompare(b,'en',{numeric:true}))
    .map((id,index) => [id,shade(index)]))
  const technicianColor = id => palette.get(String(id)) || '#000000'
  const technicians = [...labels].map(([value,name]) => ({
    value, label: (name || 'Unknown #' + value) + (bet ? ' (team)' : ''), color: technicianColor(value)
  })).sort((a,b) => a.label.localeCompare(b.label))
  const areas = layer.map(area => area.owner ? {...area,color:technicianColor(area.owner)} : area)
  const color = row => row.eligible ? technicianColor(owner(row)) : '#717780'
  return {technicians, areas, owner, color, technicianColor}
}
