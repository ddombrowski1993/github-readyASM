import React, { useState } from 'react'
import { MapPin } from 'lucide-react'
import { Pending, post, useResource } from './live'
import { Button, Panel, Stat } from './ui'
import { Grid, OperationsRegister } from './workflows'

const fields = {
  visit_type: 'Visit type', status: 'Status', lot_striping: 'Lot striping', landscaping: 'Landscaping',
  equipment_audit: 'Equipment', pest_issues: 'Pest issues', fire_extinguishers: 'Fire extinguishers',
}

export default function SiteVisits({ workspace, onExpired }) {
  const [tab, setTab] = useState('plan')
  const [revision, setRevision] = useState(0)
  const tabs = { plan: 'Plan visits', complete: 'Complete visit', list: 'Visit list' }
  return <>
    {tab !== 'list' && <h1>Site Visits</h1>}
    <nav className="filterbar" aria-label="Site Visit sections">
      {Object.entries(tabs).map(([key, label]) => <Button key={key} aria-pressed={tab === key}
        variant={tab === key ? 'primary' : 'secondary'} onClick={() => setTab(key)}>{label}</Button>)}
    </nav>
    {tab === 'list' ? <OperationsRegister workspace={workspace} register="visits" onExpired={onExpired} />
      : <VisitForm key={tab} base={'workspaces/' + workspace + '/site-visits/' + tab} planning={tab === 'plan'}
        revision={revision} onSaved={() => setRevision(value => value + 1)} onExpired={onExpired} />}
  </>
}

function VisitForm({ base, planning, revision, onSaved, onExpired }) {
  const { data, error } = useResource(base + '?revision=' + revision, onExpired, true)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState(null)
  const [visit, setVisit] = useState('')
  const save = async event => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const payload = Object.fromEntries(form)
    if (planning) {
      payload.workdays = form.getAll('workdays')
      payload.visits_per_day = Number(payload.visits_per_day)
      payload.days = Number(payload.days)
    } else {
      payload.visit_id = visit ? Number(visit) : null
      payload.store_id = payload.store_id ? Number(payload.store_id) : null
      payload.version = data.visits.find(row => row.id === payload.visit_id)?.updated_at
    }
    setNotice(null)
    setBusy(true)
    try {
      const result = await post(base, payload)
      setNotice({ text: planning ? `Planned ${result.count} site visits.` : 'Site visit saved.' })
      setVisit('')
      onSaved()
    } catch (error) {
      if (error.status === 401) onExpired()
      else setNotice({ error: true, text: error.message })
    } finally {
      setBusy(false)
    }
  }
  return <Panel title={planning ? 'Plan store visits' : 'Complete a store visit'}>
    {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.text}</p>}
    {error && data && <p role="alert">{error}</p>}
    {data ? <form onSubmit={save}>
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
          <label className="select-control">Planned visit<select aria-label="Planned visit" value={visit} onChange={event => setVisit(event.target.value)}>
            <option value="">No planned visit selected</option>
            {data.visits.map(row => <option key={row.id} value={row.id}>#{row.id} · Store {row.store_number} · {row.scheduled_date ?? 'No date'}</option>)}
          </select></label>
          <label className="select-control">Unscheduled store<select name="store_id" aria-label="Unscheduled store" disabled={!!visit} required={!visit}>
            <option value="">Choose a store</option>
            {data.stores.map(row => <option key={row.id} value={row.id}>{row.store_number}{row.city ? ' · ' + row.city : ''}</option>)}
          </select></label>
          <label className="select-control">Visit date<input name="visit_date" type="date" defaultValue={data.today} required /></label>
          {Object.entries({ visit_type: data.types, status: data.statuses, ...data.checklist }).map(([key, options]) =>
            <label className="select-control" key={key}>{fields[key]}
              <select name={key} aria-label={fields[key]}>{options.map(option => <option key={option}>{option}</option>)}</select>
            </label>)}
        </div>
        <div className="filterbar">
          <label className="select-control">Visit comments<textarea name="comments" maxLength={8000} /></label>
          <label className="select-control">Next action / follow-up needed<textarea name="next_action" maxLength={8000} /></label>
        </div>
      </>}
      <Button type="submit" variant="primary" disabled={busy || (planning && !data.total)}>
        {planning ? 'Create visit plan' : 'Save site visit'}
      </Button>
    </form> : <Pending error={error} />}
  </Panel>
}
