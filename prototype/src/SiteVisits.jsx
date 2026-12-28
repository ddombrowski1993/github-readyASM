import {ToolPage, ToolAction} from './ToolExports'
import {catalogSections, SectionActions, SectionCenter} from './SectionExports'
import React, { useEffect, useState } from 'react'
import {usePageState} from './everyday'
import PersonalVisits, {personalTabs} from './PersonalVisits'
import { Download, MapPin, CalendarDays } from 'lucide-react'
import { Pending, post, useResource } from './live'
import { Button, Panel, Stat } from './ui'
import { useDraftGuard } from './draftGuard'
import { PreferenceOwner } from './preferences'
import { Grid, Pager, useReportOrder } from './workflows'

const fields = {
  visit_type: 'Visit type', status: 'Status', lot_striping: 'Lot striping', landscaping: 'Landscaping',
  equipment_audit: 'Equipment', pest_issues: 'Pest issues', fire_extinguishers: 'Fire extinguishers',
}

export default function SiteVisits({ workspace, role, onExpired, initial, rememberView }) {
  const [tab, setTab] = useState(initial?.managed && ['Admin', 'Manager'].includes(role) ? 'managed'
    : ['year','plan','complete','list',...Object.keys(personalTabs)].includes(initial?.view) ? initial.view : 'plan')
  const [dirtyPersonal, dirty] = useState(false)
  const [busy, lock] = useState(false)
  const [selection,setSelection]=usePageState('visitSelection',initial || {})
  const [context, setContext] = useState(selection)
  function change(next, detail={}) {
    if (dirtyPersonal && !window.confirm('Discard unsaved visit changes?')) return
    go(next,detail)
  }
  function go(next, detail={}) {
    dirty(false)
    setSelection({id:detail.id,day:detail.day})
    setContext(detail)
    setTab(next)
  }
  useEffect(() => rememberView?.(tab), [tab, rememberView])
  const [revision, setRevision] = useState(0)
  const tabs = { plan: 'Plan Visits', year: 'Year plan', complete: 'Complete visit', list: 'Visit list' }
  if (['Admin', 'Manager'].includes(role)) tabs.managed = 'Managed areas'
  const root = 'workspaces/' + workspace + '/site-visits'
  // Freeze the revision that supplied an unfinished form's record version.
  // A save in another section must not refresh its inputs or replace the version.
  const [drafts, setDrafts] = useState({})
  useDraftGuard(() => dirtyPersonal || busy || Object.values(drafts).some(value => value != null))
  return <>
    <h1>Site Visits</h1>
    <nav className="personal-tabs" aria-label="Site Visit sections">
      {Object.entries({plan:[tabs.plan,CalendarDays],...personalTabs}).map(([key,[label,icon]])=>
        <Button key={key} icon={icon} disabled={busy} aria-pressed={tab===key} variant={tab===key?'primary':'secondary'}
          onClick={()=>{if(tab!==key) change(key)}}>{label}</Button>)}
      <select aria-label="Annual tools" disabled={busy} value={tab!=='plan' && tabs[tab]?tab:''}
        onChange={e=>change(e.target.value)}>
        <option disabled value="">Annual tools</option>
        {Object.entries(tabs).filter(([key])=>key!=='plan').map(([key,label])=>
          <option key={key} value={key}>{label}</option>)}
      </select>
    </nav>
    {personalTabs[tab] && <PersonalVisits {...{tab,go,change,dirty,busy,lock,context,revision,onExpired}}
      base={root} refresh={()=>setRevision(value=>value+1)}/>}
    {Object.keys(tabs).map(key => {
      const active = tab === key
      const dirty = drafts[key] != null
      if (!active && !dirty) return null
      const retain = value => setDrafts(current => ({ ...current, [key]: value ? current[key] ?? revision : null }))
      const props = {
        base: key === 'managed' ? 'managed-site-visits' : root + '/' + key,
        revision: drafts[key] ?? revision, onExpired, retain, dirty,
        onSaved: () => { retain(false); setRevision(value => value + 1) },
      }
      return <div key={key} hidden={!active}>
        {['year', 'list', 'managed'].includes(key)
          ? <VisitReport workspace={workspace} {...props} visitBase={root} view={key} />
          : <VisitForm {...props} planning={key === 'plan'} collapse={() => setTab('year')} />}
      </div>
    })}
  </>
}

function ScheduleChange({ retain, base, visit, onExpired, onSaved, onClose }) {
  const { data, error } = useResource(base + '/complete?visit=' + visit, onExpired)
  const [day, setDay] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState('')
  const submit = async event => {
    event.preventDefault()
    if (busy || !confirmed || !data) return
    setBusy(true)
    try {
      await post(base + '/reschedule', { visit_id: visit, version: data.updated_at, scheduled_date: day, confirmed })
      onSaved('Visit for store ' + data.store_number + ' moved to ' + day + '.')
    } catch (err) {
      if (err.status === 401) onExpired()
      else setFailure(err.message)
      setConfirmed(false)
      setBusy(false)
    }
  }
  return <Panel title="Reschedule site visit" action={<Button disabled={busy} onClick={() => {
    if (!day || window.confirm('Discard unsaved schedule changes?')) { retain(false); onClose() }
  }}>Cancel change</Button>}>
    {data ? <form onSubmit={submit}>
      <p><strong>Store {data.store_number}</strong> · {data.visit_type} · {data.status}</p>
      <p>Current date · {data.scheduled_date || 'Unscheduled'}. Changing this date keeps the existing checklist and visit notes.</p>
      <div className="filterbar">
        <label className="select-control">New scheduled date<input autoFocus type="date" required value={day} disabled={busy}
          onChange={event => { setDay(event.target.value); retain(Boolean(event.target.value)); setConfirmed(false) }} /></label>
        {day && day !== data.scheduled_date && <label><input type="checkbox" checked={confirmed} disabled={busy}
          onChange={event => setConfirmed(event.target.checked)} /> Move visit to {day}</label>}
        <Button variant="primary" type="submit" disabled={!confirmed || busy}>Save scheduled date</Button>
      </div>
      {failure && <p role="alert">{failure}</p>}
    </form> : <Pending error={error} />}
  </Panel>
}

function VisitReport({ workspace, retain, base, visitBase, view, revision, onExpired, onSaved }) {
  const [selected, setSelected] = useState(null)
  const [notice, setNotice] = useState('')
  const [query, setQuery] = useState('')
  const [input, setInput] = useState('')
  const [page, setPage] = useState(1)
  const sorting = useReportOrder(setPage)
  const params = new URLSearchParams({ q: query, page, revision, order: sorting.order })
  const path = base + '?' + params
  const { data, error } = useResource(path, onExpired)
  const unapplied = query !== input.trim()
  const coverage = view === 'year'
  const managed = view === 'managed'
  const stores = { store_number: 'Store', address: 'Address', city: 'City', state: 'State' }
  const columns = {
    year: { ...stores, last_completed_visit: 'Last completed visit', next_planned_visit: 'Next planned visit' },
    list: { scheduled_date: 'Scheduled', visit_date: 'Visited', ...stores, ...fields, comments: 'Comments', next_action: 'Next action' },
    managed: { 'Roll-Up Manager': 'Roll-up manager', 'Managed Area': 'Managed area', ...stores,
      visit_date: 'Visited', scheduled_date: 'Scheduled', status: 'Status', visit_type: 'Visit type',
      comments: 'Comments', followup_needed: 'Follow-up' },
  }
  const metrics = managed
    ? { areas: 'Managed areas', active_stores: 'Active stores', completed: 'Completed visits YTD', planned: 'Planned visits' }
    : { active_stores: 'Active stores', visited: 'Visited this year', remaining: 'Remaining',
      planned_future: 'Planned future', needed_per_week: 'Needed per week' }
  const totals = managed ? data?.totals : data?.metrics
  const titles = { year: 'Annual store visit coverage', list: 'Visit history', managed: 'Managed site visits' }
  const filters = {q:query,order:sorting.order,active:view}
  const action = managed ? <ToolAction name="history" disabled={!data || unapplied}/> :
    <SectionActions id={'visits.'+view} workspace={workspace} filters={filters} title={titles[view]} disabled={!data || unapplied}/>
  const report = <Panel action={action} title={titles[view]} subtitle={managed ? 'Select an individual workspace to plan or complete visits.' : undefined}>
    {totals && <div className="stats">{Object.entries(metrics).map(([key, label], index) =>
      <Stat key={key} label={label} value={totals[key]} icon={MapPin} tone={['blue', 'teal', 'orange', 'green', 'violet'][index]} />)}
    </div>}
    {!!totals?.unavailable?.length && <p role="status">Site visits unavailable for {totals.unavailable.join(', ')}.</p>}
    <form className="filterbar" onSubmit={event => {
      event.preventDefault()
      setQuery(input.trim())
      setPage(1)
    }}>
      <label className="select-control">{coverage ? 'Find a store' : 'Find a visit'}<input name="search" maxLength={120}
        value={input} onChange={event => setInput(event.target.value)} /></label>
      <Button type="submit">Search</Button>
      <Button type="button" onClick={() => { setInput(''); setQuery(''); setPage(1) }}>Clear search</Button>
      {unapplied && <span role="status">Apply or clear your search before downloading.</span>}
      {data && !unapplied && <>
        <a className="button secondary" href={'/api/' + path + '&format=csv'}><Download size={16} />CSV</a>
        <details><summary>Original files</summary>
          <a className="button secondary" href={'/api/' + path + '&format=xlsx'}>Excel</a>
          {view==='list' && <a className="button secondary" href={'/api/' + path + '&format=pdf'}>PDF</a>}
        </details>
      </>}
    </form>
    {notice && <p role="status">{notice}</p>}
    {selected && <ScheduleChange retain={retain} base={visitBase} visit={selected} key={selected}
      onExpired={onExpired} onClose={() => setSelected(null)}
      onSaved={message => { setSelected(null); setNotice(message); onSaved() }} />}
    {data ? <><Grid {...sorting} id="id" rows={managed ? data.rows.map(row => ({ ...row,
      visit_date: row.visit_date?.slice(0, 10), scheduled_date: row.scheduled_date?.slice(0, 10) })) : data.rows} columns={columns[view]}
      action={view === 'list' ? row => ['Planned', 'In Progress'].includes(row.status) &&
        <Button disabled={!!selected || unapplied} onClick={() => { setNotice(''); setSelected(row.id) }}>
          Reschedule store {row.store_number}</Button> : null} />
      <Pager page={page} total={data.total} setPage={setPage} allowJump />
    </> : <Pending error={error} />}
  </Panel>
  return managed ? <ToolPage group="managed_visits" workspace={workspace} filters={filters}>{report}</ToolPage> :
    <>{report}{data && !unapplied && <SectionCenter context="visits" workspace={workspace} filters={filters} sections={catalogSections('visits')}/>}</>
}

function VisitForm({ retain, dirty, collapse, base, planning, revision, onSaved, onExpired }) {
  const owner = React.useContext(PreferenceOwner)
  const attempt = React.useRef(null)
  const { data, error } = useResource(base + '?revision=' + revision, onExpired)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState(null)
  const [visit, setVisit] = useState('')
  const detail = useResource(visit ? base + '?' + new URLSearchParams({ visit, revision }) : null, onExpired)
  const saved = detail.data
  const [reset, setReset] = useState(0)
  function discard() {
    if (dirty && !window.confirm('Discard unsaved visit changes?')) return false
    retain(false)
    setNotice(null)
    setReset(value => value + 1)
    return true
  }
  const save = async event => {
    event.preventDefault()
    if (busy || (visit && !saved)) return
    const form = new FormData(event.currentTarget)
    const payload = Object.fromEntries(form)
    let key
    if (planning) {
      payload.workdays = form.getAll('workdays')
      payload.visits_per_day = Number(payload.visits_per_day)
      payload.days = Number(payload.days)
      key = JSON.stringify(['pending-visit-plan',owner,base,payload])
      const prior = attempt.current?.key === key ? attempt.current : null
      if (prior?.busy) return
      if (prior?.saved && !window.confirm('This plan was saved. Create another plan with the same settings?')) return
      // A lost reply can follow a commit. Reuse that attempt even after a tab reload.
      let id = prior?.saved ? null : prior?.id
      try { id ||= sessionStorage.getItem(key) } catch {}
      payload.request_id = id || crypto.randomUUID()
      attempt.current = {key, id:payload.request_id, busy:true}
      try { sessionStorage.setItem(key, payload.request_id) } catch {}
    } else {
      payload.visit_id = visit ? Number(visit) : null
      payload.store_id = payload.store_id ? Number(payload.store_id) : null
      payload.version = saved?.updated_at
    }
    setNotice(null)
    setBusy(true)
    try {
      const result = await post(base, payload)
      if (planning) {
        attempt.current.saved = true
        try { sessionStorage.removeItem(key) } catch {}
      }
      setNotice({ text: planning ? result.replayed
        ? `This request already planned ${result.count} site visits. Check Visit list for changes.`
        : `Planned ${result.count} site visits.` : 'Site visit saved.' })
      setVisit('')
      onSaved()
    } catch (error) {
      if (error.status === 401) onExpired()
      else setNotice({ error: true, text: error.message })
    } finally {
      if (planning) attempt.current.busy = false
      setBusy(false)
    }
  }
  return <Panel title={planning ? 'Plan store visits' : 'Complete a store visit'}>
    {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.text}</p>}
    {error && data && <p role="alert">{error}</p>}
    {data ? <form key={reset} onSubmit={save} onChange={event => {
      if (event.target.name) retain(true)
    }}>
      <fieldset disabled={busy} style={{margin:0,border:0,padding:0,minWidth:0}}>
      {planning ? <>
        <div className="stats"><Stat label="Stores not visited this year" value={data.total} icon={MapPin} tone="teal" /></div>
        <div className="filterbar">
          <label className="select-control">Start date<input name="start" type="date" defaultValue={data.today} required /></label>
          <label className="select-control">Visits per day<input name="visits_per_day" type="number" min="1" max="20" defaultValue="3" required /></label>
          <label className="select-control">Work days to plan<input name="days" type="number" min="1" max="260" defaultValue="5" required /></label>
        </div>
        <fieldset className="filterbar"><legend>Work days</legend>{data.workdays.map((day, index) =>
          <label key={day}><input name="workdays" type="checkbox" value={day} defaultChecked={index < 5} /> {day}</label>)}</fieldset>
        <Grid id="id" rows={data.rows} columns={{ store_number: 'Store', address: 'Address', city: 'City', state: 'State' }} />
      </> : <>
        <div className="filterbar">
          <label className="select-control">Planned visit<select aria-label="Planned visit" value={visit} disabled={busy}
            onChange={event => { if (discard()) setVisit(event.target.value) }}>
            <option value="">No planned visit selected</option>
            {data.visits.map(row => <option key={row.id} value={row.id}>#{row.id} · Store {row.store_number} · {row.scheduled_date ?? 'No date'} · {row.status}</option>)}
          </select></label>
          <label className="select-control">Unscheduled store<select key={visit} name="store_id" aria-label="Unscheduled store" disabled={!!visit || busy} required={!visit}>
            <option value="">Choose a store</option>
            {data.stores.map(row => <option key={row.id} value={row.id}>{row.store_number}{row.city ? ' · ' + row.city : ''}</option>)}
          </select></label>
        </div>
        {visit && !saved ? <Pending error={detail.error} /> : <React.Fragment key={visit}>
        <div className="filterbar">
          <label className="select-control">Visit date<input name="visit_date" type="date" defaultValue={saved?.visit_date || data.today} required /></label>
          {Object.entries({ visit_type: data.types, status: data.statuses, ...data.checklist }).map(([key, options]) =>
            <label className="select-control" key={key}>{fields[key]}
              <select name={key} aria-label={fields[key]} required
                defaultValue={!saved?.[key] || (key === 'status' && saved.status === 'Planned') ? options[0]
                  : options.includes(saved[key]) ? saved[key] : ''}>
                {saved?.[key] && !options.includes(saved[key]) && key !== 'status' &&
                  <option value="" disabled>Previously {saved[key]} · Choose a value</option>}
                {options.map(option => <option key={option}>{option}</option>)}
              </select>
            </label>)}
        </div>
        <div className="filterbar">
          <label className="select-control">Visit comments<textarea name="comments" maxLength={8000} defaultValue={saved?.comments || ''} /></label>
          <label className="select-control">Next action / follow-up needed<textarea name="next_action" maxLength={8000} defaultValue={saved?.next_action || ''} /></label>
        </div>
        </React.Fragment>}
      </>}
      </fieldset>
      <div className="filterbar">
      <Button type="submit" variant="primary" disabled={busy || (!!visit && !saved) || (planning && !data.total)}>
        {planning ? 'Create visit plan' : 'Save site visit'}
      </Button>
      <Button type="button" disabled={busy} onClick={collapse}>Collapse visit form</Button>
      <Button type="button" disabled={busy} onClick={() => {
        if (discard()) { setVisit(''); collapse() }
      }}>Cancel</Button>
      </div>
    </form> : <Pending error={error} />}
  </Panel>
}
