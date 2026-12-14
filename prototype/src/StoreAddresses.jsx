import React,{useEffect,useState} from 'react'
import {Button,Panel,Select} from './ui'
import {post} from './live'
import './gps.css'

const groups=['Reliable','Review','Conflict','No result','Pending']
const formatted=c=>[c.address,c.city,'OH '+c.zip].filter(Boolean).join(', ')+(c.historical?' · '+c.historical+' (historical)':'')

export default function StoreAddresses({workspace,onSaved,onExpired}){
  const base='workspaces/'+workspace+'/gps/'
  const [rows,setRows]=useState([])
  const [selection,select]=useState({})
  const [group,filter]=useState('All')
  const [query,search]=useState('')
  const [busy,setBusy]=useState(true)
  const [message,tell]=useState('')
  const [page,turn]=useState(0)
  const [names,includeNames]=useState(false)
  const [confirm,ask]=useState(false)
  const pending=rows.filter(r=>r.status==='Pending')
  const reliable=rows.filter(r=>r.status==='Reliable')
  const count=Object.keys(selection).length
  const visible=rows.filter(r=>(group==='All'||group===r.status)&&
    [r.number,r.name,r.city,...r.choices.map(formatted)].join(' ').toLowerCase().includes(query.toLowerCase()))
  async function load(){setRows(await post(base+'addresses'));turn(0)}
  async function run(fn){
    setBusy(true);tell('');ask(false)
    try{await fn()}catch(e){if(e.status===401)onExpired();else tell(e.message)}
    finally{setBusy(false)}
  }
  useEffect(()=>{run(load)},[workspace])
  function lookup(){
    run(async()=>{
      try{
        for(let i=0;i<pending.length;i+=20){
          tell('Checking store coordinates · '+i+' of '+pending.length)
          await post(base+'lookup',{ids:pending.slice(i,i+20).map(r=>r.id)})
        }
        tell('Lookup complete. Check the proposed streets before saving.')
        filter('All')
      }finally{await load()}
    })
  }
  function save(){
    run(async()=>{
      const data=await post(base+'approve',{confirm:true,selections:Object.fromEntries(Object.entries(selection).map(([id,v])=>[id,{...v,name:names}]))})
      tell(data.saved+' store addresses saved.');select({});onSaved();await load()
    })
  }
  function choose(r,value){
    const next={...selection}
    if(value==='')delete next[r.id]
    else next[r.id]={index:Number(value),version:r.version}
    select(next);ask(false)
  }
  return <div className="gps"><Panel title="Find missing store addresses"
    subtitle="Ohio LBRS · Only company store coordinates are sent. Saved street addresses and coordinates stay unchanged.">
    <p>Reliable suggestions are within 25 m and have supporting Verizon or historical facility records. Nearby competitors and postal conflicts go to review. Confirm the street belongs to the business before saving.</p>
    <div className="gps-flex">
      {pending.length>0&&<Button disabled={busy} variant="primary" onClick={lookup}>Find {pending.length} missing addresses</Button>}
      {!!reliable.length&&<Button disabled={busy} onClick={()=>{
        select({...selection,...Object.fromEntries(reliable.map(r=>[r.id,{index:0,version:r.version}]))});ask(false)
      }}>Select all {reliable.length} reliable matches</Button>}
      {count>0&&<><Button disabled={busy} onClick={()=>{select({});ask(false)}}>Clear selection</Button>
        <Button disabled={busy} variant="primary" onClick={()=>ask(true)}>Review &amp; save ({count})</Button></>}
    </div>
    {rows.some(r=>r.suggested)&&<label><input type="checkbox" checked={names} onChange={e=>{includeNames(e.target.checked);ask(false)}}/>Also fill blank business names from the shown Verizon geofence labels</label>}
    {confirm&&<div className="gps-warning">Apply {count} selected street addresses across all pages to Stores? {names?'Blank business names will also be filled.':'Only blank postal fields will be filled.'} Existing locality details take priority.
      <div className="gps-flex"><Button onClick={save}>Confirm {count} addresses</Button><Button onClick={()=>ask(false)}>Cancel</Button></div></div>}
    <p role="status">{message||(busy?'Loading addresses…':rows.length?rows.length+' stores have coordinates and no street address.':'No missing streets for stores with coordinates.')}</p>
    {rows.length>0&&<>
      <div className="gps-form">
        <Select label="Review group" value={group} onChange={v=>{filter(v);turn(0)}} options={['All',...groups].map(value=>({
          value,label:value+' ('+rows.filter(r=>value==='All'||r.status===value).length+')'}))}/>
        <label>Search stores and streets<input type="search" value={query} onChange={e=>{search(e.target.value);turn(0)}}/></label>
      </div>
      {visible.slice(page*20,page*20+20).map(r=><div key={r.id} className="gps-suggestion">
        <div><b>{r.name||'Store'} #{r.number}</b> {[r.city,r.state,r.zip].filter(Boolean).join(' ')}
          <small>{r.suggested?'Name from Verizon · ':''}{r.status} · {r.reason}</small></div>
        {r.choices.length>0&&!(r.status==='Conflict'&&r.reason.startsWith('City'))?<label>Proposed address
          <select disabled={busy} aria-label={'Address for store '+r.number} value={selection[r.id]?.index??''} onChange={e=>choose(r,e.target.value)}>
            <option value="">Leave unchanged</option>
            {r.choices.map((c,i)=><option key={i} value={i}>{formatted(c)} · {c.meters} m</option>)}
          </select>
          <small>{formatted(r.choices[selection[r.id]?.index??0])} · {r.choices[selection[r.id]?.index??0].meters} m</small>
        </label>:<small>{r.status==='Pending'?'Ready for lookup':r.choices.length?formatted(r.choices[0])+' · Check postal details in Stores.':'Enter a verified street in Stores.'}</small>}
      </div>)}
      <div className="gps-flex"><Button disabled={!page} onClick={()=>turn(page-1)}>Previous stores</Button>
        {visible.length} results · Page {page+1} of {Math.max(1,Math.ceil(visible.length/20))}
        <Button disabled={(page+1)*20>=visible.length} onClick={()=>turn(page+1)}>Next stores</Button></div>
    </>}
    <small>Source · <a href="https://www.arcgis.com/home/item.html?id=c1991902e44941a0a2535e86d6e43021" target="_blank" rel="noreferrer">State of Ohio LBRS Address Points</a>. Nearby addresses are estimates. <a href="https://services.arcgis.com/cJ9YHowT8TU7DUyn/arcgis/rest/services/UST_Finder_Feature_Layer_2/FeatureServer/0" target="_blank" rel="noreferrer">EPA facility names from 2018–2019</a> may have changed.</small>
  </Panel></div>
}
