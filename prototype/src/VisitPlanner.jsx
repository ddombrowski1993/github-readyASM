import React, {useMemo, useRef, useState} from 'react'
import {ArrowDown, ArrowUp, GripVertical, LocateFixed, Trash2} from 'lucide-react'
import {Button, Panel} from './ui'
import {post} from './live'
import {address, title, finished, keyFor, localNow, lookup} from './visitLookup'

export function StopLabel({row, asm, detail=false}) {
  return <div className="visit-label"><strong>{title(row)}</strong>
    <span>{address(row)}</span>
    {detail && <small>{row.store_id && 'ASM · '+asm+' · '}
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

function Location({label, value, set, data, base, save, allowLast=false, destination=false}) {
  const saved = data.places.find(p=>p.place.label===value?.label && p.place.latitude===value?.latitude && p.place.longitude===value?.longitude)
  const [kind, choose] = useState(()=>typeof value==='string'?value:saved?'p'+saved.id:destination?'destination':
    value?.label==='Home'?'home':value?.label==='Hotel'?'hotel':value?'custom':'')
  const [addressText, type] = useState(value?.address || '')
  const [name, rename] = useState(value?.label || '')
  const [coords, enter] = useState('')
  const [pending, wait] = useState(false)
  const [match, suggest] = useState(null)
  const [error, fail] = useState('')
  const ready = value && typeof value==='object'
  const manual = ['custom','home','hotel','destination'].includes(kind)
  function change(next) {
    fail(''); suggest(null); choose(next); enter('')
    const label = {home:'Home',hotel:'Hotel',current:'Current location'}[next] || ''
    const target = data.places.find(p=>'p'+p.id===next)?.place
    type(next==='home'?data.home || '':target?.address || '')
    rename(target?.label || label)
    set(target || (['same','last'].includes(next)?next:null))
  }
  function confirm(point) {
    const place = {address:point.display_name || addressText, label:name.trim() || 'Custom address',
      latitude:point.latitude, longitude:point.longitude}
    fail(''); suggest(null); set(place)
  }
  async function find() {
    fail(''); wait(true)
    try {
      if (kind==='current') {
        if (!navigator.geolocation) throw Error('Location is unavailable. Enter an address instead.')
        const point = await new Promise((resolve,reject)=>navigator.geolocation.getCurrentPosition(resolve,reject,{timeout:12000}))
        confirm(point.coords)
      } else {
        suggest(await post(base+'/locate',{address:addressText}))
      }
    } catch(e) { fail(e.message || 'Location unavailable. Choose a different starting point.') }
    finally { wait(false) }
  }
  function coordinates() {
    const numbers = coords.trim().split(/[,\s]+/).map(Number)
    const [latitude,longitude] = numbers
    if (numbers.length!==2 || !numbers.every(Number.isFinite) || Math.abs(latitude)>90 || Math.abs(longitude)>180 || (!latitude&&!longitude)) {
      fail('Enter latitude and longitude, for example 41.50, -81.69.')
    } else confirm({latitude,longitude})
  }
  return <div className="visit-stack">
    {!destination && <label>{label}<select aria-label={label} value={kind} disabled={pending} onChange={e=>change(e.target.value)}>
      <option disabled value="">Choose a location</option>
      {allowLast && <><option value="same">Return to start</option><option value="last">Finish at last stop</option></>}
      {data.places.map(p=><option value={'p'+p.id} key={p.id}>{p.place.label} · {p.place.address || 'Saved location'}</option>)}
      <option value="home">Home / base</option><option value="hotel">Hotel</option><option value="custom">Custom address</option>
      {!allowLast && <option value="current">Current location</option>}
    </select></label>}
    {ready ? <>
      <StopLabel row={value} detail/>
      <div className="visit-actions">
        {!kind.startsWith('p') && <Button onClick={()=>{ set(null); suggest(null) }}>Change location</Button>}
        {!destination && !saved && <Button onClick={()=>save('place',value,'Location saved privately.')}>Save location</Button>}
      </div>
    </> : manual ? <>
      <label>{destination?'Destination name':'Location name'}<input maxLength={100} value={name} disabled={pending}
        onChange={e=>rename(e.target.value)} placeholder={destination?'Warehouse':'My base'}/></label>
      <label>{label} address<input value={addressText} maxLength={400} disabled={pending}
        placeholder="Street, city, state, ZIP" onChange={e=>{type(e.target.value); suggest(null)}}/></label>
      <div className="visit-actions">
        <Button disabled={pending || !addressText.trim()} onClick={find}>Find address</Button>
        <small>Sends this address to US Census for lookup.</small>
      </div>
      {match && <div className="visit-box">
        <StopLabel row={{label:'Check match',address:match.display_name,...match}} detail/>
        <Button onClick={()=>confirm(match)}>Use this match</Button>
      </div>}
      <details><summary>Enter coordinates privately</summary>
        <label>{label} coordinates<input placeholder="41.50, -81.69" value={coords} onChange={e=>enter(e.target.value)}/></label>
        <Button disabled={pending} onClick={coordinates}>Use coordinates</Button>
      </details>
    </> : kind==='current' && <Button icon={LocateFixed} disabled={pending} onClick={find}>Use current location</Button>}
    {pending && <p role="status">Finding location…</p>}
    {error && <p role="alert">{error}</p>}
  </div>
}

export function VisitPlanner({data, base, save, seed, duplicate, dirty, open, cancel}) {
  const done = duplicate ? [] : seed?.stops.filter(finished) || []
  const [stops, update] = useState(()=>seed?.stops.filter(s=>duplicate || !finished(s)).map(s=>
    duplicate ? {...s,visit_id:null,arrived:false,skipped:false} : s) || [])
  const [name, rename] = useState(duplicate?'Copy of '+seed.name:seed?.name || '')
  const [day, date] = useState(duplicate?localNow().day:seed?.day || localNow().day)
  const [start, from] = useState(seed?.start || data.places[0]?.place || null)
  const [end, to] = useState(seed?.end || 'same')
  const [mode, prefer] = useState(seed?'custom':'recommended')
  const [speed, pace] = useState(seed?.speed || 35)
  const [raw, type] = useState('')
  const [extra, destination] = useState(null)
  const [extraKey, reset] = useState(0)
  const [warn, warning] = useState('')
  const drag = useRef(null)
  const index = useMemo(()=>lookup(data.stores),[data.stores])
  const parsed = useMemo(()=>index.parse(raw,[...done,...stops]),[index,raw,stops,seed])
  const all = [...stops,...parsed.added]
  const blocking = parsed.issues.some(i=>i.reason!=='Already added')
  const touch = () => {dirty(true); warning('')}
  function add(row) {
    touch()
    if ([...done,...all].some(item=>keyFor(item)===keyFor(row))) return warning('Already added.')
    update([...stops,row])
  }
  function arrange(items, custom=false) {
    touch()
    if (custom) prefer('custom')
    update(items)
    type(parsed.issues.map(i=>i.input).join('\n'))
  }
  function move(i,j) {
    if (i==null || i===j || j<0 || j>=all.length) return
    const items = all.slice()
    items.splice(j,0,...items.splice(i,1))
    arrange(items,true)
  }
  function resolve(issue, row) {
    touch()
    const next = parsed.issues.filter(i=>i!==issue)
    update([...all,...(row?[row]:[])])
    type(next.map(i=>i.input).join('\n'))
  }
  function generate() {
    if (blocking) return warning('Resolve or dismiss the flagged entries first.')
    if (!start || !end) return warning('Confirm the start and finish locations.')
    if (!all.length && !done.length) return warning('Add a store or destination first.')
    if (!day || !Number.isInteger(+speed) || +speed<1 || +speed>80) return warning('Choose a date and a speed from 1 to 80 mph.')
    if (extra) return warning('Add the extra destination or clear it first.')
    save('route',{id:duplicate?null:seed?.id,version:seed?.version,name,day,mode,speed:+speed,start,end,
      stops:all.map(s=>s.store_id?{store_id:s.store_id,store_number:s.store_number,skipped:s.skipped}:s)},
      seed&&!duplicate?'Route updated.':'Route saved.',result=>{dirty(false); open(result.id,day)})
  }
  return <Panel title={seed&&!duplicate?'Edit remaining route':'Plan My Route'} className="visit-planner"
    action={<Button onClick={cancel}>Cancel</Button>}>
    <div className="visit-stack" onChange={touch}>
      {done.length>0 && <p>{done.length} completed stops locked. Continue from {title(done.at(-1))}.</p>}
      <div className="visit-fields">
        <label>Store numbers or addresses<textarea aria-label="Store numbers or addresses" value={raw} rows={3} onChange={e=>type(e.target.value)}
          placeholder={'45574, 45575\n12 Lake Road, Dover, OH'} />
          <small>Paste a list. Use a new line for each address.</small>
        </label>
        <StoreSearch data={data} existing={[...done,...all]} select={add}/>
      </div>
      {parsed.issues.map((issue,i)=><div className="visit-warning" key={i}>
        <div className="visit-row"><strong>{issue.reason} · {issue.input}</strong>
          <Button onClick={()=>resolve(issue)}>Dismiss</Button></div>
        {issue.store && <StopLabel row={issue.store} asm={data.asm} detail/>}
        {issue.choices?.map(row=><div className="visit-row" key={row.store_id}>
          <StopLabel row={row} asm={data.asm} detail/>
          <Button disabled={row.latitude==null || [...done,...all].some(s=>s.store_id===row.store_id)}
            onClick={()=>resolve(issue,row)}>Choose {row.store_number}</Button>
        </div>)}
      </div>)}
      <div className="visit-fields">
        {done.length ? <StopLabel row={start}/> : <Location label="Start" value={start} set={p=>{touch();from(p)}} {...{data,base,save}}/>}
        <Location label="Finish" allowLast value={end} set={p=>{touch();to(p)}} {...{data,base,save}}/>
        <label>Route preference<select aria-label="Route preference" value={mode} onChange={e=>prefer(e.target.value)}>
          <option value="recommended">Recommended Round Trip</option><option value="furthest">Furthest First</option>
          <option value="closest">Closest First</option><option value="custom">Custom Route</option>
        </select></label>
      </div>
      <details><summary>Route name, date &amp; travel speed · {day}</summary>
        <div className="visit-fields">
          <label>Route name<input maxLength={100} placeholder={'Visits · '+day} value={name} onChange={e=>rename(e.target.value)}/></label>
          <label>Planned date<input type="date" value={day} onChange={e=>date(e.target.value)}/></label>
          <label>Planning speed (mph)<input type="number" min="1" max="80" value={speed} onChange={e=>pace(e.target.value)}/></label>
        </div>
      </details>
      <details key={extraKey}><summary>Add a non-store destination</summary>
        <Location label="Destination" destination value={extra} set={p=>{touch();destination(p)}} {...{data,base,save}}/>
        <div className="visit-actions"><Button disabled={!extra} onClick={()=>{add(extra);destination(null);reset(extraKey+1)}}>Add destination</Button>
          <Button onClick={()=>{destination(null);reset(extraKey+1)}}>Clear destination</Button></div>
      </details>
      {warn && <p role="alert">{warn}</p>}
      <div className="visit-actions">
        <Button variant="primary" onClick={generate}>{seed&&!duplicate?'Save remaining route':'Generate & save route'}</Button>
        <strong>{all.filter(s=>!s.skipped).length} upcoming {all.filter(s=>!s.skipped).length===1?'stop':'stops'}</strong>
        {!!all.length && <>
          <Button onClick={()=>arrange([...all].reverse(),true)}>Reverse</Button>
          <Button onClick={()=>{touch();prefer('recommended')}}>Restore recommended</Button>
        </>}
      </div>
      {!!all.length && <small>{mode==='custom'?'Drag stops or use the arrows to set the visit order.':'Saving orders your stops automatically. Move a stop to switch to Custom Route.'}</small>}
      {all.map((row,i)=><div key={keyFor(row)} className="visit-row" draggable
        onDragStart={e=>{drag.current=i;e.dataTransfer.setData('text/plain',String(i))}} onDragOver={e=>e.preventDefault()}
        onDrop={e=>{e.preventDefault();move(drag.current,i);drag.current=null}} onDragEnd={()=>drag.current=null}>
        <GripVertical size={18} aria-hidden="true"/><StopLabel row={row} detail asm={data.asm}/>
        <div className="visit-actions">
          {[[-1,ArrowUp,'up'],[1,ArrowDown,'down']].map(([offset,icon,direction])=>
            <Button key={direction} icon={icon} aria-label={'Move '+title(row)+' '+direction} disabled={!all[i+offset]} onClick={()=>move(i,i+offset)}/>)}
          <Button aria-label={(row.skipped?'Restore ':'Skip ')+title(row)} onClick={()=>arrange(all.map(s=>s===row?{...s,skipped:!s.skipped}:s))}>
            {row.skipped?'Restore skipped':'Skip'}</Button>
          <Button icon={Trash2} aria-label={'Remove '+title(row)} onClick={()=>arrange(all.filter(s=>s!==row))}/>
        </div>
      </div>)}
    </div>
  </Panel>
}
