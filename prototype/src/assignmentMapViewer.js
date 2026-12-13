// Embedded in a standalone download via Vite's raw import.
(() => {
  const { stores, areas, bases, title } = JSON.parse(document.getElementById('records').textContent)
  const map = L.map('map', { minZoom: 3, maxZoom: 19 }).setView([39.8, -84.9], 5)
  const search = document.getElementById('search')
  const legend = document.getElementById('legend')
  const pins = L.featureGroup().addTo(map)
  const context = L.featureGroup().addTo(map)
  const color = value => /^#[a-f0-9]{6}$/i.test(value) ? value : '#2563eb'
  const text = (value, tag = 'span') => {
    const element = document.createElement(tag)
    element.textContent = value
    return element
  }
  document.title = title
  document.querySelector('h1').textContent = title
  const failures = new Set()
  const offline = document.getElementById('offline')
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>',
    maxZoom: 19, noWrap: true,
  }).on('tileerror', ({ tile }) => {
    if (!tile?.isConnected) return
    failures.add(tile)
    offline.textContent = 'Some street tiles are unavailable. Markers remain interactive.'
  }).on('tileunload tileload', ({ tile }) => {
    if (failures.delete(tile) && !failures.size) offline.textContent = ''
  }).addTo(map)
  for (const area of areas) {
    try {
      L.geoJSON(area.geometry, { style: { color: color(area.color), fillOpacity: .13, weight: 2 } })
        .bindTooltip(text(area.name)).addTo(context)
    } catch {
      document.getElementById('offline').textContent = 'A saved territory has invalid geometry.'
    }
  }
  function popup(row) {
    const node = document.createElement('div')
    node.append(text(row.name, 'strong'))
    for (const line of row.lines) node.append(text(line, 'div'))
    return node
  }
  for (const base of bases) {
    L.marker(base.point, { icon: L.divIcon({ html: '⌂', iconSize: [23, 23], iconAnchor: [-9, 30] }), title: base.name })
      .bindPopup(popup(base)).addTo(context)
  }
  function draw() {
    pins.clearLayers()
    legend.replaceChildren()
    const labels = new Map()
    const term = search.value.trim().toLowerCase()
    let count = 0
    for (const store of stores) {
      if (![store.name, ...store.lines].join(' ').toLowerCase().includes(term)) continue
      count++
      const entry = labels.get(store.label) || { total: 0, color: color(store.color) }
      entry.total++
      labels.set(store.label, entry)
      if (store.halo) L.circleMarker(store.point, {radius:store.selected ? 14 : 11, color:color(store.halo),
        interactive:false, weight:3, fill:false}).addTo(pins)
      L.circleMarker(store.point, { radius: store.selected ? 9 : 6, color: store.selected ? '#101828' : '#fff',
        weight: 2, fillOpacity: .95, fillColor: entry.color })
        .bindTooltip(text(store.name + ' · ' + store.label)).bindPopup(popup(store)).addTo(pins)
    }
    for (const [name, entry] of labels) {
      const item = text(name + ' · ' + entry.total, 'div')
      item.style.borderColor = entry.color
      legend.append(item)
    }
    document.getElementById('counts').textContent = count + (count === 1 ? ' store' : ' stores') +
      ' · ' + bases.length + (bases.length === 1 ? ' base' : ' bases')
    const bounds = pins.getBounds()
    if (!term) bounds.extend(context.getBounds())
    if (bounds.isValid()) map.fitBounds(bounds, { padding: [36, 36], maxZoom: 16 })
  }
  document.getElementById('reset').onclick = () => { search.value = ''; draw() }
  search.oninput = draw
  draw()
})()
