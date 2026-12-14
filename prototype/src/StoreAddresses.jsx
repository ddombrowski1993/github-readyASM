import React,{useEffect,useState} from 'react'
import {Button,Panel} from './ui'
import {post} from './live'
import {useEnabled} from './availability'
import GeographicMap,{located} from './GeographicMap'
import './gps.css'

const groups=['Reliable','Suggested','Review','Conflict','No result','Pending']
const groupFor=r=>r.status==='Review'&&r.recommended?'Suggested':r.status
const formatted=c=>[c.address,c.city,'OH '+c.zip].filter(Boolean).join(', ')

function AddressComparison({row,chosen,choose,busy,showMap,toggleMap}){
  const maps=useEnabled()('Areas & Maps')
  const choices=row.choices
  const markers=[{id:'store',store_number:row.number,latitude:row.latitude,longitude:row.longitude,caption:'Saved store coordinates'},
    ...choices.map((c,i)=>({...c,id:i+1,store_number:row.number,caption:formatted(c)}))].filter(located)
  const [expanded,expand]=useState(false)
  const showAll=expanded||showMap||!row.recommended||chosen>0
  return <section className="address-record">
    <header><div><strong>{row.name||'Store'} #{row.number}</strong> {[row.city,row.state,row.zip].filter(Boolean).join(' ')}
      {row.suggested&&<small> · Name from {row.name_source}</small>}</div>
      <span className={'address-state '+groupFor(row)}>{groupFor(row)}</span></header>
    <p>{row.reason}</p>
    {choices.length===0&&row.status!=='Pending'&&<small>Check the store record for a verified street.</small>}
    {choices.map((c,i)=>i>0&&!showAll?null:<label className={'address-option'+(chosen===i?' chosen':'')} key={i}>
      <input type="radio" name={'street-'+row.id} disabled={busy||c.blocked} checked={chosen===i}
        onChange={()=>choose(row,i)}/>
      <span><b>{i+1} · {formatted(c)}</b>
        {c.retailer&&<small>{c.directory_only?'Retailer map point':'USDA listing'} · {c.retailer} · {c.retailer_meters} m from the store</small>}
        {c.brand&&!c.number_match&&!c.number_conflict&&<small>Public numbering differs or is unavailable. Keep store #{row.number}.</small>}
        <small>{c.blocked?'Check city, state and ZIP in Stores':c.number_conflict?'Store number conflict':c.mismatch?'Business name conflict':
          c.evidence.join(' · ')||'Distance only'}</small>
      </span>
      <span>{c.meters} m</span>
    </label>)}
    <div className="gps-flex">
      {row.recommended&&choices.length>1&&!showMap&&!(chosen>0)&&<Button onClick={()=>expand(!expanded)}>
        {expanded?'Hide alternatives':'Compare '+choices.length+' addresses'}</Button>}
      {maps&&markers.length>1&&<Button aria-expanded={showMap} onClick={toggleMap}>{showMap?'Close map':'Compare on map'}</Button>}
      {chosen!=null&&<Button disabled={busy} onClick={()=>choose(row,'')}>Leave unchanged</Button>}
    </div>
    {maps&&showMap&&markers.length>1&&<>
      <p>S marks the saved store. Numbers match the addresses above. Select a marker to see its details.</p>
      <GeographicMap title={'Address comparison for store '+row.number} stores={markers} fitKey={row.id}
        describe={r=>[r.caption,r.meters!=null?r.meters+' m from store':null,r.retailer]}
        numberFor={r=>r.id==='store'?'S':r.id} routeColors={[]} colorFor={r=>r.id==='store'?'#163854':'#08785d'}/>
    </>}
  </section>
}

export default function StoreAddresses({workspace,onSaved,onExpired}){
  const base='workspaces/'+workspace+'/gps/'
  const [rows,setRows]=useState([])
  const [chains,setChains]=useState(false)
  const [selection,select]=useState({})
  const [group,filter]=useState('All')
  const [query,search]=useState('')
  const [busy,setBusy]=useState(true)
  const [message,tell]=useState('')
  const [page,turn]=useState(0)
  const [names,includeNames]=useState(false)
  const [confirm,ask]=useState(false)
  const [map,setMap]=useState(null)
  const [selectedOnly,restrict]=useState(false)
  const upgrade=rows.filter(r=>r.upgrade)
  const pending=rows.filter(r=>r.status==='Pending')
  const reliable=rows.filter(r=>r.status==='Reliable')
  const count=Object.keys(selection).length
  const visible=rows.filter(r=>(!selectedOnly||selection[r.id])&&(group==='All'||group===groupFor(r))&&
    [r.number,r.name,r.city,...r.choices.flatMap(c=>[formatted(c),c.retailer])].join(' ').toLowerCase().includes(query.toLowerCase()))
  async function load(){
    const {rows:data,chains:mode}=await post(base+'addresses',{with_mode:true})
    setChains(mode)
    setRows(data.sort((a,b)=>groups.indexOf(groupFor(a))-groups.indexOf(groupFor(b))||a.number.localeCompare(b.number)))
    turn(0);setMap(null)}
  async function run(fn){
    setBusy(true);tell('');ask(false)
    try{await fn()}catch(e){if(e.status===401)onExpired();else tell(e.message)}
    finally{setBusy(false)}
  }
  useEffect(()=>{run(load)},[workspace])
  function switchMode(){
    run(async()=>{
      tell('Checking store listings…')
      await post(base+'chains',{enabled:!chains})
      await load()
      filter('All');search('');restrict(false);includeNames(false)
      tell(chains?'Standard matching restored.':'Speedway and 7-Eleven matching enabled. Review the results below.')
    })
  }
  function lookup(improve=false){
    const batch=improve?upgrade:pending
    run(async()=>{
      try{
        for(let i=0;i<batch.length;i+=20){
          tell('Checking store coordinates · '+i+' of '+batch.length)
          await post(base+'lookup',{ids:batch.slice(i,i+20).map(r=>r.id),upgrade:improve})
        }
        tell('Lookup complete. Check the proposed streets before saving.')
        filter('All')
      }finally{await load()}
    })
  }
  function save(){
    run(async()=>{
      const data=await post(base+'approve',{confirm:true,selections:Object.fromEntries(Object.entries(selection).map(([id,v])=>[id,{...v,name:names}]))})
      tell(data.saved+' store addresses saved.');select({});restrict(false);onSaved();await load()
    })
  }
  function choose(r,value){
    const next={...selection}
    if(value==='')delete next[r.id]
    else next[r.id]={index:Number(value),version:r.version}
    select(next);ask(false);if(selectedOnly)turn(0)
  }
  return <div className="gps"><Panel title="Find missing store addresses"
    subtitle="Ohio LBRS · Only company store coordinates are sent. Saved street addresses and coordinates stay unchanged.">
    <div className="gps-editor">
      <b>{chains?'Speedway and 7-Eleven matching is on':'Are all your stores Speedway or 7-Eleven?'}</b>
      <p>{chains?'This workspace checks both chains when you look up new stores. A public listing can use a different number. Your store numbers stay unchanged.':
        'Check both chains beyond the nearest street addresses. This applies to this workspace and leaves saved addresses unchanged.'}</p>
      <Button variant={chains?'secondary':'primary'} disabled={busy||count>0} onClick={switchMode}>
        {chains?'Use standard matching':'Match Speedway & 7-Eleven'}
      </Button>
      {count>0&&<small>Clear or save your selections before switching.</small>}
    </div>
    <p>Reliable matches have supporting records and can be selected together. Suggested addresses need a manual check. Review and Conflict show competing or incomplete evidence.</p>
    <div className="gps-flex">
      {upgrade.length>0&&<Button disabled={busy||count>0} variant="primary" onClick={()=>lookup(true)}>Check business listings ({upgrade.length})</Button>}
      {pending.length>0&&<Button disabled={busy||count>0} variant="primary" onClick={()=>lookup()}>Find {pending.length} missing addresses</Button>}
      {!!reliable.length&&<Button disabled={busy} onClick={()=>{
        select({...Object.fromEntries(reliable.map(r=>[r.id,{index:0,version:r.version}])),...selection});ask(false)
      }}>Select all {reliable.length} reliable matches</Button>}
      {count>0&&<><Button disabled={busy} onClick={()=>{select({});restrict(false);ask(false);turn(0)}}>Clear selection</Button>
        <Button disabled={busy} variant="primary" onClick={()=>{restrict(true);search('');filter('All');turn(0);ask(true)}}>Review &amp; save ({count})</Button></>}
    </div>
    {upgrade.length>0&&<small>Run the business check once to update older results with retailer listings and map positions. Clear selections before updating.</small>}
    {rows.some(r=>r.suggested)&&<label><input type="checkbox" checked={names} onChange={e=>{includeNames(e.target.checked);ask(false)}}/>Also fill blank business names from the suggested names shown for first choices</label>}
    {confirm&&<div className="gps-warning">Apply {count} selected street addresses across all pages to Stores? {rows.filter(r=>selection[r.id]&&(r.status!=='Reliable'||selection[r.id].index!==0)).length} manual choices included. {names?'Blank business names will also be filled.':'Only blank postal fields will be filled.'} Existing locality details take priority.
      <div className="gps-flex"><Button onClick={save}>Confirm {count} addresses</Button><Button onClick={()=>ask(false)}>Cancel</Button></div></div>}
    <p role="status">{message||(busy?'Loading addresses…':rows.length?rows.length+' stores have coordinates and no street address.':'No missing streets for stores with coordinates.')}</p>
    {rows.length>0&&<>
      <div className="gps-nav">{['All',...groups].map(g=>{
        const n=rows.filter(r=>g==='All'||groupFor(r)===g).length
        return n>0&&<button key={g} aria-pressed={group===g} onClick={()=>{filter(g);turn(0)}}>{g} ({n})</button>
      })}</div>
      {(count>0||selectedOnly)&&<label><input type="checkbox" checked={selectedOnly} onChange={e=>{restrict(e.target.checked);turn(0)}}/>Show selected addresses only</label>}
      <div className="gps-form">
        <label>Search stores and streets<input type="search" value={query} onChange={e=>{search(e.target.value);turn(0)}}/></label>
      </div>
      {visible.slice(page*20,page*20+20).map(r=><AddressComparison key={r.id} row={r} busy={busy}
        chosen={selection[r.id]?.index} choose={choose} showMap={map===r.id} toggleMap={()=>setMap(map===r.id?null:r.id)}/>)}
      <div className="gps-flex"><Button disabled={!page} onClick={()=>turn(page-1)}>Previous stores</Button>
        {visible.length} results · Page {page+1} of {Math.max(1,Math.ceil(visible.length/20))}
        <Button disabled={(page+1)*20>=visible.length} onClick={()=>turn(page+1)}>Next stores</Button></div>
    </>}
    <small>Sources · <a href="https://www.fna.usda.gov/snap/retailer-locator" target="_blank" rel="noreferrer">USDA retailer listings</a> and <a href="https://www.arcgis.com/home/item.html?id=c1991902e44941a0a2535e86d6e43021" target="_blank" rel="noreferrer">State of Ohio LBRS Address Points</a>. Nearby addresses are estimates. <a href="https://services.arcgis.com/cJ9YHowT8TU7DUyn/arcgis/rest/services/UST_Finder_Feature_Layer_2/FeatureServer/0" target="_blank" rel="noreferrer">EPA facility names from 2018–2019</a> may have changed.</small>
  </Panel></div>
}
