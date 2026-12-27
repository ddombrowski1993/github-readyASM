// Match complete address components only. Substring search always requires a selection.
const aliases = {street:'st',road:'rd',drive:'dr',avenue:'ave',boulevard:'blvd',lane:'ln',court:'ct',
  highway:'hwy',circle:'cir',place:'pl',parkway:'pkwy',north:'n',east:'e',west:'w',south:'s'}
const normalize = value => String(value || '').toLowerCase().replace(/[.,]/g, ' ').trim()
  .split(/\s+/).map(word => aliases[word] || word).join(' ')
const number = value => value.trim().replace(/^(?:store\s*)?#?\s*/i,'').toLowerCase()

export const address = row => [row.address, row.city, [row.state,row.zip].filter(Boolean).join(' ')].filter(Boolean).join(', ')
export const title = row => row.store_id ? 'Store ' + row.store_number : row.label
export const finished = row => !!(row.visit_id || row.arrived)
export const keyFor = row => row.store_id ?? [row.latitude,row.longitude].join(',')
export function localNow() {
  const now = new Date()
  const local = new Date(now.getTime() - now.getTimezoneOffset()*60000).toISOString()
  return {day:local.slice(0,10), time:local.slice(11,16)}
}

export function lookup(stores) {
  const exact = new Map()
  const entries = []
  const byNumber = new Map()
  for (const store of stores) {
    const {store_number, address:street, city, state, zip} = store
    const keys = new Set([number(store_number)])
    byNumber.set(number(store_number),store)
    if (street?.trim()) {
      for (const suffix of ['',city,state,zip,[city,zip].join(' '),[city,state].join(' '),[state,zip].join(' '),[city,state,zip].join(' ')]) {
        keys.add(normalize(street+' '+(suffix || '')))
      }
    }
    for (const key of keys) {
      if (!exact.has(key)) exact.set(key,[])
      exact.get(key).push(store)
    }
    entries.push([store,normalize(store_number+' '+address(store))])
  }
  const matches = value => exact.get(number(value)) || exact.get(normalize(value)) || []
  return {
    search(value) {
      const q = normalize(value)
      if (!q) return []
      const found = matches(value)
      return found.length ? found : entries.filter(([,text])=>text.includes(q)).slice(0,10).map(([store])=>store)
    },
    review(rows, existing) {
      const seen = new Set(existing.map(keyFor))
      return rows.map(record=>{
        const {row, store_number:id, address:street, city, state, zip} = record
        const input = record.input || [id,address(record)].filter(Boolean).join(' · ')
        const result = (reason,store)=>({row,input,reason,store})
        const named = id && byNumber.get(number(id))
        if (id && !named) return result('Unmatched')
        if ((zip && !/^\d{5}(-\d{4})?$/.test(zip)) || (!street && !id && !record.input)) return result('Invalid address')
        const candidates = record.input ? matches(record.input) : street ? matches(street) : [named]
        const found = candidates.filter(s=>(!named || s===named) &&
          (!city || normalize(s.city)===normalize(city)) && (!state || normalize(s.state)===normalize(state)) &&
          (!zip || s.zip===zip))
        if (!found.length) {
          if (named) return result('Number / address mismatch')
          return result(street && !/\d/.test(street)?'Invalid address':'Unmatched')
        }
        if (found.length>1) return result('Ambiguous address')
        const store = found[0]
        if (seen.has(keyFor(store))) return result('Duplicate',store)
        if (store.latitude==null) return result('Missing coordinates',store)
        seen.add(keyFor(store))
        return result('Matched',store)
      })
    },
    parse(raw, existing) {
      const seen = new Set(existing.map(keyFor))
      const added = [], issues = []
      const add = input => {
        const found = matches(input)
        const row = found[0]
        if (!row) issues.push({input, reason:'No exact match'})
        else if (found.length > 1) issues.push({input, reason:'Ambiguous address', choices:found})
        else if (seen.has(keyFor(row))) issues.push({input, reason:'Already added'})
        else if (row.latitude == null) issues.push({input, reason:'Missing coordinates', store:row})
        else { seen.add(keyFor(row)); added.push(row) }
      }
      for (const line of raw.split(/[\n;|]+/).map(v=>v.trim()).filter(Boolean)) {
        // A pasted street, city, state and ZIP may span spreadsheet columns.
        if (matches(line).length) { add(line); continue }
        const cells = line.split('\t').map(v=>v.trim()).filter(Boolean)
        for (let i=0;i<cells.length;i++) {
          let cell = cells[i]
          // Keep locality columns attached even when they conflict with a known street.
          // A partial street match must never override the city supplied in the sheet.
          if (/^\d+\s+\D/.test(cell) && cells[i+1] && /^[a-z]/i.test(cells[i+1]) && !matches(cells[i+1]).length) {
            cell += ' '+cells[++i]
            if (/^[a-z]{2}(?:\s+\d{5})?$/i.test(cells[i+1] || '')) cell += ' '+cells[++i]
            if (/^\d{5}(-\d{4})?$/.test(cells[i+1] || '')) cell += ' '+cells[++i]
          }
          if (matches(cell).length) { add(cell); continue }
          if (/^(?:store\s*)?#?\d+(?:[\s,]+(?:store\s*)?#?\d+)*,?$/i.test(cell)) {
            for (const num of cell.match(/\d+/g)) add(num)
            continue
          }
          // Allow numbers before an address without separating a trailing postal code.
          let rest = cell
          while (/^(?:store\s*)?#?\d+\s*,\s*\S/i.test(rest)) {
            const comma = rest.indexOf(',')
            add(rest.slice(0,comma))
            rest = rest.slice(comma+1).trim()
          }
          add(rest)
        }
      }
      return {added,issues}
    },
  }
}
