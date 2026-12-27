import {Daily} from './everyday'
import {VisitFinder} from './VisitFinder'
import {Recover,RouteDefaults,useRecovery} from './RouteDefaults'
import React, {useMemo, useRef, useState} from 'react'
import {ArrowDown, ArrowUp, GripVertical, Lock, MapPin, ListPlus, Route, Trash2, Unlock} from 'lucide-react'
import {Button, Panel} from './ui'
import {api,post} from './live'
import {Hint} from './ContextHelp'
import {VisitMap, useVisitFocus} from './VisitMap'
import {Location, StopLabel} from './VisitLocation'
import {RouteReview} from './RouteReview'
import {title, finished, keyFor, localNow, lookup} from './visitLookup'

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
  recommended:['Recommended Route','Minimize total miles. Same as start includes the trip back.'],
  furthest:['Furthest First','Start with the most distant stop, then work toward your finish.'],
  closest:['Closest First','Visit the nearest stop first, then optimize the remaining stops.'],
  outward:['Closest to Furthest','Visit stores in increasing distance from your starting point.'],
  custom:['Custom Route','Keep the order below. Drag stops or use the arrows to move them.'],
}

export function VisitPlanner({data, base, save, seed, duplicate, dirty, open, cancel,initialDay,initialStore,onExpired}) {
  const {prefs}=React.useContext(Daily)
  const usual=prefs.place?data.places.find(p=>String(p.id)===prefs.place):data.places[0]
  const first=data.stores.find(s=>s.store_id===initialStore && s.latitude!=null && s.longitude!=null)
  const done = duplicate ? [] : seed?.stops.filter(finished) || []
  const [stops, update] = useState(()=>seed?.stops.filter(s=>duplicate || !finished(s)).map(s=>
    duplicate ? {...s,visit_id:null,arrived:false,skipped:false} : s) || (first?[first]:[]))
  const [name, rename] = useState(duplicate?('Copy of '+seed.name).slice(0,100):seed?.name || '')
  const [day, date] = useState(duplicate?localNow().day:seed?.day || initialDay)
  const [start, from] = useState(seed?.start || usual?.place || null)
  const [end, to] = useState(seed?.end || 'same')
  const [mode, prefer] = useState(seed?.mode || (Object.hasOwn(preferences,prefs.method)?prefs.method:'recommended'))
  const recovery=useRecovery(stops,!seed)
  const [preview, display] = useState(null)
  const [original, remember] = useState(null)
  const [generating, wait] = useState(false)
  const [road, setRoad] = useState(seed?.road || false)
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
    if (generating) return false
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
  const movable = stops.filter(s=>!s.locked && !s.skipped)
  function reorder(sequence) {
    let next = 0
    arrange(stops.map(s=>s.locked || s.skipped ? s : sequence[next++]),true)
  }
  function move(i,j) {
    if (i==null || i===j || !movable[i] || !movable[j]) return
    const items = movable.slice()
    items.splice(j,0,...items.splice(i,1))
    reorder(items)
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
  async function generate() {
    if (single.trim() || bulk.trim()) return warning('Add your typed entries or clear the input first.')
    if (issues.some(i=>i.reason!=='Already added')) return warning('Resolve or dismiss the flagged entries first.')
    if (!start || !end) return warning('Confirm the start and finish locations.')
    if (!all.length) return warning('Add a store or destination first.')
    if (!day || !Number.isInteger(+speed) || +speed<1 || +speed>80) return warning('Choose a date and a speed from 1 to 80 mph.')
    if (custom) return warning('Add the extra destination or clear it first.')
    const payload = {id:duplicate?null:seed?.id,version:duplicate?null:seed?.version,name,day,mode,speed:+speed,start,end,road,
      stops:stops.map(s=>s.store_id?{store_id:s.store_id,store_number:s.store_number,locked:s.locked,skipped:s.skipped}:s)}
    if (payload.id) return save('route',payload,'Route updated.',saved)
    wait(true)
    try {
      const result = await post(base+'/route',{...payload,preview:true})
      display(result)
      dirty(true)
      requestAnimationFrame(()=>document.querySelector('.visit-itinerary')?.scrollIntoView({block:'start'}))
    } catch(e) { warning(e.message) }
    finally { wait(false) }
  }
  function saved(result) {
    if(!seed && prefs.recovery && !recovery.pending)recovery.clear()
    dirty(false);open(result.id,day)
  }
  function editPreview(){
    update(preview.route.stops)
    prefer(preview.route.mode)
    display(null);remember(null)
  }
  // Keep Leaflet markers mounted while the user types in unrelated fields.
  const map = useMemo(()=>{
    const skipped = new Set(stops.filter(p=>p.skipped).map(p=>p.store_id))
    return <VisitMap {...{start,end,add,focus}} restarts={duplicate?[]:seed?.restarts} stops={active} inventory={data.stores.filter(s=>!skipped.has(s.store_id))}
      fitKey={[seed?.id,start?.latitude,start?.longitude,end?.latitude,end?.longitude,active.length].join('-')} asm={data.asm}/>
  },[start,end,stops,seed,data,focus.active,focus.focusPoint,generating])
  if (preview) return <Panel title={preview.route.name} subtitle={day+' · Unsaved route'} className="visit-itinerary">
    <RouteReview route={preview.route} {...{data,base,save,focus,original}}
      draft={{signature:preview.signature,save:payload=>save('route',payload,'Route saved.',saved),edit:editPreview}}
      updateDraft={result=>{
        remember(result===original ? null : original || preview)
        display(result)
      }}/>
  </Panel>
  const fields = {base,save,data}
  const resume = seed?.restarts?.find(r=>r.after===done.length)
  return <Panel title={seed&&!duplicate?'Edit remaining route':'Plan My Route'} className="visit-planner"
    action={<Button onClick={cancel}>Cancel</Button>}>
    <div className="visit-stack" inert={generating?'':undefined}>
      {done.length>0 && <p>{done.length} completed stops locked. Continue from {title(resume || done.at(-1))}.</p>}
      <div className="visit-workbench">
        {map}
        <fieldset disabled={generating} className="visit-stack visit-controls" onChange={touch}>
          <section className="visit-group">
            <h3><MapPin size={18}/>Start and finish</h3>
            {done.length ? <StopLabel row={start}/> : <Location label="Starting" value={start} set={p=>{touch();from(p)}} {...fields}/>}
            <Location label="Ending" value={end} set={p=>{touch();to(p)}} {...fields}/>
            <small>Confirm each US Census match. Your profile stays unchanged.</small>
          </section>
          <section className="visit-group">
            <h3><ListPlus size={19}/>Destinations <span>{active.length-done.length} added</span></h3>
            {recovery.pending && <Recover {...{recovery,stops,append}} stores={data.stores}/>}
            {recovery.failure && <p role="alert">Could not save the store list on this device.</p>}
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
              <VisitFinder stores={data.stores} existing={all} {...{base,start,append,onExpired}}/>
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
          </section>
          <section className="visit-group">
            <h3><Route size={18}/>Route options</h3>
            <div className="visit-entry">
              <label>Route preference<select aria-label="Route preference" value={mode} onChange={e=>prefer(e.target.value)}>
                {Object.entries(preferences).map(([value,[text]])=><option key={value} value={value}>{text}</option>)}
              </select></label>
              <Hint title="Route preference" topic={Object.values(preferences).map(([name,help])=>name+' · '+help)}/>
            </div>
            <small>{preferences[mode][1]}</small>
            {!seed && <RouteDefaults {...{data,mode,recovery}}/>}
            {(data.road_available || road) && <label className="visit-option"><input type="checkbox" checked={road}
              onChange={e=>setRoad(e.target.checked)}/>Use road estimates · Sends trip coordinates to the configured OSRM server</label>}
            <details><summary>Route name, date &amp; travel speed · {day}</summary>
              <div className="visit-fields">
                <label>Route name<input maxLength={100} placeholder={'Visits · '+day} value={name} onChange={e=>rename(e.target.value)}/></label>
                <label>Planned date<input type="date" value={day} onChange={e=>date(e.target.value)}/></label>
                {!road && <label>Planning speed (mph)<input type="number" min="1" max="80" value={speed} onChange={e=>pace(e.target.value)}/></label>}
              </div>
            </details>
          </section>
          {warn && <p role="alert">{warn}</p>}
          <Button variant="primary" icon={Route} onClick={generate}>{generating?'Generating…':seed&&!duplicate?'Save remaining route':'Generate Route'}</Button>
        </fieldset>
      </div>
      <div className="visit-actions">
        <strong>{active.length-done.length} upcoming {active.length-done.length===1?'stop':'stops'}</strong>
        {!!stops.length && <>
          <Button disabled={movable.length<2} onClick={()=>reorder([...movable].reverse())}>Reverse</Button>
          <Button onClick={()=>{touch();prefer('recommended')}}>Restore recommended</Button>
          <Button onClick={()=>{if(window.confirm('Clear all upcoming and skipped destinations? Completed stops will be kept.')) arrange([])}}>Clear route</Button>
        </>}
      </div>
      {!!stops.length && <small>{mode==='custom'?'Drag stops or use the arrows to set the visit order.':'Lock a position to keep it during optimization. Moving a stop selects Custom Route.'}</small>}
      {all.map(row=>{
        const i=movable.indexOf(row)
        return <div key={keyFor(row)} id={'visit-stop-'+keyFor(row)}
          className={'visit-row'+(focus.active===keyFor(row)?' is-focused':'')} draggable={i>=0}
          onDragStart={e=>{drag.current=i;e.dataTransfer.setData('text/plain',String(i))}} onDragOver={e=>e.preventDefault()}
          onDrop={e=>{e.preventDefault();move(drag.current,i);drag.current=null}} onDragEnd={()=>drag.current=null}>
          {i>=0 && <GripVertical size={18} aria-hidden="true"/>}
          <strong>{row.skipped?'–':active.indexOf(row)+1}</strong>
          <button type="button" className="visit-label visit-pin" onClick={()=>focus.locate(row)} disabled={row.skipped}>
            <StopLabel row={row} detail asm={data.asm}/>
          </button>
          {finished(row)?<strong>Completed</strong>:<div className="visit-actions">
            {!row.skipped && <Button icon={row.locked?Lock:Unlock} aria-pressed={!!row.locked}
              aria-label={(row.locked?'Unlock ':'Lock ')+title(row)} onClick={()=>arrange(stops.map(s=>s===row?{...s,locked:!s.locked}:s))}>
              {row.locked?'Locked':'Lock'}</Button>}
            {[[-1,ArrowUp,'up'],[1,ArrowDown,'down']].map(([offset,icon,direction])=>
              <Button key={direction} icon={icon} aria-label={'Move '+title(row)+' '+direction} disabled={i<0 || !movable[i+offset]} onClick={()=>move(i,i+offset)}/>)}
            <Button disabled={row.locked} aria-label={(row.skipped?'Restore ':'Skip ')+title(row)} onClick={()=>arrange(stops.map(s=>s===row?{...s,skipped:!s.skipped}:s))}>
              {row.skipped?'Restore skipped':'Skip'}</Button>
            <Button icon={Trash2} disabled={row.locked} aria-label={'Remove '+title(row)} onClick={()=>arrange(stops.filter(s=>s!==row))}/>
          </div>}
        </div>
      })}
    </div>
  </Panel>
}
