import {useEnabled} from './availability'
import React, {useId,useState} from 'react'
import './SectionActions.css'
import { ArrowUpRight, Info, Search, X, Zap } from 'lucide-react'

export function Brand({ compact = false }) {
  return <div className="brand"><span className="brand-symbol"><Zap size={19} fill="currentColor" /></span>{!compact && <div>Field<span>Planner</span><small>OPERATIONS SUITE</small></div>}</div>
}
export function TaskHeading({title,help,status,level:Tag='h3',id}) {
  const helpId=useId()
  const [open,show]=useState(false)
  return <>
    <div className="task-heading"><Tag id={id}>{title}</Tag>
      {help && <IconButton type="button" label={'About '+title} icon={Info} aria-expanded={open} aria-controls={helpId}
        onClick={()=>show(!open)} onKeyDown={e=>{if(e.key==='Escape'){e.stopPropagation();show(false)}}}/>}
      {status && <span>{status}</span>}
    </div>
    {help && <div id={helpId} hidden={!open} className="task-help">{help}</div>}
  </>
}

export function Panel({ title, subtitle, action, children, className = '', id, help }) {
  if(help)return <section id={id} className={'panel section-actions '+className}><header className="panel-head">
    <div><TaskHeading level="h2" title={title} help={help}/>{subtitle && <p>{subtitle}</p>}</div>{action}
  </header>{children}</section>
  return <section id={id} className={'panel ' + className}><header className="panel-head"><div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>{action}</header>{children}</section>
}
export function Button({ children, icon: Icon, variant = 'secondary', destination, navigate, ...props }) {
  const enabled = useEnabled()
  if (destination && !enabled(destination)) return null
  if (navigate) props.onClick = () => navigate(destination)
  return <button className={'button ' + variant} {...props}>{Icon && <Icon size={17} />}{children}</button>
}
export function IconButton({ icon: Icon, label, ...props }) {
  return <button className="icon-button" title={label} aria-label={label} {...props}><Icon size={19} /></button>
}
export function Stat({ label, value, detail, icon: Icon, tone, onClick }) {
  const content = <><div className="stat-top"><span className={'stat-icon ' + tone}><Icon size={21} /></span>{onClick && <ArrowUpRight size={17} className="stat-arrow" />}</div><span className="stat-label">{label}</span><strong>{value}</strong><small>{detail}</small></>
  return onClick ? <button className="stat clickable" onClick={onClick}>{content}</button> : <div className="stat">{content}</div>
}
export function SearchBox({ value, onChange, placeholder = 'Search technicians…' }) {
  return <div className="search"><Search size={17} /><input aria-label={placeholder} placeholder={placeholder} value={value} onChange={e => onChange(e.target.value)} />{value && <IconButton type="button" icon={X} label="Clear search" onClick={() => onChange('')} />}</div>
}
export function Progress({ value, tone = 'mint' }) {
  return <span className="progress" role="progressbar" aria-label="Completion" aria-valuenow={value} aria-valuemin={0} aria-valuemax={100}><span className={tone} style={{ width: (value ?? 0) + '%' }} /></span>
}
export function Select({ label, value, onChange, options, disabled = false }) {
  return <label className="select-control"><span>{label}</span><select aria-label={label} value={value} disabled={disabled} onChange={e => onChange(e.target.value)}>{options.map(option => <option key={typeof option === 'string' ? option : option.value} value={typeof option === 'string' ? option : option.value}>{typeof option === 'string' ? option : option.label}</option>)}</select></label>
}
