import React from 'react'
import {Measures,Breakdown,Insight,Tokens,count,percent,periodRange,periods,jumpTo} from './Analytics'
import {Button,Select} from './ui'
import {Hint} from './ContextHelp'
import {metrics} from './contextTopics'

const extraFields = {presence:'Source',stores:'Store',categories:'Category',services:'Service',created_month:'Created',
  date_quality:'Created date'}
const presence = [{value:'',label:'All tracked orders'},{value:'latest',label:'Latest upload only'},
  {value:'retained',label:'Absent from latest upload'}]

export function OrderScope({filters,query,fields,clear,remove}) {
  const items = query ? [['Search · '+query,()=>remove('q')]] : []
  for(const [key,values] of Object.entries(filters)) {
    if(key==='presence' && values==='latest' && !items.length && Object.values(filters).flat().filter(Boolean).length===1)continue
    for(const value of (Array.isArray(values)?values:[values])) {
      if(!value)continue
      const label=key==='presence'?presence.find(o=>o.value===value)?.label:value
      items.push([(fields[key]||extraFields[key])+' · '+label,()=>remove(key,value)])
    }
  }
  return <Tokens items={items} clear={clear}/>
}

export default function OrderSummary({data,filters,drill,visit,scope,blocked,back,latestClosures,grouping}) {
  const {latest,selection:s,total}=data
  const status=Object.fromEntries(data.statuses.map(row=>[row.status,row.total]))
  const statusDrill=names=>drill({normalized_status:names.filter(n=>status[n])},true)
  const records=()=>visit('explorer')
  const selectStatus=(title,name=title)=>({title,value:status[name]||0,action:status[name]?()=>statusDrill([name]):undefined})
  const period = filters.created_start||filters.created_end||filters.date_quality||filters.created_month
  const label=filters.date_quality?'Missing date':filters.created_month||
    (period?[filters.created_start||'Earliest',filters.created_end||'Latest'].join(' – '):'All dates')
  const days=s.oldest_open && latest ? Math.round((Date.parse(latest.uploaded_at.slice(0,10))-Date.parse(s.oldest_open))/86400000) : null
  const file=latest?.uploaded_at?.replace('T',' ').slice(0,16)
  const rankings=s.rankings
  function changeDates(value){
    if(value==='Custom'){records();requestAnimationFrame(()=>document.querySelector('#order-explorer input[type=date]')?.focus());return}
    const [created_start,created_end]=periodRange(value,new Date().toLocaleDateString('sv-SE'))
    drill({created_start,created_end,created_month:'',date_quality:''})
  }
  function group(key,name,field,prefix) {
    return {name,rows:rankings[key],prefix,note:'Top groups by ticket count',
      open:value=>drill({[field]:[value]},true)}
  }
  const workTypes = new Map()
  for(const r of data.work_types)workTypes.set(r.work_type_group,(workTypes.get(r.work_type_group)||0)+r.total)
  return <div className="bi-box">
    <div className="bi-caption">
      <span><b>{filters.presence?presence.find(p=>p.value===filters.presence).label:'All tracked orders'}</b> · {label==='All dates'?'All creation dates':'Created · '+label}</span>
      {latest?<span>{latest.original_filename} · Imported {file} UTC · {count(latest.work_order_count)} orders from {count(latest.row_count)} rows</span>:<span>Upload date unavailable</span>}
    </div>
    {scope}
    {blocked && <p role="status">Apply or clear your draft in Work Order Explorer before changing the scope.</p>}
    {total>0 ? <>
      <Measures items={[
        {title:'Total work orders',value:total,note:count(s.stores)+' unique stores',action:records},
        {...selectStatus('Open'),tone:'watch',note:'Reported open'},
        {...selectStatus('In progress','In Progress'),note:'Reported active'},
        {...selectStatus('Completed'),tone:'good',note:'Reported closed'},
        {title:'Completion',tone:'good',value:percent(s.completed,total),note:count(s.completed)+' of '+count(total),ratio:s.completed/total,
          help:['Completed orders divided by all matching orders, including canceled and unclassified tickets. Technician reports use the same denominator.','21'],action:records},
        {...selectStatus('Canceled'),note:count(status.Other||0)+' other status'}
      ]}/>
      {s.outstanding>0 && <Insight action={()=>statusDrill(['Open','In Progress'])} label="See outstanding">
        <b>{count(s.outstanding)} outstanding</b> across {count(s.affected)} identified {s.affected===1?'store':'stores'} · Open and in progress
      </Insight>}
      <div className="bi-caption">
        {s.retained>0 && <span>{count(s.retained)} absent from the latest file. Last known status shown.
          {!filters.presence && <button className="bi-link" onClick={()=>drill({presence:'latest'})}>Use latest only</button>}</span>}
        {s.undated>0 && <button className="bi-link" onClick={()=>drill({date_quality:'undated'},true)}>{s.undated} missing a creation date</button>}
        {s.unlocated>0 && <span>{s.unlocated} without a store</span>}
        {status.Other>0 && <button className="bi-link" onClick={()=>statusDrill(['Other'])}>Review {status.Other} other status</button>}
        {s.oldest_open && <button className="bi-link" onClick={()=>drill({created_start:s.oldest_open,created_end:s.oldest_open,created_month:'',
          normalized_status:['Open','In Progress'].filter(n=>status[n])},true)}>
          Oldest outstanding · {s.oldest_open}{days>=0 && days!=null?' · '+days+' calendar days at upload':''}</button>}
        {s.recurring>0 && <span>{s.recurring} stores with multiple tickets</span>}
      </div>
    </>:<p role="status">{data.overview.total?'No work orders match this selection. Clear a filter or choose a wider period.':'No work orders are available. Upload a baseline workbook to start tracking changes.'}</p>}
    <div className="bi-tools">
      <Select label="Creation period" value={period?'range':''} options={[{value:'',label:'All dates'},
        ...periods,{value:'Custom',label:'Custom dates…'},...(period?[{value:'range',label:filters.created_month||label}]:[])]} onChange={changeDates}/>
      <Select label="Record source" value={filters.presence||''} options={presence} onChange={presence=>drill({presence})}/>
      <Select label="Add technician" value="" options={[{value:'',label:filters.pm_technician?.length?'Select another…':'All technicians'},
        ...data.facets.pm_technician.filter(n=>!filters.pm_technician?.includes(n))]}
        onChange={name=>name&&drill({pm_technician:[...filters.pm_technician||[],name]})}/>
      <Button onClick={records}>Filters & records</Button>
      {back && <Button onClick={back}>Previous selection</Button>}
    </div>
    {total>0 && <div className="bi-pair">
        <Breakdown title="Workload" grouping={grouping} groups={[
          group('store_number','Stores','stores','Store '),group('category','Categories','categories'),
          group('pm_technician','Technicians','pm_technician'),group('line_of_service','Service lines','services'),
          {name:'Work types',rows:[...workTypes].map(([name,total])=>({name,total})),open:name=>drill({work_type_group:[name]},true)}
        ]}/>
        <Breakdown title="Orders by creation month" groups={[{name:'Month',rows:s.months.slice().reverse(),
          note:'Imported tickets · '+(s.first?s.first+' to '+s.last+' · ':'')+'Months may be partial',open:created_month=>drill({created_month},true)}]}
          empty="No valid creation dates in this selection."/>
      </div>}
    <div className="bi-caption">
      <span>Workspace history · {count(data.overview.total)} tracked orders</span>
      <div className="hint-action">{latest?.validation_status==='Imported' && data.overview.closed_latest>0?
        <button className="bi-link" onClick={latestClosures}>Closed since last upload · {count(data.overview.closed_latest)}</button>:
        <span>Closed since last upload · {latest?.validation_status==='Imported'?'0':'Unavailable'}</span>}
        <Hint title="Closed since last upload" topic={metrics['Closed since last upload']}/>
      </div>
      <button className="bi-link" onClick={()=>visit('duration')}>Duration review</button>
      <button className="bi-link" onClick={()=>visit('categories')}>Category analysis</button>
      <button className="bi-link" onClick={()=>visit('technicians')}>Technician breakdown</button>
    </div>
    <small className="bi-note">Creation dates use the source clock. Age uses the UTC upload date. Technician names are workbook labels and can represent more than one person.</small>
  </div>
}
