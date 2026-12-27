import React, {useMemo, useRef, useState} from 'react'
import {ArrowDown, ArrowUp, GripVertical, LocateFixed, Trash2} from 'lucide-react'
import {Button, Panel} from './ui'
import {api,post} from './live'
import {Hint} from './ContextHelp'
import {VisitMap, useVisitFocus} from './VisitMap'
import {address, title, finished, keyFor, localNow, lookup} from './visitLookup'

export function StopLabel({row, asm, detail=false}) {
  return <div className="visit-label"><strong>{title(row)}</strong>
    <span>{address(row)}</span>
    {detail && <small>{row.store_id ? 'ASM · '+asm+' · ' : 'Custom destination · '}
      {row.latitude == null ? 'Missing coordinates' : [row.latitude,row.longitude].map(n=>n.toFixed(5)).join(', ')}</small>}
  </div>
}

export function StoreSearch({data, select, quick=false, existing=[]}) {
  const [query, setQuery] = useState('')
  const index = useMemo(()=>lookup(data.stores),[data.stores])
  const results = index.search(query)
  return <div className="visit-stack">
    <label>Search stores<input type="search" placeholder="Number, address or city" value={query}
      onChange={e=>setQuery(e.target.value)} autoFocus={quick}/></label>
    {query.trim() && !results.length && <p>No match in this workspace. Check the number or street.</p>}
    {results.map(row=>{
      const added = existing.some(s=>s.store_id===row.store_id)
      return <div className="visit-row" key={row.store_id}>
        <StopLabel row={row} asm={data.asm} detail/>
        <Button disabled={added || (!quick && row.latitude==null)} onClick={()=>{ select(row); setQuery('') }}>
          {added?'Added':(quick?'Choose ':'Add ')+row.store_number}</Button>
      </div>
    })}
  </div>
}

function Location({label, value, set, data, base, save, initial='', destination=false}) {
  const end = label==='Ending'
  const saved = data.places.find(p=>p.place.label===value?.label && p.place.latitude===value?.latitude && p.place.longitude===value?.longitude)
  const [kind, choose] = useState(()=>typeof value==='string'?value:saved?'p'+saved.id:'custom')
  const [addressText, type] = useState(value?.address || initial)
  const [name, rename] = useState(value?.label || '')
  const [coords, enter] = useState('')
  const [pending, wait] = useState(false)
  const [match, suggest] = useState(null)
  const [error, fail] = useState('')
  const serial = useRef(0)
  const ready = value && typeof value==='object'
  function clear() {
    serial.current++
    fail(''); wait(false); suggest(null); enter('')
  }
  function change(next) {
    clear()
    choose(next)
    const target = data.places.find(p=>'p'+p.id===next)?.place
    const text = next==='home'?data.home || '':target?.address || ''
    type(text)
    const label = {home:'Home',hotel:'Hotel',current:'Current location'}[next] || ''
    rename(target?.label || label)
    set(target || (['same','last'].includes(next)?next:null))
    if (next==='home' && text) find(text)
    if (next==='current') find('',true)
  }
  function confirm(point) {
    const place = {address:point.display_name || addressText, label:name.trim() || (destination?'Custom destination':'Custom address'),
      latitude:point.latitude,longitude:point.longitude}
    clear(); type(place.address); set(place)
  }
  async function find(text,current=false) {
    if (!current && !text.trim()) return
    const request = ++serial.current
    fail(''); wait(true)
    try {
      if (current) {
        if (!navigator.geolocation) throw Error('Location is unavailable. Enter an address instead.')
        const point = await new Promise((resolve,reject)=>navigator.geolocation.getCurrentPosition(resolve,reject,{timeout:12000}))
        if (request===serial.current) set({label:'Current location',address:'',latitude:point.coords.latitude,longitude:point.coords.longitude})
      } else {
        const point = await post(base+'/locate',{address:text})
        if (request===serial.current) suggest(point)
      }
    } catch(e) { if (request===serial.current) fail(e.message || 'Location unavailable. Choose another address.') }
    finally { if (request===serial.current) wait(false) }
  }
  function coordinates() {
    const numbers = coords.trim().split(/[,\s]+/).map(Number)
    const [latitude,longitude] = numbers
    if (numbers.length!==2 || !numbers.every(Number.isFinite) || Math.abs(latitude)>90 || Math.abs(longitude)>180 || (!latitude&&!longitude)) {
      fail('Enter latitude and longitude, for example 41.50, -81.69.')
    } else confirm({latitude,longitude})
  }
  function edit(text) {
    clear()
    if (['same','last','current'].includes(kind) || kind.startsWith('p')) {choose('custom');rename('')}
    type(text); set(null)
  }
  return <div className="visit-stack visit-location">
    <div className="visit-location-heading">
      <label htmlFor={'address-'+label}>{label} Address</label>
      {!destination && <select aria-label={end?'Finish':'Start'} value={kind} onChange={e=>change(e.target.value)}>
        {end && <><option value="same">Same as start</option><option value="last">Finish at last stop</option></>}
        <option value="custom">Custom address</option>
        <option value="home">Home / base</option><option value="hotel">Hotel</option>
        {!end && <option value="current">Current location</option>}
        {data.places.map(p=><option value={'p'+p.id} key={p.id}>{p.place.label} · {p.place.address || 'Saved location'}</option>)}
      </select>}
    </div>
    <input id={'address-'+label} value={addressText} maxLength={400} autoComplete="off"
      placeholder={kind==='same'?'Same as starting address':kind==='last'?'Finish at last stop':'Street, city, state, ZIP'}
      onChange={e=>edit(e.target.value)} onBlur={()=>{if (!ready && !match && !pending && !error) find(addressText)}}
      onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();if (!ready && !pending) find(addressText)}}}/>
    {pending && <small role="status">Checking location…</small>}
    {error && <p role="alert">{error}</p>}
    {match && <div className="visit-box">
      <StopLabel row={{label:'Check match',address:match.display_name,...match}} detail/>
      <Button onClick={()=>confirm(match)}>Use this match</Button>
    </div>}
    {ready && <div className="visit-actions"><small>{value.label} · {value.latitude.toFixed(5)}, {value.longitude.toFixed(5)}</small>
      {!destination && !saved && <Button onClick={()=>save('place',value,'Location saved privately.')}>Save location</Button>}
    </div>}
    {!ready && !['same','last'].includes(kind) && <div className="visit-actions">
      {(error || destination) && <Button disabled={pending || !addressText.trim()} onClick={()=>find(addressText)}>Find address</Button>}
      <details><summary>Enter coordinates privately</summary>
        <label>{label} coordinates<input placeholder="41.50, -81.69" value={coords} onChange={e=>enter(e.target.value)}/></label>
        <Button onClick={coordinates}>Use coordinates</Button>
      </details>
    </div>}
    {(destination || ready && !saved) && <label>{destination?'Destination name':label+' location name'}
      <input maxLength={100} value={name} onChange={e=>{
        rename(e.target.value)
        if (ready) set({...value,label:e.target.value.trim() || 'Custom address'})
      }} placeholder={destination?'Warehouse':'Optional'}/></label>}
  </div>
}

function Workbook({base,index,existing,append,asm,dirty}) {
  const [sheet,preview] = useState(null)
  const [busy,wait] = useState(false)
  const [error,fail] = useState('')
  const field = useRef(null)
  async function read(name='') {
    preview(null);fail('')
    const file = field.current.files[0]
    if (!file) return
    wait(true);dirty(true)
    try {
      const params = new URLSearchParams({name:file.name,sheet:name})
      preview(await api(base+'/workbook?'+params,{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file}))
    } catch(e) { fail(e.message) }
    finally { wait(false) }
  }
  const results = sheet ? index.review(sheet.rows,existing) : []
  const matched = results.filter(r=>r.reason==='Matched').map(r=>r.store)
  function reset() {field.current.value='';preview(null);fail('')}
  return <details className="visit-upload"><summary>Upload Excel or CSV</summary>
    <small>Store Number, Address, City, State and ZIP. Preview only. Your inventory stays unchanged.</small>
    <input aria-label="Route workbook" type="file" accept=".csv,.xls,.xlsx,.xlsm" disabled={busy} ref={field} onChange={()=>read()}/>
    {busy && <small role="status">Reading workbook…</small>}
    {error && <p role="alert">{error}</p>}
    {sheet && <>
      {sheet.sheets.length>1 && <label>Sheet<select value={sheet.sheet} onChange={e=>read(e.target.value)}>
        {sheet.sheets.map(name=><option key={name}>{name}</option>)}</select></label>}
      <small>Detected · {sheet.columns.join(', ').replaceAll('_',' ')}</small>
      <div className="visit-actions">
        {['Matched','Duplicate','Unmatched','Invalid address','Number / address mismatch','Ambiguous address','Missing coordinates'].map(reason=>
          <small key={reason}>{reason} · {results.filter(r=>r.reason===reason).length}</small>)}
      </div>
      <div className="visit-review">{results.map(r=><div className="visit-row" key={r.row}>
        <span>Row {r.row} · {r.reason}<br/>{r.input}</span>
        {r.store && <StopLabel row={r.store} detail asm={asm}/>}
      </div>)}</div>
      <div className="visit-actions">
        <Button disabled={!matched.length || matched.length+existing.length>100}
          onClick={()=>{append(matched);reset()}}>Add {matched.length} matched {matched.length===1?'store':'stores'}</Button>
        <Button onClick={reset}>Discard preview</Button>
        {matched.length+existing.length>100 && <small>Choose a smaller list. Routes have up to 100 stops.</small>}
      </div>
    </>}
  </details>
}

const preferences = {
  recommended:['Recommended Route','Find a short route between your chosen start and finish.'],
  furthest:['Furthest First','Start with the most distant store, then work toward your finish.'],
  closest:['Closest First','Visit the nearest store first, then optimize the remaining stops.'],
  outward:['Closest to Furthest','Visit stores in increasing distance from your starting point.'],
  custom:['Custom Route','Keep the order below. Drag stops or use the arrows to move them.'],
}

export function VisitPlanner({data, base, save, seed, duplicate, dirty, open, cancel,initialDay}) {
  const done = duplicate ? [] : seed?.stops.filter(finished) || []
  const [stops, update] = useState(()=>seed?.stops.filter(s=>duplicate || !finished(s)).map(s=>
    duplicate ? {...s,visit_id:null,arrived:false,skipped:false} : s) || [])
  const [name, rename] = useState(duplicate?('Copy of '+seed.name).slice(0,100):seed?.name || '')
  const [day, date] = useState(duplicate?localNow().day:seed?.day || initialDay)
  const [start, from] = useState(seed?.start || data.places[0]?.place || null)
  const [end, to] = useState(seed?.end || 'same')
  const [mode, prefer] = useState(seed?'custom':'recommended')
  const [speed, pace] = useState(seed?.speed || 35)
  const [single, type] = useState('')
  const [bulk, paste] = useState('')
  const [issues,review] = useState([])
  const [extra,destination] = useState(null)
  const [custom,prepare] = useState(null)
  const [warn, warning] = useState('')
  const input = useRef(null)
  const drag = useRef(null)
  const focus = useVisitFocus()
  const index = useMemo(()=>lookup(data.stores),[data.stores])
  const all = [...done,...stops]
  const active = all.filter(s=>!s.skipped)
  const touch = () => {dirty(true); warning('')}
  function append(rows) {
    touch()
    if (all.length+rows.length>100) {warning('Choose up to 100 stops.'); return false}
    if (rows.some(row=>all.some(item=>keyFor(item)===keyFor(row)))) {warning('Already added.');return false}
    update([...stops,...rows])
    return true
  }
  function add(row) {return append([row])}
  function arrange(items, custom=false) {
    touch()
    if (custom) prefer('custom')
    update(items)
  }
  function move(i,j) {
    if (i==null || i===j || j<0 || j>=stops.length) return
    const items = stops.slice()
    items.splice(j,0,...items.splice(i,1))
    arrange(items,true)
  }
  function resolve(issue,row) {
    if (row && !add(row)) return
    review(issues.filter(i=>i!==issue))
  }
  function parse(raw, individual=false) {
    if (!raw.trim()) return
    const result = index.parse(raw,all)
    if (!append(result.added)) return
    review([...issues,...result.issues])
    if (individual) {type('');input.current.focus()}
    else paste('')
  }
  function generate() {
    if (single.trim() || bulk.trim()) return warning('Add your typed entries or clear the input first.')
    if (issues.some(i=>i.reason!=='Already added')) return warning('Resolve or dismiss the flagged entries first.')
    if (!start || !end) return warning('Confirm the start and finish locations.')
    if (!all.length) return warning('Add a store or destination first.')
    if (!day || !Number.isInteger(+speed) || +speed<1 || +speed>80) return warning('Choose a date and a speed from 1 to 80 mph.')
    if (custom) return warning('Add the extra destination or clear it first.')
    save('route',{id:duplicate?null:seed?.id,version:seed?.version,name,day,mode,speed:+speed,start,end,
      stops:stops.map(s=>s.store_id?{store_id:s.store_id,store_number:s.store_number,skipped:s.skipped}:s)},
      seed&&!duplicate?'Route updated.':'Route saved.',result=>{dirty(false); open(result.id,day)})
  }
  // Keep Leaflet markers mounted while the user types in unrelated fields.
  const map = useMemo(()=>{
    const skipped = new Set(stops.filter(p=>p.skipped).map(p=>p.store_id))
    return <VisitMap {...{start,end,add,focus}} stops={active} inventory={data.stores.filter(s=>!skipped.has(s.store_id))}
      fitKey={[seed?.id,start?.latitude,start?.longitude,end?.latitude,end?.longitude,active.length].join('-')} asm={data.asm}/>
  },[start,end,stops,seed,data,focus.active,focus.focusPoint])
  const fields = {base,save,data}
  return <Panel title={seed&&!duplicate?'Edit remaining route':'Plan My Route'} className="visit-planner"
    action={<Button onClick={cancel}>Cancel</Button>}>
    <div className="visit-stack">
      {done.length>0 && <p>{done.length} completed stops locked. Continue from {title(done.at(-1))}.</p>}
      <div className="visit-workbench">
        {map}
        <div className="visit-stack visit-controls" onChange={touch}>
          {done.length ? <StopLabel row={start}/> : <Location label="Starting" value={start} set={p=>{touch();from(p)}} {...fields}/>}
          <Location label="Ending" value={end} set={p=>{touch();to(p)}} {...fields}/>
          <small>Address checks use US Census. Confirm each match. Your profile stays unchanged.</small>
          <div className="visit-entry">
            <label>Store number or address<input ref={input} value={single} placeholder="45574 or a street address"
              onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();parse(single,true)}}}
              onChange={e=>type(e.target.value)}/></label>
            <Button onClick={()=>parse(single,true)}>Add</Button>
          </div>
          <div className="visit-methods">
            <details><summary>Paste a list</summary>
              <label>Store numbers or addresses<textarea aria-label="Store numbers or addresses" value={bulk} rows={3}
                placeholder={'45574, 45633\n12 Lake Road, Dover, OH'} onChange={e=>paste(e.target.value)}
                onPaste={e=>{if(!bulk.trim()){e.preventDefault();parse(e.clipboardData.getData('text/plain'))}}}/></label>
              <small>Put each address on a new line.</small>
              <Button disabled={!bulk.trim()} onClick={()=>parse(bulk)}>Add list</Button>
            </details>
            <Workbook {...{base,index,asm:data.asm,existing:all,append,dirty}}/>
            <details><summary>Search inventory</summary>
              <StoreSearch data={data} existing={all} select={add}/>
            </details>
            {!custom && <Button onClick={()=>prepare({input:''})}>Add custom destination</Button>}
          </div>
          {issues.map((issue,i)=><div className="visit-warning" key={i}>
            <div className="visit-row"><strong>{issue.reason} · {issue.input}</strong>
              <Button onClick={()=>resolve(issue)}>Dismiss</Button></div>
            {issue.reason==='No exact match' && !custom && !/^\d+$/.test(issue.input) &&
              <Button onClick={()=>prepare(issue)}>Check as custom destination</Button>}
            {issue.store && <StopLabel row={issue.store} asm={data.asm} detail/>}
            {issue.choices?.map(row=><div className="visit-row" key={row.store_id}>
              <StopLabel row={row} asm={data.asm} detail/>
              <Button disabled={row.latitude==null || all.some(s=>s.store_id===row.store_id)}
                onClick={()=>resolve(issue,row)}>Choose {row.store_number}</Button>
            </div>)}
          </div>)}
          {custom && <div className="visit-stack visit-box">
            <Location label="Destination" destination initial={custom.input} value={extra} set={destination} {...fields}/>
            <div className="visit-actions">
              <Button disabled={!extra} onClick={()=>{if(add(extra)){resolve(custom);destination(null);prepare(null)}}}>Add destination</Button>
              <Button onClick={()=>{destination(null);prepare(null)}}>Clear destination</Button>
            </div>
          </div>}
          <div className="visit-entry">
            <label>Route preference<select aria-label="Route preference" value={mode} onChange={e=>prefer(e.target.value)}>
              {Object.entries(preferences).map(([value,[text]])=><option key={value} value={value}>{text}</option>)}
            </select></label>
            <Hint title="Route preference" topic={Object.values(preferences).map(([name,help])=>name+' · '+help)}/>
          </div>
          <small>{preferences[mode][1]}</small>
          <details><summary>Route name, date &amp; travel speed · {day}</summary>
            <div className="visit-fields">
              <label>Route name<input maxLength={100} placeholder={'Visits · '+day} value={name} onChange={e=>rename(e.target.value)}/></label>
              <label>Planned date<input type="date" value={day} onChange={e=>date(e.target.value)}/></label>
              <label>Planning speed (mph)<input type="number" min="1" max="80" value={speed} onChange={e=>pace(e.target.value)}/></label>
            </div>
          </details>
          {warn && <p role="alert">{warn}</p>}
          <Button variant="primary" onClick={generate}>{seed&&!duplicate?'Save remaining route':'Generate & save route'}</Button>
        </div>
      </div>
      <div className="visit-actions">
        <strong>{active.length-done.length} upcoming {active.length-done.length===1?'stop':'stops'}</strong>
        {!!stops.length && <>
          <Button onClick={()=>arrange([...stops].reverse(),true)}>Reverse</Button>
          <Button onClick={()=>{touch();prefer('recommended')}}>Restore recommended</Button>
          <Button onClick={()=>{if(window.confirm('Clear all upcoming and skipped destinations? Completed stops will be kept.')) arrange([])}}>Clear route</Button>
        </>}
      </div>
      {!!stops.length && <small>{mode==='custom'?'Drag stops or use the arrows to set the visit order.':'Saving orders your stops automatically. Move a stop to switch to Custom Route.'}</small>}
      {all.map(row=>{
        const i=stops.indexOf(row)
        return <div key={keyFor(row)} id={'visit-stop-'+keyFor(row)}
          className={'visit-row'+(focus.active===keyFor(row)?' is-focused':'')} draggable={i>=0}
          onDragStart={e=>{drag.current=i;e.dataTransfer.setData('text/plain',String(i))}} onDragOver={e=>e.preventDefault()}
          onDrop={e=>{e.preventDefault();move(drag.current,i);drag.current=null}} onDragEnd={()=>drag.current=null}>
          {i>=0 && <GripVertical size={18} aria-hidden="true"/>}
          <strong>{row.skipped?'–':active.indexOf(row)+1}</strong>
          <button type="button" className="visit-label visit-pin" onClick={()=>focus.locate(row)} disabled={row.skipped}>
            <StopLabel row={row} detail asm={data.asm}/>
          </button>
          {i<0?<strong>Completed</strong>:<div className="visit-actions">
            {[[-1,ArrowUp,'up'],[1,ArrowDown,'down']].map(([offset,icon,direction])=>
              <Button key={direction} icon={icon} aria-label={'Move '+title(row)+' '+direction} disabled={!stops[i+offset]} onClick={()=>move(i,i+offset)}/>)}
            <Button aria-label={(row.skipped?'Restore ':'Skip ')+title(row)} onClick={()=>arrange(stops.map(s=>s===row?{...s,skipped:!s.skipped}:s))}>
              {row.skipped?'Restore skipped':'Skip'}</Button>
            <Button icon={Trash2} aria-label={'Remove '+title(row)} onClick={()=>arrange(stops.filter(s=>s!==row))}/>
          </div>}
        </div>
      })}
    </div>
  </Panel>
}
