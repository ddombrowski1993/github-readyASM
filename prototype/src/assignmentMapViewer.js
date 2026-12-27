// Embedded in a standalone download via Vite's raw import.
(() => {
  const { stores, areas, bases, title, path } = JSON.parse(document.getElementById('records').textContent)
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
  if (path?.length) {
    // Personal route downloads use the same stop colors and direction as the live map.
    const arrows = L.layerGroup().addTo(map)
    const legs = path.slice(1).map((end,i)=>{
      const shade = stores[i+1]?.label==='Completed'?'#087653':'#2563eb'
      L.polyline([path[i],end],{color:shade,weight:3,dashArray:'7 6'}).addTo(context)
      return {start:path[i],end,shade}
    })
    function directions() {
      arrows.clearLayers()
      for (const leg of legs) {
        const a=map.project(leg.start), b=map.project(leg.end)
        if (a.distanceTo(b)<58) continue
        const arrow=text('➤')
        Object.assign(arrow.style,{display:'block',textAlign:'center',font:'700 18px/20px sans-serif',
          color:leg.shade,textShadow:'0 1px 2px white',transform:'rotate('+Math.atan2(b.y-a.y,b.x-a.x)+'rad)'})
        L.marker(map.unproject(a.add(b).divideBy(2)),{interactive:false,keyboard:false,zIndexOffset:-500,
          icon:L.divIcon({className:'route-arrow',html:arrow,iconSize:[20,20]})}).addTo(arrows)
      }
    }
    directions()
    map.on('zoomend',directions)
    search.placeholder = 'Find a stop or address'
  }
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
  let offset = 0
  const adjust = value => {
    offset = Math.max(-6,Math.min(6,value))
    document.getElementById('smaller').disabled=offset<=-6
    document.getElementById('larger').disabled=offset>=6
    const size = Math.max(10, Math.min(26, 14 + Math.max(0,map.getZoom()-7) + offset))
    pins.eachLayer(marker=>{
      const pin=marker.getElement()?.firstChild
      if (pin) pin.style.width=pin.style.height=(path ? size+12 : size)+'px'
    })
  }
  map.on('zoomend',()=>adjust(offset))
  document.getElementById('smaller').onclick=()=>adjust(offset-2)
  document.getElementById('larger').onclick=()=>adjust(offset+2)
  document.getElementById('normal').onclick=()=>adjust(0)
  const overlap = document.getElementById('overlap')
  function draw() {
    pins.clearLayers()
    legend.replaceChildren()
    const labels = new Map()
    const groups = new Map()
    const list = overlap.querySelector('div')
    list.replaceChildren()
    const term = search.value.trim().toLowerCase()
    let count = 0
    for (const store of stores) {
      if (![store.name, ...store.lines].join(' ').toLowerCase().includes(term)) continue
      count++
      const key = JSON.stringify([store.label,store.color])
      const entry = labels.get(key) || { label:store.label,total:0,color:color(store.color) }
      entry.total++
      labels.set(key,entry)
      const pin=text('')
      pin.className='field-map-dot'
      pin.style.setProperty('--map-marker',entry.color)
      if (store.number) {
        pin.classList.add('route-number')
        pin.textContent=store.number
        pin.style.backgroundColor=pin.style.outlineColor=entry.color
      }
      if (store.selected) pin.classList.add('is-selected')
      if (store.target) pin.classList.add('target')
      if (store.diamond) pin.classList.add('diamond')
      if (store.code) {
        const badge=text(store.code)
        badge.className='type-code'
        pin.classList.add('with-types')
        pin.style.setProperty('--type-offset','16px')
        pin.append(badge)
      }
      if (store.halo) {
        pin.classList.add('has-completion-halo')
        pin.style.setProperty('--map-halo',color(store.halo))
      }
      const marker=L.marker(store.point,{title:store.name, alt:store.name,
        icon:L.divIcon({className:'field-map-marker',iconSize:[28,28],html:pin})})
        .bindTooltip(text(store.name + ' · ' + store.label)).bindPopup(popup(store)).addTo(pins)
      marker.getElement().style.display='grid'
      marker.getElement().style.placeItems='center'
      const location=store.point.join(',')
      if (!groups.has(location)) groups.set(location,[])
      groups.get(location).push({marker,store})
    }
    for (const group of groups.values()) {
      if (group.length<2) continue
      for (const {marker,store} of group) {
        const button=text(store.name+' · '+store.label,'button')
        button.onclick=()=>marker.openPopup()
        list.append(button)
      }
    }
    overlap.hidden=!list.childElementCount
    adjust(offset)
    if (stores.some(row=>row.code)) legend.append(text('R · Restaurant, T · Truck Stop, P · Turnpike'))
    if (stores.some(row=>row.target)) legend.append(text('Targets indicate unassigned or excluded stores.'))
    if (stores.some(row=>row.diamond)) legend.append(text('Diamonds indicate CODO stores.'))
    if (stores.some(row=>row.selected)) legend.append(text('Orange outlines indicate selected stores.'))
    for (const entry of labels.values()) {
      const name=entry.label
      const item = text(name + ' · ' + entry.total, 'div')
      item.style.borderColor = entry.color
      legend.append(item)
    }
    document.getElementById('counts').textContent = path ? count+' route markers' : count + (count === 1 ? ' store' : ' stores') +
      ' · ' + bases.length + (bases.length === 1 ? ' base' : ' bases')
    const bounds = pins.getBounds()
    if (!term) bounds.extend(context.getBounds())
    // Finish the fit before accepting size changes. An animated fit can
    // deliver zoomend after the first click and change the starting diameter.
    if (bounds.isValid()) map.fitBounds(bounds, { padding: [36, 36], maxZoom: 16, animate: false })
  }
  document.getElementById('reset').onclick = () => { search.value = ''; draw() }
  search.oninput = draw
  draw()
})()
