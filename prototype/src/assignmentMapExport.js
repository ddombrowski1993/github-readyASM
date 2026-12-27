import leaflet from 'leaflet/dist/leaflet.js?raw'
import styles from 'leaflet/dist/leaflet.css?raw'
import license from 'leaflet/LICENSE?raw'
import pinStyles from './mapPins.css?raw'
import viewer from './assignmentMapViewer.js?raw'

// The file runs independently of the login session. Store values are inert JSON,
// never HTML, JavaScript source, remote asset URLs or external map parameters.
export function downloadMap({ title, filename, stores, areas = [], bases = [], color, label, details, selected = [], haloFor, targetFor, codeFor, nameFor, numberFor, path }) {
  const checked = new Set(selected)
  const content = {
    title, path,
    stores: stores.map(row => ({
      point: [row.latitude, row.longitude], name: nameFor?.(row) || 'Store ' + row.store_number, number: numberFor?.(row), label: label(row),
      code: codeFor?.(row), diamond: row.service_type === 'CODO', target: Boolean(targetFor?.(row)),
      color: color(row), halo: haloFor?.(row), selected: checked.has(row.id), lines: details(row).filter(Boolean),
    })),
    areas: areas.filter(area => ['Polygon', 'MultiPolygon'].includes(area.geometry?.type))
      .map(area => ({ name: area.area_name, color: area.color,
        geometry: { type: area.geometry.type, coordinates: area.geometry.coordinates } })),
    bases: bases.map(row => ({ point: [row.latitude, row.longitude], name: row.name,
      lines: ['Start / home base', row.address, row.city, row.state].filter(Boolean) })),
  }
  const nonce = crypto.randomUUID().replaceAll('-', '')
  const html = [
    '<!doctype html><html lang="en"><head><meta charset="utf-8">',
    `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'nonce-${nonce}'; style-src 'unsafe-inline'; img-src data: https://tile.openstreetmap.org; base-uri 'none'; form-action 'none'">`,
    '<meta name="viewport" content="width=device-width, initial-scale=1"><title>Field Planner map</title>',
    '<style>', styles, pinStyles,
    'body{margin:0;color:#101828;font:14px system-ui}#map{height:100dvh}aside{position:absolute;z-index:1000;top:10px;right:10px;max-width:min(65vw,310px);max-height:40vh;overflow:auto;background:white;padding:12px;border-radius:12px;box-shadow:0 3px 16px #10182830}h1{font-size:16px;margin:0 0 8px}button,input{font:inherit;padding:6px;max-width:100%;box-sizing:border-box}button{background:#064e3b;color:white;border:0;border-radius:6px;cursor:pointer;margin:5px 0}#legend div{padding:3px 6px;margin:5px 0;border-left:5px solid}#offline{color:#a43913}',
    '</style></head><body><div id="map"></div><aside><h1></h1>',
    '<input id="search" aria-label="Search stores" placeholder="Find store or address"><button id="reset">Reset view</button>',
    '<div id="counts"></div><div>Marker size <button id="smaller" aria-label="Decrease marker size">−</button> <button id="larger" aria-label="Increase marker size">+</button> <button id="normal">Reset marker size</button></div><details id="overlap"><summary>Overlapping stores</summary><div></div></details><details><summary>Legend</summary><div id="legend"></div></details><div id="offline"></div></aside>',
    '<script type="application/json" id="records">', JSON.stringify(content).replaceAll('<', '\\u003c'), '</script>',
    `<script nonce="${nonce}">/* ${license} */\n`, leaflet.replace(/\/\/# sourceMappingURL=.*/, ''), '\n</script>',
    `<script nonce="${nonce}">`, viewer, '</script></body></html>',
  ].join('')
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([html], { type: 'text/html;charset=utf-8' }))
  link.download = filename
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 30000)
}
