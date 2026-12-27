import {Hint} from "./ContextHelp"
import { PreferenceOwner, preference, remember } from './preferences'
import React, { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import WarehouseLayer from './WarehouseLayer'
import { LocateFixed, Maximize2, Minimize2, Minus, Pencil, Plus, RotateCcw, X } from 'lucide-react'
import { Button } from './ui'
import 'leaflet/dist/leaflet.css'
import './mapPins.css'

const STREET_TILES = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
function isolateExitButton(button) {
  if (button) L.DomEvent.disableClickPropagation(button)
}
export const ROUTE_COLORS = ['#058260', '#2563eb', '#b54d14', '#8b5cf6']
const FALLBACK_VIEW = [39.8, -84.9]
// Leaflet 1.9 can redraw synchronously on resize while a previous frame is
// queued. Cancel that frame before the renderer forgets its handle on redraw.
const MapCanvas = L.Canvas.extend({
  _redraw() {
    L.Util.cancelAnimFrame(this._redrawRequest)
    if (this._ctx) L.Canvas.prototype._redraw.call(this)
  },
})
const attributes = '<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap contributors</a>'
export const located = row => Number.isFinite(row.latitude) && Number.isFinite(row.longitude) &&
  Math.abs(row.latitude) <= 90 && Math.abs(row.longitude) <= 180

function insidePolygon([x, y], polygon) {
  let inside = false
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const [xi, yi] = polygon[i]
    const [xj, yj] = polygon[j]
    if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) inside = !inside
  }
  return inside
}

function markerPopup(row, describe, onStore, selected) {
  const body = document.createElement('div')
  const title = document.createElement('strong')
  title.textContent = row.markerLabel || 'Store ' + row.store_number
  body.append(title)
  for (const line of describe(row)) {
    if (!line) continue
    const detail = document.createElement('div')
    detail.textContent = line
    body.append(detail)
  }
  if (onStore) {
    const action = document.createElement('button')
    action.type = 'button'
    action.className = 'button'
    action.textContent = selected ? 'Remove from selection' : 'Add to selection'
    action.addEventListener('click', () => onStore(row.id))
    body.append(action)
  }
  return body
}

function validColor(value) {
  return /^#[0-9a-f]{6}$/i.test(value || '') ? value : '#0aa977'
}

export default function GeographicMap({
  warehouses = false, areaFitLabel = 'Fit territories', legend, stores, targetFor, areas = [], routes = [], routeColors, describe, colorFor = () => '#2563eb', haloFor, codeFor, title,
  onSelection, autoSelect = false, onStartSelection, selectionHeader, selected = [], selectionCount, selectionAction, children, fitKey, viewRef, onStore, onGeometry, geometrySeed, selectOnMarker = false, stopPopup = false, showMarkers = true,
  onLine, numberFor, focusPoint, bubbles, onBubble, bases = [], fitBases = false, clusterStores = false, focusStores = false, clickTolerance,
}) {
  const validBases = bases.filter(located)
  // Refit once when asynchronously loaded homes arrive or their filter changes.
  const boundsKey = fitBases ? JSON.stringify([fitKey, validBases.map(b=>[b.latitude,b.longitude])]) : fitKey
  const account = React.useContext(PreferenceOwner)
  const [offset, setOffset] = useState(() => {
    const value = preference(account, 'markerOffset')
    return Number.isInteger(value) && Math.abs(value) <= 6 ? value : 0
  })
  const [precision, setPrecision] = useState(true)
  const [light, setLight] = useState(false)
  const [hideLegend,setHideLegend] = useState(false)
  function resize(value) {
    setOffset(value)
    remember(account, 'markerOffset', value)
  }
  const container = useRef(null)
  const mapRef = useRef(null)
  // Selection redraws the markers, so keep a tapped stop's details on the map itself.
  const detail = useRef(null)
  function chooseMarker(row) {
    onStore(row.id)
    if (!stopPopup) return
    const popup = L.popup({offset:[0,-10], maxWidth:230})
      .setLatLng([row.latitude,row.longitude])
      .setContent(markerPopup(row,describe,null,true))
      .openOn(mapRef.current)
    detail.current = {popup, id:row.id}
    popup.once('remove', () => {
      if (detail.current?.popup === popup) detail.current = null
    })
  }
  useEffect(() => {
    if (!detail.current) return
    const {popup,id} = detail.current
    const row = stores.find(item => item.id === id)
    if (!stopPopup || !showMarkers || !row || !located(row) || !selected.includes(id)) {
      popup.remove()
      return
    }
    // Refresh the proposed position after a pick or reorder without moving the view.
    popup.options.autoPan = false
    popup.setContent(markerPopup(row,describe,null,true))
  }, [stores, selected, describe, stopPopup, showMarkers])
  const tiles = useRef(null)
  const groups = useRef(null)
  const wrapper = useRef(null)
  const home = useRef(null)
  const activeFit = useRef(fitKey)
  const [tileError, setTileError] = useState(false)
  const [full, setFull] = useState(false)
  useEffect(()=>{
    if(!light)return
    // On short screens the street switch can be a whole toolbar above the map.
    const map=container.current
    const top=map.getBoundingClientRect().top
    if(top<52 || top+120>window.innerHeight)map.scrollIntoView({block:'center'})
  },[light])
  useEffect(()=>{
    const sync=()=>setFull(document.fullscreenElement===wrapper.current)
    document.addEventListener('fullscreenchange',sync)
    return ()=>document.removeEventListener('fullscreenchange',sync)
  },[])
  useEffect(()=>{
    if((!full && !light) || document.fullscreenElement)return
    const escape=event=>{
      if(event.key!=='Escape' || event.defaultPrevented)return
      if(full)setFull(false)
      else if(wrapper.current?.contains(event.target))setLight(false)
    }
    document.addEventListener('keydown',escape)
    return ()=>document.removeEventListener('keydown',escape)
  },[full,light])
  const [vertices, setVertices] = useState(null)
  const [shape, setShape] = useState('polygon')
  const pair = shape !== 'polygon'
  const drawing = vertices !== null
  const circle = shape === 'circle'
  const readyPair = pair && vertices?.length === 2
  const center = readyPair && circle ? L.latLng(vertices[0][1], vertices[0][0]) : null
  const radius = center ? center.distanceTo([vertices[1][1], vertices[1][0]]) : null
  const validPair = readyPair && (circle ? radius > 0 :
    vertices[0][0] !== vertices[1][0] && vertices[0][1] !== vertices[1][1])
  const selectionPanel = useRef(null)
  function drawnSelection() {
    if (!onSelection || !drawing || (pair ? !validPair : vertices.length < 3)) return null
    if (circle) return [stores.filter(row => located(row) &&
      center.distanceTo([row.latitude, row.longitude]) <= radius).map(row => row.id), [vertices[0]], radius]
    if (pair) {
      const [[x1,y1],[x2,y2]] = vertices
      const bounds = L.latLngBounds([y1,x1],[y2,x2])
      return [stores.filter(row => located(row) && bounds.contains([row.latitude,row.longitude])).map(row => row.id),
        [[x1,y1],[x1,y2],[x2,y2],[x2,y1]]]
    }
    return [stores.filter(row => located(row) && insidePolygon([row.longitude,row.latitude], vertices)).map(row => row.id), vertices]
  }
  const outline = drawnSelection()
  const live = autoSelect && drawing
  const count = live ? outline?.[0].length ?? 0 : selectionCount
  const previous = useRef(null)
  // The assignment editor owns the selection. Team drawings use the live
  // outline directly until review, so a cancelled redraw preserves the draft.
  React.useLayoutEffect(()=>{
    if (!live || !previous.current) return
    const draft = previous.current
    if (draft.fitKey !== fitKey || (draft.vertices === vertices && selected !== draft.ids)) {
      setVertices(null)
      return
    }
    if (draft.vertices === vertices) return
    draft.vertices = vertices
    draft.ids = outline?.[0] ?? []
    onSelection(draft.ids)
  }, [live, vertices, selected, fitKey, onSelection, outline])
  function finishSelection() {
    if (!outline) return
    onSelection(...outline)
    setVertices(null)
  }
  function startShape(kind) {
    previous.current = autoSelect && !onStartSelection ? {selected,fitKey} : null
    onStartSelection?.()
    setShape(kind)
    setVertices([])
  }
  const [zoom, setZoom] = useState(5)
  const diameter = drawing && precision ? 8 : Math.max(10, Math.min(26, 14 + Math.max(0, zoom - 7) + offset))
  const overlaps = React.useMemo(() => {
    const positions = new Map()
    for (const row of stores.filter(located)) {
      const key = [row.latitude,row.longitude].join(',')
      if (!positions.has(key)) positions.set(key, [])
      positions.get(key).push(row)
    }
    return [...positions.values()].filter(group => group.length > 1)
  }, [stores])
  const lineActive = !!onLine && vertices !== null

  useEffect(() => {
    const map = L.map(container.current, {
      minZoom: 3, maxZoom: 19, zoomControl: false, renderer: L.Browser.canvas ? new MapCanvas() : undefined,
      scrollWheelZoom: true, worldCopyJump: true, zoomAnimation: false,
    }).setView(FALLBACK_VIEW, 5)
    mapRef.current = map
    groups.current = {
      areas: L.featureGroup().addTo(map), routes: L.layerGroup().addTo(map),
      markers: L.layerGroup().addTo(map), drawing: L.layerGroup().addTo(map),
    }
    const tileLayer = L.tileLayer(STREET_TILES, { attribution: attributes, maxZoom: 19, noWrap: true, referrerPolicy: 'origin' })
    tiles.current = tileLayer
    const failures = new Set()
    function unavailable({ tile }) {
      if (!tile?.isConnected) return
      failures.add(tile)
      if (failures.size === 1) setTileError(true)
    }
    function clearFailure({ tile }) {
      if (failures.delete(tile) && !failures.size) setTileError(false)
    }
    tileLayer.on('tileerror', unavailable).on('tileunload tileload', clearFailure).addTo(map)
    const observer = new ResizeObserver(() => map.invalidateSize({ pan: false }))
    observer.observe(container.current)
    return () => {
      observer.disconnect()
      tileLayer.off('tileerror', unavailable).off('tileunload tileload', clearFailure)
      tiles.current = null
      map.remove()
      mapRef.current = null
      groups.current = null
    }
  }, [])

  useEffect(() => {
    const map = mapRef.current
    if (!map) return
    const update = () => setZoom(map.getZoom())
    update()
    map.on('zoomend', update)
    return () => { map.off('zoomend', update) }
  }, [])

  function fit(bounds) {
    if (bounds?.isValid()) mapRef.current?.fitBounds(bounds, { padding: bubbles ? [70, 56] : [32, 32], maxZoom: 16 })
  }

  function storeBounds() {
    return L.latLngBounds(stores.filter(located).map(row => [row.latitude, row.longitude]))
  }

  useEffect(() => {
    const map = mapRef.current
    const layers = groups.current
    if (!map || !layers) return
    layers.areas.clearLayers()
    layers.routes.clearLayers()
    layers.markers.clearLayers()
    for (const area of areas) {
      try {
        const style = { color: validColor(area.color), weight: 2, fillOpacity: area.fillOpacity ?? .13 }
        const boundary = ['Polygon', 'MultiPolygon'].includes(area.geometry?.type)
          ? L.geoJSON(area.geometry, { style })
          : area.center && area.radius ? L.circle(area.center, { ...style, radius: area.radius }) : null
        if (!boundary) continue
        const label = document.createElement('span')
        label.textContent = area.area_name
        boundary.bindTooltip(label).addTo(layers.areas)
        if (area.popup) {
          const popup = document.createElement('span')
          popup.textContent = area.popup
          boundary.bindPopup(popup)
        }
        if (area.show_label && area.center) {
          const caption = document.createElement('span')
          caption.textContent = area.area_name
          L.tooltip({ permanent: true, direction: 'center' }).setLatLng(area.center).setContent(caption).addTo(layers.areas)
        }
      } catch {
        // Keep the remaining map usable when an old territory contains invalid geometry.
      }
    }
    routes.forEach((route, index) => {
      if (route.length < 2) return
      const line = route.map(([longitude, latitude]) => [latitude, longitude])
      if (line.some(([lat,lon])=>!located({latitude:lat,longitude:lon}))) return
      const color = routeColors?.[index] || ROUTE_COLORS[index % ROUTE_COLORS.length]
      L.polyline(line, { color, weight: 3, opacity: .85, dashArray: '7 6', interactive: false }).addTo(layers.routes)
      if (!routeColors || line.length !== 2) return
      const [start,end] = line.map(point=>map.project(point,zoom))
      if (start.distanceTo(end) < 58) return
      const center = map.unproject(start.add(end).divideBy(2),zoom)
      const arrow = document.createElement('span')
      arrow.textContent = '➤'
      arrow.style.color = color
      arrow.style.transform = 'rotate('+Math.atan2(end.y-start.y,end.x-start.x)+'rad)'
      L.marker(center, {interactive:false, keyboard:false, zIndexOffset:-500,
        icon:L.divIcon({className:'route-arrow',html:arrow,iconSize:[20,20]})}).addTo(layers.routes)
    })
    for (const base of bases.filter(located)) {
      const pin = document.createElement('span')
      pin.className = 'field-map-base'
      pin.textContent = '⌂'
      const details = document.createElement('span')
      details.textContent = [base.name, 'Start / home base', base.address, base.city, base.state].filter(Boolean).join(' · ')
      L.marker([base.latitude, base.longitude], { title: base.name + ' start / home base',
        icon: L.divIcon({ className: 'field-map-marker', html: pin, iconSize: [24, 24], iconAnchor: [-9, 30] }) })
        .bindPopup(details).addTo(layers.markers)
    }
    const selectedIds = new Set(live ? outline?.[0] : selected)
    if (bubbles && !drawing) {
      for (const group of bubbles) {
        const count = group.ids.filter(id => selectedIds.has(id)).length
        const title = group.name + ' · ' + count + ' of ' + group.ids.length + ' selected'
        const badge = document.createElement('span')
        badge.className = 'metro-badge' + (count === group.ids.length ? ' picked' : count ? ' partial' : '')
        const label = document.createElement('b')
        label.textContent = group.name
        badge.append(String(count && count < group.ids.length ? count + '/' + group.ids.length : group.ids.length), label)
        L.marker(group.center, {title, alt:title, icon:L.divIcon({
          className:'field-map-marker', html:badge, iconSize:[52,52]
        })}).on('click', () => onBubble(group.ids)).addTo(layers.markers)
      }
    }
    let points = showMarkers && (!bubbles || drawing) ? stores.filter(located) : []
    if (clusterStores && zoom < (points.length >= 500 ? 16 : 8)) {
      const buckets = new Map()
      const numbered = []
      for (const row of points) {
        if (numberFor?.(row)) { numbered.push(row); continue }
        const { x, y } = map.project([row.latitude, row.longitude], zoom)
        const key = Math.floor(x / 48) + ',' + Math.floor(y / 48)
        if (!buckets.has(key)) buckets.set(key, [])
        buckets.get(key).push(row)
      }
      points = numbered
      for (const rows of buckets.values()) {
        if (rows.length === 1) { points.push(rows[0]); continue }
        const bounds = L.latLngBounds(rows.map(row => [row.latitude, row.longitude]))
        const dot = document.createElement('span')
        const chosen = rows.reduce((n, row) => n + Number(selectedIds.has(row.id)), 0)
        dot.className = 'field-map-dot route-number store-cluster' + (chosen ? ' is-selected' : '')
        dot.textContent = String(rows.length)
        const color = colorFor(rows[0])
        dot.style.setProperty('--map-marker', rows.every(row => colorFor(row) === color) ? validColor(color) : '#101828')
        const title = 'Zoom to ' + rows.length + ' stores' + (chosen ? ' · ' + chosen + ' selected' : '')
        L.marker(bounds.getCenter(), { title, alt: title,
          icon: L.divIcon({ className: 'field-map-marker', html: dot, iconSize: [28, 28] }) })
          .on('click', () => {
            const target = map.getBoundsZoom(bounds, false, L.point(64, 64))
            map.setView(bounds.getCenter(), Math.min(16, Math.max(map.getZoom() + 1, target)))
          }).addTo(layers.markers)
      }
    }
    for (const row of points) {
      const highlighted = selectedIds.has(row.id)
      const button = document.createElement('span')
      button.className = 'field-map-dot' + (highlighted ? ' is-selected' : '')
      const stop = numberFor?.(row)
      if (stop) {
        button.classList.add('route-number')
        button.textContent = String(stop)
        if (routeColors) {
          button.style.backgroundColor = validColor(colorFor(row))
          if (!highlighted) button.style.outlineColor = button.style.backgroundColor
        }
      }
      if (!stop && targetFor?.(row)) button.classList.add('target')
      if (!stop && row.service_type === 'CODO') button.classList.add('diamond')
      const size = stop ? Math.min(34, Math.max(24, diameter + 9)) : diameter
      button.style.width = button.style.height = size + 'px'
      button.style.setProperty('--map-marker', validColor(colorFor(row)))
      const code = codeFor?.(row)
      if (code) {
        button.classList.add('with-types')
        button.style.setProperty('--type-offset', size+'px')
        const badge = document.createElement('span')
        badge.className = 'type-code'
        badge.textContent = code
        button.append(badge)
      }
      const halo = haloFor?.(row)
      if (halo) {
        button.classList.add('has-completion-halo')
        button.style.setProperty('--map-halo', validColor(halo))
      }
      const marker = L.marker([row.latitude, row.longitude], {
        icon: L.divIcon({ className: 'field-map-marker', html: button, iconSize: [size, size] }),
        zIndexOffset: highlighted ? 1500 : stop ? 500 : 0,
        title: row.markerLabel || 'Store ' + row.store_number, alt: row.markerLabel || 'Store ' + row.store_number, riseOnHover: true,
      })
      if (drawing) {
        marker.on('click', () => setVertices(points => points && points.length < (lineActive ? 500 : pair ? 2 : 100) ?
          [...points, [row.longitude, row.latitude]] : points))
      } else if (selectOnMarker && onStore) {
        marker.on('click', () => chooseMarker(row))
          .on('keydown', event => {
            const key = event.originalEvent
            if ((key.key === 'Enter' || key.key === ' ') && !key.repeat) {
              L.DomEvent.stop(key)
              chooseMarker(row)
            }
          })
          .bindTooltip(markerPopup(row, describe, null, highlighted), { direction: 'top' })
      } else {
        marker.bindPopup(markerPopup(row, describe, onStore, highlighted))
      }
      marker.addTo(layers.markers)
    }
    if (!home.current || activeFit.current !== boundsKey) {
      const bounds = storeBounds()
      if (fitBases && !focusStores) validBases.forEach(base=>bounds.extend([base.latitude,base.longitude]))
      if (!focusStores) bounds.extend(layers.areas.getBounds())
      if (bounds.isValid()) {
        const saved = !home.current && viewRef?.current.viewport
        home.current ??= bounds
        if (saved) map.setView(saved.center,saved.zoom,{animate:false})
        else fit(bounds)
      }
      activeFit.current = boundsKey
    }
  }, [viewRef, bubbles, onBubble, routeColors, diameter, targetFor, stores, areas, routes, describe, colorFor, haloFor, codeFor, selected, boundsKey, fitBases, onStore, selectOnMarker, stopPopup, showMarkers, lineActive, numberFor, bases, clusterStores, zoom, focusStores, drawing, pair, live, live && vertices])
  useEffect(()=>{
    if (focusPoint && mapRef.current) {
      const map = mapRef.current
      map.setView([focusPoint.latitude,focusPoint.longitude], Math.max(13,map.getZoom()), {animate:false})
    }
  },[focusPoint])

  useEffect(() => {
    const map = mapRef.current
    if (!map || !viewRef) return
    function rememberViewport() {
      const {lat,lng}=map.getCenter()
      viewRef.current.viewport={center:[lat,lng],zoom:map.getZoom()}
    }
    map.on('moveend',rememberViewport)
    return ()=>{map.off('moveend',rememberViewport)}
  },[viewRef])

  useEffect(() => {
    const map = mapRef.current
    if (!map || drawing || !clickTolerance || !onStore) return
    function nearest({ latlng }) {
      let best = Infinity, id = null
      for (const row of stores) {
        if (!located(row)) continue
        // Convert Leaflet's angular distance to the scheduler's 3958.8 mile Earth radius.
        const miles = latlng.distanceTo([row.latitude, row.longitude]) / L.CRS.Earth.R * 3958.8
        if (miles < best) { best = miles; id = row.id }
      }
      onStore(best <= clickTolerance ? id : null)
    }
    map.on('click', nearest)
    return () => map.off('click', nearest)
  }, [drawing, clickTolerance, onStore, stores])

  useEffect(() => {
    const map = mapRef.current
    const layer = groups.current?.drawing
    if (!map || !layer) return
    layer.clearLayers()
    if (vertices === null) return
    const coordinate = latlng => [Number(latlng.lng.toFixed(6)), Number(latlng.lat.toFixed(6))]
    const click = ({ latlng }) => setVertices(points => points && points.length < (lineActive ? 500 : pair ? 2 : 100) ? [...points, coordinate(latlng)] : points)
    map.on('click', click)
    const points = vertices.map(([longitude, latitude]) => [latitude, longitude])
    if (readyPair && circle) L.circle(points[0], { radius, color: '#ff7a00', interactive: false }).addTo(layer)
    else if (readyPair) L.rectangle(points, { color: '#ff7a00', interactive: false }).addTo(layer)
    else if (!lineActive && points.length >= 3) L.polygon(points, { color: '#ff7a00', interactive: false }).addTo(layer)
    else if (points.length) L.polyline(points, { color: '#ff7a00', interactive: false }).addTo(layer)
    if (onGeometry || lineActive || pair) {
      points.forEach((point, index) => {
        const handle = L.marker(point, {
          draggable: true, title: (lineActive ? 'Route point ' : 'Boundary point ') + (index + 1),
          icon: L.divIcon({ className: 'field-boundary-handle', iconSize: [14, 14], iconAnchor: [7, 7] }),
        }).addTo(layer)
        handle.on('dragend', () => setVertices(values => values.map((value, i) =>
          i === index ? coordinate(handle.getLatLng()) : value)))
      })
    } else {
      for (const point of points) L.circleMarker(point, { radius: 4, color: '#ff7a00', interactive: false }).addTo(layer)
    }
    return () => map.off('click', click)
  }, [vertices, onGeometry, lineActive, pair, circle, radius, readyPair])

  async function toggleFullscreen() {
    if (document.fullscreenElement === wrapper.current) await document.exitFullscreen()
    else if (full) setFull(false)
    else if (wrapper.current?.requestFullscreen) {
      try { await wrapper.current.requestFullscreen() } catch { setFull(true) }
    } else setFull(true)
  }

  function closeView() {
    if(full)toggleFullscreen()
    setLight(false)
  }
  const closeLabel=full?'Exit full-screen map':'Exit light streets'
  // Leaflet owns the viewport's runtime classes, including its clipping and positioning.
  const viewport=<div className="leaflet-viewport" aria-label={title} role="region" ref={container}>
    {(full || light) && <button type="button" ref={isolateExitButton} className="map-exit map-exit-overlay"
      aria-label="Exit to regular map" title={closeLabel} onClick={closeView}>
      <X size={22} aria-hidden="true"/> Exit
    </button>}
  </div>
  return <div className={'geographic-map' + (full ? ' geographic-map-expanded' : '') + (light ? ' light-streets' : '')} ref={wrapper}>
    {(full || light) && <div className="map-exit-bar">
      <strong>{light?'Light streets':title || 'Map'}</strong>
      <button type="button" className="map-exit" title={closeLabel} aria-label={closeLabel}
        onClick={closeView}>
        <X size={24} aria-hidden="true"/>
      </button>
    </div>}
    {selectionHeader}
    {warehouses && <WarehouseLayer mapRef={mapRef}/>}
    <div className="map-controls">
      <span className="map-stepper" role="group" aria-label="Map zoom">
        <span>Map zoom</span>
        <Button type="button" icon={Minus} aria-label="Zoom out" onClick={() => mapRef.current?.zoomOut()} />
        <Button type="button" icon={Plus} aria-label="Zoom in" onClick={() => mapRef.current?.zoomIn()} />
      </span>
      <span className="map-stepper" role="group" aria-label="Marker size">
        <span>Marker size</span><Hint title="Marker size" topic={["Resize symbols for readability. This leaves geographic zoom, coordinates and assignments unchanged."]}/>
        <Button type="button" icon={Minus} aria-label="Decrease marker size" disabled={offset <= -6 || (drawing && precision)} onClick={() => resize(offset - 2)} />
        <Button type="button" icon={Plus} aria-label="Increase marker size" disabled={offset >= 6 || (drawing && precision)} onClick={() => resize(offset + 2)} />
      </span>
      <Button type="button" disabled={!offset || (drawing && precision)} onClick={() => resize(0)}>Reset marker size</Button>
      {drawing && <label className="checkbox-row"><input type="checkbox" checked={precision} onChange={e => setPrecision(e.target.checked)} />Precision mode</label>}
      <Button type="button" aria-pressed={light} onClick={() => setLight(!light)}>{light ? 'Standard streets' : 'Light streets'}</Button>
      <Button icon={LocateFixed} onClick={() => fit(storeBounds())}>Fit stores</Button>
      {!!validBases.length && <Button onClick={() => fit(storeBounds().extend(L.latLngBounds(validBases.map(row => [row.latitude, row.longitude]))))}>Fit stores and bases</Button>}
      {!!areas.length && <Button onClick={() => fit(groups.current?.areas.getBounds())}>{areaFitLabel}</Button>}
      <Button icon={RotateCcw} onClick={() => home.current ? fit(home.current) : mapRef.current?.setView(FALLBACK_VIEW, 5)}>Reset view</Button>
      <Button icon={full?Minimize2:Maximize2} onClick={toggleFullscreen}>{full ? 'Exit full screen' : 'Full screen'}</Button>
      {legend && <Button aria-expanded={!hideLegend} onClick={()=>setHideLegend(!hideLegend)}>
        {hideLegend?'Show legend':'Hide legend'}
      </Button>}
      {onSelection && vertices === null && <>
        <Button icon={Pencil} onClick={() => startShape('polygon')}>Draw selection</Button>
        <Button onClick={() => startShape('rectangle')}>Draw rectangle</Button>
        <Button onClick={() => startShape('circle')}>Draw circle</Button>
      </>}
      {onLine && vertices === null && <Button icon={Pencil} onClick={() => setVertices([])}>Draw route line</Button>}
      {onGeometry && vertices === null && <Button icon={Pencil} onClick={() => setVertices(geometrySeed ?? [])}>
        {geometrySeed ? 'Edit boundary points' : 'Draw replacement boundary'}
      </Button>}
      {vertices !== null && <>
        {!autoSelect && <Button variant="primary" disabled={pair ? !validPair : vertices.length < (lineActive ? 2 : 3)} onClick={() => {
          if (lineActive) onLine(vertices)
          else if (onGeometry) onGeometry(vertices)
          else return finishSelection()
          setVertices(null)
        }}>{lineActive ? 'Generate from line' : onGeometry ? 'Use boundary' : 'Select stores'}</Button>}
        <Button disabled={!vertices.length} onClick={() => setVertices(points => points.slice(0, -1))}>Remove last point</Button>
        <Button onClick={() => {
          if (previous.current) onSelection(previous.current.selected)
          setVertices(null)
        }}>Cancel drawing</Button>
      </>}
    </div>
    {vertices !== null && <p className="thresholds" role="status">{pair
      ? (circle ? 'Choose a center and an edge.' : 'Choose opposite corners.') + ' Drag handles to adjust.' +
        (radius ? ' Radius ' + (radius / 1609.344).toFixed(2) + ' miles.' : '')
      : lineActive ? vertices.length + ' / 500 points · Click stores or map locations in order. Drag points to adjust.' : onGeometry ? 'Click to add points or drag existing handles. Choose Use boundary to review the result.' : autoSelect ? 'Add at least three points. Stores inside the outline are selected automatically.' : 'Click the map to add at least three boundary points, then select the stores inside.'}</p>}
    {tileError && <div className="filterbar" role="status">
      <span>Some geographic tiles are unavailable. Store markers and saved territory boundaries remain visible.</span>
      <Button type="button" onClick={() => tiles.current?.redraw()}>Retry street map</Button>
    </div>}
    {showMarkers && overlaps.length > 0 && <details className="map-overlaps">
      <summary>{stores.some(row=>row.markerLabel)?'Stops':'Stores'} sharing coordinates ({overlaps.length} locations)</summary>
      {overlaps.map(rows => <div key={[rows[0].latitude,rows[0].longitude].join(',')} className="filterbar">
        {rows.map(row => <Button key={row.id} type="button" aria-pressed={selected.includes(row.id)}
          onClick={() => {
            mapRef.current?.panTo([row.latitude,row.longitude])
            if (!drawing && selectOnMarker && onStore) chooseMarker(row)
            else L.popup().setLatLng([row.latitude,row.longitude]).setContent(markerPopup(row,describe,drawing ? null : onStore,selected.includes(row.id))).openOn(mapRef.current)
          }}>{row.markerLabel || 'Store ' + row.store_number}{!row.markerLabel && numberFor?.(row) ? ' · Stop ' + numberFor(row) : ''}</Button>)}
      </div>)}
    </details>}
    {legend ? <div className="map-with-key">
      {viewport}
      {!hideLegend && <aside className="map-key" aria-label="Map legend" tabIndex={0}>{legend}</aside>}
    </div> : viewport}
    {selectionCount != null && <div className="map-count">
      <strong role="status">{count} {count===1?'store':'stores'} selected</strong>
      {selectionAction && children && <Button onClick={()=>{
        if (live) setVertices(null)
        selectionPanel.current.scrollIntoView({block:'nearest'})
        selectionPanel.current.querySelector('select')?.focus()
      }}>{selectionAction}</Button>}
    </div>}
    {children && <div className="map-assignment-panel" ref={selectionPanel}>{typeof children==='function'
      ? children({drawing,outline,finishSelection}) : children}</div>}
  </div>
}
