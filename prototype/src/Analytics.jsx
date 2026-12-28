import React, {useState} from 'react'
import {ArrowRight, ChevronRight, X} from 'lucide-react'
import {Hint} from './ContextHelp'
import './analytics.css'

export const count = value => value == null ? '—' : value.toLocaleString(undefined,{maximumFractionDigits:1})
export const percent = (part, total) => total ? count(part / total * 100) + '%' : '—'
export function jumpTo(id) {
  const element = document.getElementById(id)
  if (!element) return
  if (element.tagName === 'DETAILS') element.open = true
  const heading = element.querySelector('summary,h2') || element
  heading.tabIndex = -1
  heading.focus({preventScroll:true})
  element.scrollIntoView({block:'start'})
}

export function Measures({items, className=''}) {
  return <div className={'stats bi-measures '+className}>
    {items.map(({title,value,note,action,tone,help,ratio})=>{
      const Control=action?'button':'div'
      return <div key={title} className={'bi-cell '+(tone||'')}>
        <Control onClick={action}>
          <span>{title}</span>
          <strong>{typeof value==='string'?value:count(value)}{action&&<ChevronRight size={16} aria-hidden/>}</strong>
          <small>{note}</small>
          {ratio!=null && <span className="bi-meter"><i style={{width:ratio*100+'%'}}/></span>}
        </Control>
        {help && <Hint title={title} topic={help}/>}
      </div>
    })}
  </div>
}

export function Insight({children, action, label='View records'}) {
  return <div className="bi-insight"><div>{children}</div>
    {action && <button onClick={action}>{label}<ArrowRight size={15} aria-hidden/></button>}
  </div>
}

export function Tokens({items, clear}) {
  if(!items.length)return null
  return <div className="bi-tokens" role="group" aria-label="Active filters">
    {items.map(([label,remove])=><button key={label} aria-label={'Remove '+label} onClick={remove}>
      <span>{label}</span><X size={14} aria-hidden/></button>)}
    {clear && <button onClick={clear}>Reset all</button>}
  </div>
}

// A common zero baseline. The count and full label remain available without a pointer.
export function Breakdown({title, groups, empty='No matching records', limit=5, grouping}) {
  const local=useState('')
  const [choice,choose]=grouping||local
  const [expanded,expand]=useState(false)
  const active=groups.find(g=>g.name===choice)||groups[0]
  const {rows,open,prefix='',note}=active
  const max=rows.reduce((top,row)=>Math.max(top,row.total),1)
  return <section className="bi-breakdown">
    <header><h3>{title}</h3>
      {groups.length>1 && <select aria-label={title+' grouping'} value={active.name}
        onChange={e=>{choose(e.target.value);expand(false)}}>
        {groups.map(g=><option key={g.name}>{g.name}</option>)}</select>}
    </header>
    {note && <small>{note}</small>}
    {rows.length===0 ? <p>{empty}</p> :
      rows.slice(0,expanded?rows.length:limit).map(row=>
        <button key={row.name} className="bi-bar" onClick={()=>open(row.name)}>
          <span>{prefix}{row.name}</span>
          <span className="bi-meter"><i style={{width:row.total/max*100+'%'}}/></span>
          <b>{count(row.total)}</b><ChevronRight size={15} aria-hidden/>
        </button>)}
    {rows.length>limit && <button className="bi-more" aria-expanded={expanded}
      onClick={()=>expand(!expanded)}>{expanded?'Show fewer':'Show '+(rows.length-limit)+' more'}</button>}
  </section>
}

export const periods=['Today','Yesterday','This week','Last week','This month','Last month','This quarter','Year to date']
export function periodRange(period, today) {
  const anchor=new Date(today+'T00:00:00Z')
  const shift=n=>new Date(anchor.getTime()+n*86400000).toISOString().slice(0,10)
  const month=n=>new Date(Date.UTC(anchor.getUTCFullYear(),anchor.getUTCMonth()+n,1)).toISOString().slice(0,10)
  const monday=-(anchor.getUTCDay()+6)%7
  switch(period){
    case 'Today':return [today,today]
    case 'Yesterday':return [shift(-1),shift(-1)]
    case 'This week':return [shift(monday),shift(monday+6)]
    case 'Last week':return [shift(monday-7),shift(monday-1)]
    case 'This month':return [month(0),shift(-anchor.getUTCDate()+new Date(Date.UTC(anchor.getUTCFullYear(),anchor.getUTCMonth()+1,0)).getUTCDate())]
    case 'Last month':return [month(-1),shift(-anchor.getUTCDate())]
    case 'This quarter':{
      const offset=-(anchor.getUTCMonth()%3)
      return [month(offset),new Date(Date.parse(month(offset+3))-86400000).toISOString().slice(0,10)]
    }
    case 'Year to date':return [today.slice(0,4)+'-01-01',today]
    default:return ['','']
  }
}
