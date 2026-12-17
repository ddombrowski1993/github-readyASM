// Build the palette from the entire layer before applying search or selection.
// The PMT editor can save both an employee and a backing team for one store.
const colors = ['#2563eb','#007d57','#9b46d5','#bd4c06','#078392','#b12667','#386514','#845121',
  '#db2828','#46529b','#ab7900','#008f89','#80224d','#5c6605','#0073aa','#624392']

const allocated = new Set([...colors, '#ffffff', '#000000', '#717780'])

function hueColor(index) {
  const hue = (index * 137.508) % 360
  const channel = offset => {
    const k = (offset + hue / 30) % 12
    const v = .39 - .31 * Math.max(-1, Math.min(k - 3, 9 - k, 1))
    return Math.round(255 * v).toString(16).padStart(2, '0')
  }
  return '#' + channel(0) + channel(8) + channel(4)
}

// Similar hues eventually round to identical RGB values. Keep every earlier
// swatch stable and vary brightness for collisions in large service layers.
export function shade(index) {
  if (!Number.isSafeInteger(index) || index < 0) return '#475569'
  while (colors.length <= index) {
    const base = hueColor(colors.length)
    let color = base
    for (let attempt = 1; allocated.has(color); attempt++) {
      // An odd stride traverses the full RGB space. The first step shifts
      // all channels by 32, keeping the usual fallback away from white.
      const rgb = (parseInt(base.slice(1), 16) + attempt * 0x202021) & 0xffffff
      color = '#' + rgb.toString(16).padStart(6, '0')
    }
    allocated.add(color)
    colors.push(color)
  }
  return colors[index]
}

export function assignmentLayer(data, service, type, live) {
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
  // Scenario boundaries represent live assignments. Retain their real team
  // links and swatches even after all of a technician's stores move elsewhere.
  const reference = live && assignmentLayer(live,service,type)
  const palette = new Map(reference?.technicians.map(t=>[t.value,t.color]))
  if (bet && !reference) {
    for (const [id,color] of Object.entries(data.betColors || {})) palette.set(key(id),color)
  }
  const reserved = new Set([...palette.values(),...(reference?.areas.map(area=>area.color) || [])])
  let candidate = palette.size
  for (const id of [...labels.keys()].sort((a,b) => a.localeCompare(b,'en',{numeric:true}))) {
    if (palette.has(id)) continue
    while (reserved.has(shade(candidate))) candidate++
    palette.set(id,shade(candidate++))
  }
  const technicianColor = id => palette.get(String(id)) || '#000000'
  const frequencies = new Map()
  for (const name of labels.values()) frequencies.set(name,(frequencies.get(name)||0)+1)
  const existing = new Map(reference?.technicians.map(t=>[t.value,t]))
  const technicians = [...palette.keys()].map(value => {
    const name = labels.get(value)
    return existing.get(value) || {
      value, label: (name || 'Unknown') + (bet ? ' (team)' : '') +
        (!name || frequencies.get(name)>1 ? ' #'+value.replace('team:','') : ''), color: technicianColor(value)
    }
  }).sort((a,b) => a.label.localeCompare(b.label))
  // An outline may outlive its owner, or have a team with no mapped stores.
  // Give these boundaries distinct colors without inventing personnel.
  const used = new Set([...palette.values(),'#ffffff','#000000','#717780'])
  const outlines = new Map()
  let next = palette.size
  for (const area of layer.filter(item=>!item.owner).sort((a,b)=>a.id-b.id)) {
    let color = String(area.color||'').toLowerCase()
    if (!/^#[0-9a-f]{6}$/.test(color) || used.has(color)) {
      do { color=shade(next++) } while (used.has(color))
    }
    used.add(color)
    outlines.set(area.id,color)
  }
  const areas = reference?.areas || layer.map(area => ({...area,color:area.display_color ||
    (area.owner ? technicianColor(area.owner) : outlines.get(area.id))}))
  const color = row => row.eligible ? technicianColor(owner(row)) : '#717780'
  return {technicians, areas, owner, color, technicianColor}
}
