import React, {useState} from 'react'
import {Button} from './ui'
import {Daily} from './everyday'
import {reportChoices} from './reportChoices'
import {PreferenceOwner,remember} from './preferences'

// Scope never travels with a preset. Managed and individual reports use separate lists.
export default function ReportPresets({storage,form,apply,busy,valid}) {
  const owner=React.useContext(PreferenceOwner)
  const {prefs,save:change,pages}=React.useContext(Daily)
  const [rows,set]=useState(()=>reportChoices(owner,storage))
  const canPin=form.scope==='workspace' && pages.includes('dashboard') && storage.endsWith('/workspace/')
  const [active,select]=useState('')
  const [name,rename]=useState('')
  const [notice,tell]=useState('')
  function commit(next,current,message) {
    if(!remember(owner,storage,next)){tell('Storage unavailable. Settings were not saved.');return}
    if(canPin && active && prefs.quickReport===active)change({quickReport:current})
    set(next);select(current);rename(current);tell(message)
  }
  function save(){
    const title=name.trim()
    if(!title || rows.some(row=>row.name!==active && row.name.toLowerCase()===title.toLowerCase())){
      tell('Choose a unique name.');return
    }
    const settings={...form}
    delete settings.scope
    if(form.range!=='Custom Date Range'){delete settings.start;delete settings.end}
    if(form.type!=='PM Completion')delete settings.report_week
    const item={name:title,settings}
    const list=active?rows.map(row=>row.name===active?item:row):[...rows,item]
    commit(list,title,'Report settings saved.')
  }
  return <details className="extra-tools preset-box">
    <summary>My reports</summary>
    <p>Save filters and names on this device for the current report scope. Relative dates update each time you generate a report.</p>
    <div className="daily-actions">{rows.map(row=><Button key={row.name} aria-pressed={active===row.name} disabled={busy}
      onClick={()=>{select(row.name);rename(row.name);apply(row.settings);tell('Settings applied. Check filters and generate a new preview.')}}>{row.name}</Button>)}</div>
    <div className="daily-actions">
      <label>Report name<input value={name} maxLength={60} onChange={e=>rename(e.target.value)}/></label>
      <Button disabled={busy || !valid || !name.trim()} onClick={save}>{active?'Update report settings':'Save report settings'}</Button>
      {active && <>
        {canPin && <Button disabled={busy} onClick={()=>change({quickReport:prefs.quickReport===active?'':active})}>
          {prefs.quickReport===active?'Unpin report':'Pin report to dashboard'}</Button>}
        <Button disabled={busy} onClick={()=>{select('');rename(('Copy of '+active).slice(0,60));tell('Name the copy, then save.')}}>Duplicate settings</Button>
        <Button disabled={busy} onClick={()=>{if(window.confirm('Delete settings for '+active+'?'))
          commit(rows.filter(r=>r.name!==active),'','Saved settings deleted.')}}>Delete settings</Button>
      </>}
    </div>
    {notice && <p role="status">{notice}</p>}
  </details>
}
