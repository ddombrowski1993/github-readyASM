import {useEnabled} from './availability'
import {Hint} from './ContextHelp'
import {actions,fields,panels,metrics} from './contextTopics'
import React, {useId,useState} from 'react'
import './SectionActions.css'
import { ArrowUpRight, CheckCircle2, CircleAlert, Info, Search, X, Zap } from 'lucide-react'

// Keep the heading visible above a newly opened form or a result that replaced it.
export function focusTask(element) {
  if (!element?.getClientRects().length) return
  element.tabIndex = -1
  element.focus({preventScroll:true})
  element.scrollIntoView({block:'start'})
}

export function SavedNotice({children,attention=false}) {
  const result = React.useRef(null)
  const Icon = attention ? CircleAlert : CheckCircle2
  React.useEffect(() => { focusTask(result.current) }, [])
  return <div ref={result} className={'saved-notice'+(attention?' attention':'')} role="status">
    <Icon size={19} aria-hidden="true"/><div>{children}</div>
  </div>
}

export function Brand({ compact = false }) {
  return <div className="brand"><span className="brand-symbol"><Zap size={19} fill="currentColor" /></span>{!compact && <div>Field<span>Planner</span><small>OPERATIONS SUITE</small></div>}</div>
}
export function TaskHeading({title,help,status,level:Tag='h3',id}) {
  const helpId=useId()
  const [open,show]=useState(false)
  // Extended reviews can contain navigation or forms and stay in the document.
  if(React.isValidElement(help)) return <>
    <div className="task-heading"><Tag id={id}>{title}</Tag>
      <button className="fp-info" type="button" aria-label={'About '+title} aria-expanded={open} aria-controls={helpId}
        onClick={()=>show(!open)} onKeyDown={e=>{if(e.key==='Escape'){e.stopPropagation();show(false)}}}><Info size={16}/></button>
      {status && <span>{status}</span>}
    </div>
    <div id={helpId} hidden={!open} className="task-help">{help}</div>
  </>
  return <div className="task-heading"><Tag id={id}>{title}</Tag>
    {help && <Hint title={title} topic={[help,panels[title]?.[1]]}/>}
    {status && <span>{status}</span>}
  </div>
}

function lookup(group,label) {
  if(typeof label==='string' && Object.hasOwn(group,label.trim())) return group[label.trim()]
}

export function Panel({ title, subtitle, action, children, className = '', id, help, info }) {
  const topic = info || lookup(panels,title)
  if(help)return <section id={id} className={'panel section-actions '+className}><header className="panel-head">
    <div><TaskHeading level="h2" title={title} help={help}/>{subtitle && <p>{subtitle}</p>}</div>{action}
  </header>{children}</section>
  return <section id={id} className={'panel ' + className}><header className="panel-head"><div>{topic ? <div className="hint-heading"><h2>{title}</h2><Hint title={title} topic={topic}/></div> : <h2>{title}</h2>}{subtitle && <p>{subtitle}</p>}</div>{action}</header>{children}</section>
}
export function Button({ children, icon: Icon, variant = 'secondary', destination, navigate, explain, ...props }) {
  const enabled = useEnabled()
  if (destination && !enabled(destination)) return null
  if (navigate) props.onClick = () => navigate(destination)
  const title = explain || children
  const topic = lookup(actions,title)
  const button = <button className={'button ' + variant} {...props}>{Icon && <Icon size={17} />}{children}</button>
  return topic ? <span className="hint-action">{button}<Hint title={title} topic={topic}/></span> : button
}
export function IconButton({ icon: Icon, label, ...props }) {
  return <button className="icon-button" title={label} aria-label={label} {...props}><Icon size={19} /></button>
}
export function Stat({ label, value, detail, icon: Icon, tone, onClick }) {
  const content = <><div className="stat-top"><span className={'stat-icon ' + tone}><Icon size={21} /></span>{onClick && <ArrowUpRight size={17} className="stat-arrow" />}</div><span className="stat-label">{label}</span><strong>{value}</strong><small>{detail}</small></>
  const topic = lookup(metrics,label)
  const card = onClick ? <button className="stat clickable" onClick={onClick}>{content}</button> : <div className="stat">{content}</div>
  return topic ? <div className="hint-stat">{card}<Hint title={label} topic={topic}/></div> : card
}
export function SearchBox({ value, onChange, placeholder = 'Search technicians…' }) {
  return <div className="search"><Search size={17} /><input aria-label={placeholder} placeholder={placeholder} value={value} onChange={e => onChange(e.target.value)} />{value && <IconButton type="button" icon={X} label="Clear search" onClick={() => onChange('')} />}</div>
}
export function Progress({ value, tone = 'mint' }) {
  return <span className="progress" role="progressbar" aria-label="Completion" aria-valuenow={value} aria-valuemin={0} aria-valuemax={100}><span className={tone} style={{ width: (value ?? 0) + '%' }} /></span>
}
// Distinguish the help buttons from the fields in accessible label searches.
const fieldNames = {Snapshot:'Reporting snapshot selection','Functional status':'Work order status filter','Assignment layer':'Service ownership'}
export function Select({ label, value, onChange, options, disabled = false }) {
  const id = useId()
  const topic = lookup(fields,label)
  const control = <select id={id} aria-label={label} value={value} disabled={disabled} onChange={e => onChange(e.target.value)}>{options.map(option => <option key={typeof option === 'string' ? option : option.value} value={typeof option === 'string' ? option : option.value}>{typeof option === 'string' ? option : option.label}</option>)}</select>
  if(!topic) return <label className="select-control"><span>{label}</span>{control}</label>
  return <div className="select-control"><span><label htmlFor={id}>{label}</label> <Hint title={fieldNames[label] || label} topic={topic}/></span>{control}</div>
}
