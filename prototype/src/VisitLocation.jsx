import React, {useRef, useState} from 'react'
import {Button} from './ui'
import {post} from './live'
import {address, title} from './visitLookup'

export function StopLabel({row, asm, detail=false}) {
  return <div className="visit-label"><strong>{title(row)}</strong>
    <span>{address(row)}</span>
    {detail && <small>{row.store_id ? 'ASM · '+asm+' · ' : 'Custom destination · '}
      {row.latitude == null ? 'Missing coordinates' : [row.latitude,row.longitude].map(n=>n.toFixed(5)).join(', ')}</small>}
  </div>
}

export function Location({label, value, set, data, base, save, initial='', destination=false}) {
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
      {!destination && <select aria-label={end?'Finish':label==='Resume'?'Resume from':'Start'} value={kind} onChange={e=>change(e.target.value)}>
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
      {!destination && !saved && save && <Button onClick={()=>save('place',value,'Location saved privately.')}>Save location</Button>}
    </div>}
    {!ready && !['same','last'].includes(kind) && <div className="visit-actions">
      {(error || destination) && <Button disabled={pending || !addressText.trim()} onClick={()=>find(addressText)}>Find address</Button>}
      <details><summary>Enter coordinates privately</summary>
        <label>{label} coordinates<input placeholder="41.50, -81.69" value={coords} onChange={e=>enter(e.target.value)}/></label>
        <Button onClick={coordinates}>Use coordinates</Button>
      </details>
    </div>}
    {(destination || ready && !saved && save) && <label>{destination?'Destination name':label+' location name'}
      <input maxLength={100} value={name} onChange={e=>{
        rename(e.target.value)
        if (ready) set({...value,label:e.target.value.trim() || 'Custom address'})
      }} placeholder={destination?'Warehouse':'Optional'}/></label>}
  </div>
}
