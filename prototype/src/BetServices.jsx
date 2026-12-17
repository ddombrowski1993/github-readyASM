import {SectionHint} from './ContextHelp'
import {useBetHomes} from './BetHomes'
import {SectionActions, SectionCenter, catalogSections, exportFilters} from './SectionExports'
import { ServiceForm } from './ServiceDrafts'
import React, { useEffect, useState } from 'react'
import { ClipboardCheck, Download } from 'lucide-react'
import { Pending, post, useResource } from './live'
import { Button, Panel, Select, Stat } from './ui'
import { Grid, Pager } from './workflows'
import GeographicMap, { located } from './GeographicMap'

const progressColumns = { owner_label: 'BET technician or team', assigned_stores: 'Assigned stores',
  power_washing: 'Power washed', lot_striping: 'Lot striped', both_complete: 'Both complete',
  total_services_completed: 'Services completed', remaining_services: 'Services remaining' }

const sections = {overview:'Overview', log:'Log service completion', map:'Service map', history:'Completion history'}
export default function BetServices({ workspace, onExpired, navigate, initial, rememberView }) {
  const [year, setYear] = useState(initial?.year || '')
  const [tab, setTab] = useState(Object.hasOwn(sections, initial?.view) ? sections[initial.view] : 'Overview')
  const [revision, setRevision] = useState(0)
  const [group, setGroup] = useState('teams')
  const [owner, setOwner] = useState('')
  const base = 'workspaces/' + workspace + '/bet-services'
  const { data, error } = useResource(base + '?' + new URLSearchParams({ ...(year && { year }), revision }), onExpired, true)
  const selectedYear = year || data?.year
  useEffect(() => {
    rememberView?.(Object.keys(sections).find(key => sections[key] === tab), undefined, {year:selectedYear})
  }, [tab, selectedYear, rememberView])
  return <><h1>BET Service Tracker</h1>
    <p>Record completed work here. A planned visit alone earns no credit. Changing the current owner preserves the team or person credited when the work was completed.</p>
    <nav className="filterbar" aria-label="Related BET workflows">
      <Button destination="Areas & Maps" onClick={() => navigate('Areas & Maps', '', {layer:'bet'})}>BET territories</Button>
      <Button destination="BET Scheduler" navigate={navigate}>BET scheduling and routes</Button>
    </nav>
    <div>
      <form className="filterbar form-fields service-year" onSubmit={event => {
        event.preventDefault(); setYear(String(new FormData(event.currentTarget).get('year'))); setOwner('')
      }}>
        <label className="select-control">Service year<input name="year" type="number" min="2000" max="2200"
          required defaultValue={year || data?.year || new Date().getFullYear()} /></label>
        <Button type="submit">Load service year</Button>
      </form>
      <div className="directory-tabs" role="group" aria-label="BET service views">
      {Object.values(sections).map(label => <Button key={label} aria-pressed={tab === label}
        variant={tab === label ? 'primary' : 'secondary'} onClick={() => setTab(label)}>{label}</Button>)}
      </div>
    </div>
    {!data || (year && String(data.year) !== year) ? <Pending error={error} /> : tab === 'Overview' ? <>
      <ProgressCards totals={data.totals} />
      <Panel title="Current territory progress" action={<SectionActions workspace={workspace} title="Current territory progress" id={"bet."+group} filters={{year:data.year}}/>}>
        <Select label="Group progress by" value={group} options={[{ value: 'teams', label: 'BET team or area' },
          { value: 'technicians', label: 'BET technician' }]} onChange={value => { setGroup(value); setOwner('') }} />
        <Grid id="owner_key" rows={data[group]} columns={progressColumns}
          action={row => <Button onClick={() => setOwner(row.owner_key)}>View {row.owner_label}</Button>} />
        {owner && <OwnerDetails key={[data.year, group, owner].join(':')} data={data} base={base} group={group} owner={owner}
          revision={revision} onExpired={onExpired} onSaved={() => setRevision(value => value + 1)} />}
      </Panel>
      <CreditTable action={<SectionActions workspace={workspace} title="Completed today" id="bet.today_credit" filters={{year:data.year}}/>} title="Completed today" rows={data.today_credit} />
      <CreditTable action={<SectionActions workspace={workspace} title="Annual credit" id="bet.annual_credit" filters={{year:data.year}}/>} title="Work credited this service year" rows={data.annual_credit} />
      <HistoricalCredit key={data.year} data={data} base={base} revision={revision} onExpired={onExpired} />
      <SectionCenter workspace={workspace} context="bet-progress" filters={{year:data.year}} sections={catalogSections('bet',['teams','technicians','today_credit','annual_credit'])}/>
    </> : tab === 'Completion history' ? <History key={data.year} data={data} base={base} onExpired={onExpired} />
    : tab === 'Service map' ? <ServiceMap key={data.year} data={data} base={base} revision={revision} onExpired={onExpired}
      onSaved={() => setRevision(value => value + 1)} />
    : <Completion key={data.year} data={data} base={base} onExpired={onExpired}
      onSaved={() => setRevision(value => value + 1)} />}
  </>
}

const status = (row, key) => row[key + '_complete'] ? 'Completed' : row[key + '_applicable'] ? 'Still needed' : 'Not applicable'

function OwnerDetails({ data, base, group, owner, revision, onExpired, onSaved }) {
  const [filter, setFilter] = useState('All')
  const path = base + '?' + new URLSearchParams({ view: 'overview-stores', year: data.year, group, owner, status: filter, revision })
  const { data: details, error } = useResource(path, onExpired, true)
  const totals = data[group].find(row => row.owner_key === owner)
  const stores = data.stores.filter(row => row.bet_assigned && row.field_service &&
    row[group === 'teams' ? 'owner_key' : 'technician_key'] === owner)
  if (!totals) return null
  return <Panel title={totals.owner_label} action={<SectionActions workspace={base.split('/')[1]} title="Territory details" id="bet.owner"
    filters={{year:data.year,group,owner,status:filter}}/>} subtitle={totals.assigned_stores + ' assigned stores'}>
    <ProgressCards totals={totals} />
    <ul>{Object.entries(data.services).map(([key, label]) => {
      const expected = totals[key + '_expected']
      const completed = totals[key + '_applicable_completed']
      return <li key={key}>{label} · {completed} / {expected} ({expected ? (completed / expected * 100).toFixed(1) + '%' : 'Not applicable'}) · {totals[key + '_remaining']} remaining</li>
    })}</ul>
    <p>{totals.applicable_services_completed} / {totals.expected_services} applicable services complete</p>
    <Completion data={data} base={base} scopedStores={stores} onExpired={onExpired} onSaved={onSaved} />
    <Select label="Show stores behind these counts" value={filter} options={details?.statuses ?? ['All']} onChange={setFilter} />
    {error ? <Pending error={error} /> : details ? <HistoryGrid key={path} rows={details.stores} /> : <Pending />}
  </Panel>
}

function HistoricalCredit({ data, base, revision, onExpired }) {
  const [opened, setOpened] = useState(false)
  const [credit, setCredit] = useState('')
  const [service, setService] = useState('')
  const path = base + '?' + new URLSearchParams({
    view: 'history', year: data.year, voided: 'false', credit, historical_service: service, revision,
  })
  const { data: report, error } = useResource(opened ? path : null, onExpired, true)
  return <details className="panel" onToggle={event => setOpened(event.currentTarget.open)}>
    <summary>Stores behind historical credit totals</summary>
    {opened && <SectionActions workspace={base.split('/')[1]} title="Credit details" id="bet.history" filters={{year:data.year,voided:'false',credit,historical_service:service}}/>}
    {opened && <>
      <div className="filterbar">
        <Select label="Credited BET technician or team" value={credit} onChange={setCredit}
          options={[{ value: '', label: 'All' }, ...(report?.credits ?? [])]} />
        <Select label="Credited service" value={service} onChange={setService} options={[
          { value: '', label: 'All' }, ...Object.entries(data.services).map(([value, label]) => ({ value, label })),
        ]} />
      </div>
      {error ? <Pending error={error} /> : report ? <HistoryGrid key={path} rows={report.audit} /> : <Pending />}
    </>}
  </details>
}

function ProgressCards({ totals }) {
  if (!totals) return null
  return <div className="stats service-metrics">{[
    ['Power washing', totals.power_washing_applicable_completed + ' / ' + totals.power_washing_expected, 'blue'],
    ['Lot striping', totals.lot_striping_applicable_completed + ' / ' + totals.lot_striping_expected, 'teal'],
    ['Both complete', totals.both_complete, 'green'], ['Total services completed', totals.total_services_completed, 'violet'],
    ['Services remaining', totals.remaining_services, 'orange'],
  ].map(([label, value, tone]) => <Stat key={label} icon={ClipboardCheck} label={label} value={value} tone={tone} />)}</div>
}

function CreditTable({ title, rows, action }) {
  const columns = Object.fromEntries(Object.keys(rows[0] ?? {}).map(label => [label, label]))
  return <Panel title={title} action={action} subtitle="Credit uses the technician or team recorded when the work was completed.">
    <Grid rows={rows} columns={columns} />
  </Panel>
}

function History({ data, base, onExpired }) {
  const [filters, setFilters] = useState({})
  const [store, setStore] = useState('')
  const [dates, setDates] = useState({ start: data.year + '-01-01', end: [data.today, data.year + '-12-31'].sort()[0] })
  const params = new URLSearchParams({ year: data.year, view: 'history', q: store, ...filters })
  const path = base + '?' + params
  const { data: report, error } = useResource(path, onExpired, true)
  const change = (key, value) => setFilters(previous => ({ ...previous, [key]: value }))
  const choices = object => [{ value: '', label: 'All' }, ...Object.entries(object ?? {})
    .map(([value, label]) => ({ value, label }))]
  const services = choices(data.services)
  return <>
    <Panel title="Current-cycle store status" action={<SectionActions workspace={base.split('/')[1]} title="Store status" id="bet.stores" filters={exportFilters(params)}/>}>
      <div className="filterbar">
        <Select label="Current BET owner" value={filters.owner ?? ''} options={choices(report?.owners)} onChange={value => change('owner', value)} />
        <Select label="Current BET technician" value={filters.technician ?? ''} options={choices(report?.technicians)}
          onChange={value => change('technician', value)} />
        <Select label="Completion status" value={filters.status ?? 'All'} options={report?.statuses ?? ['All']}
          onChange={value => change('status', value)} />
        <Select label="Current service" value={filters.service ?? ''} options={services} onChange={value => change('service', value)} />
        <form className="filterbar" onSubmit={event => {
          event.preventDefault(); setStore(String(new FormData(event.currentTarget).get('store')).trim())
        }}>
          <label className="select-control">History store number<input name="store" maxLength={120} /></label>
          <Button type="submit">Search history</Button>
          <Button type="reset" onClick={() => setStore('')}>Clear search</Button>
        </form>
      </div>
      {!error && report && <a className="button secondary" href={'/api/' + path + '&format=status'}>
        <Download size={16} />Export store service status</a>}
      {report ? <HistoryGrid key={path} rows={report.current} /> : <Pending error={error} />}
    </Panel>
    <Panel title="Completion history and audit" action={<SectionActions workspace={base.split('/')[1]} title="Completion history" id="bet.history" filters={exportFilters(params)}/>}>
      <div className="filterbar">
        <Select label="Completion date range" value={filters.period ?? 'Current BET Cycle'}
          options={report?.periods ?? ['Current BET Cycle']} onChange={value => {
            setFilters(previous => ({ ...previous, period: value, ...(value === 'Custom Date Range' && dates) }))
          }} />
        <Select label="Historical credited technician or team" value={filters.credit ?? ''}
          options={[{ value: '', label: 'All' }, ...(report?.credits ?? [])]} onChange={value => change('credit', value)} />
        <Select label="Historical service" value={filters.historical_service ?? ''} options={services}
          onChange={value => change('historical_service', value)} />
        <label><input type="checkbox" checked={filters.voided !== 'false'}
          onChange={event => change('voided', String(event.target.checked))} /> Include voided entries</label>
      </div>
      {filters.period === 'Custom Date Range' && <form className="filterbar" onSubmit={event => {
        event.preventDefault(); setFilters(previous => ({ ...previous, ...dates }))
      }}>
        {Object.entries({ start: 'From', end: 'Through' }).map(([name, label]) =>
          <label key={name} className="select-control">{label}<input type="date" required value={dates[name]}
            onChange={event => setDates(previous => ({ ...previous, [name]: event.target.value }))} /></label>)}
        <Button type="submit">Apply date range</Button>
      </form>}
      {error && report && <p role="alert">{error}</p>}
      {!error && report && <a className="button secondary" href={'/api/' + path + '&format=history'}>
        <Download size={16} />Export completion history</a>}
      {report && <>
        <CreditTable action={<SectionActions workspace={base.split('/')[1]} title="Historical work credited" id="bet.productivity" filters={exportFilters(params)}/>} title="Historical work credited" rows={report.productivity} />
        <HistoryGrid key={path} rows={report.audit} />
      </>}
    </Panel>
    <SectionCenter workspace={base.split('/')[1]} context="bet-history" filters={exportFilters(params)} sections={catalogSections('bet',['stores','history','productivity'])}/>
  </>
}

function HistoryGrid({ rows }) {
  const [page, setPage] = useState(1)
  const columns = Object.fromEntries(Object.keys(rows[0] ?? {}).map(key => [key, key]))
  return <><Grid rows={rows.slice((page - 1) * 25, page * 25)} columns={columns} />
    <Pager page={page} total={rows.length} setPage={setPage} />
  </>
}

function ServiceMap({ data, base, revision, onExpired, onSaved }) {
  const [filters, setFilters] = useState({})
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState('')
  const params = new URLSearchParams({ year: data.year, view: 'map', q: query, ...filters })
  const path = base + '?' + params
  const { data: map, error } = useResource(path + '&revision=' + revision, onExpired, true)
  const options = values => [{ value: '', label: 'All' }, ...Object.entries(values ?? {})
    .map(([value, label]) => ({ value, label }))]
  const change = (key, value) => { setSelected(''); setFilters(previous => ({ ...previous, [key]: value })) }
  const row = map?.stores.find(store => String(store.id) === selected) ?? map?.stores[0]
  const mode = filters.mode ?? 'Overall Completion'
  const missing = map?.stores.filter(store => !located(store)).length ?? 0
  const {homes, control} = useBetHomes(base.split('/')[1], revision, onExpired, true, filters.owner, filters.technician)
  return <Panel title="BET service map" action={<SectionActions workspace={base.split('/')[1]} title="Service map stores" id="bet.map" filters={exportFilters(params)}/>}>
    <div className="filterbar">
      <Select label="Map BET owner" value={filters.owner ?? ''} options={options(map?.owners)} onChange={value => change('owner', value)} />
      {control}
      <Select label="Map BET technician" value={filters.technician ?? ''} options={options(map?.technicians)}
        onChange={value => change('technician', value)} />
      <Select label="Completion display" value={mode} options={map?.modes ?? ['Overall Completion']} onChange={value => change('mode', value)} />
      <Select label="Map completion status" value={filters.status ?? 'All'} options={map?.statuses ?? ['All']}
        onChange={value => change('status', value)} />
      <form className="filterbar" onSubmit={event => {
        event.preventDefault(); setSelected(''); setQuery(String(new FormData(event.currentTarget).get('store')).trim())
      }}>
        <label className="select-control">Find store on service map<input name="store" maxLength={120} /></label>
        <Button type="submit">Find store</Button>
        <Button type="reset" onClick={() => { setSelected(''); setQuery('') }}>Clear search</Button>
      </form>
    </div>
    {error && map && <p role="alert">{error}</p>}
    {!map ? <Pending error={error} /> : <>
      <div className="filterbar" aria-label="BET map legend">
        {[...new Map(map.stores.filter(row=>row.bet_team_id).map(row=>[row.bet_team_id,row])).values()]
          .map(row=><span key={row.bet_team_id}><span style={{color:row.assignment_color}}>●</span> {row.bet_team_name}</span>)}
        <span><span style={{ color: '#9ca3af' }}>●</span> No team</span>
        {mode === 'Overall Completion' ? <><span>Yellow ring · one service complete</span><span>Green ring · both complete</span></>
          : <span>Green ring · {mode} complete</span>}
      </div>
      {!map.stores.some(located) && <p>{row ? 'Matching stores have no map coordinates.' : 'No current BET stores match these filters.'}</p>}
      {(map.stores.some(located) || homes.length > 0) && <>
        {!error && map.stores.some(located) && <a className="button secondary" href={'/api/' + path + '&format=html'}>
          <Download size={16} />Export BET service map</a>}
        <GeographicMap title="BET service completion map" stores={map.stores} areas={map.areas} bases={homes} fitBases
        describe={store => [store.address, [store.city, store.state].filter(Boolean).join(', '),
          'BET technician: ' + (store.bet_employee_name || 'Team-based assignment'), 'BET team: ' + store.owner_label,
          ...Object.entries(data.services).flatMap(([key, label]) => [
            label + ': ' + status(store, key) + (store[key + '_date'] ? ' · ' + store[key + '_date'] : ''),
            store[key + '_credited_to'] && 'Credited to: ' + store[key + '_credited_to'],
          ])]}
        colorFor={store => store.assignment_color} haloFor={store => store.completion_color}
        fitKey={path} selected={row ? [row.id] : []} selectOnMarker onStore={id => setSelected(String(id))} />
      </>}
      {!!missing && <p>{missing} matching stores have no coordinates and can be selected below.</p>}
      {row && <>
        <Select label="Store selected on map" value={String(row.id)} onChange={setSelected}
          options={map.stores.map(store => ({ value: String(store.id), label: store.store_number }))} />
        <Completion key={row.id} data={data} base={base} selectedStore={row.id} onExpired={onExpired} onSaved={onSaved} />
      </>}
    </>}
  </Panel>
}

export function Completion({ data, base, selectedStore, scopedStores, onExpired, onSaved }) {
  const [query, setQuery] = useState('')
  const [identifier, setIdentifier] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState(null)
  const stores = scopedStores ?? data.stores
  const exact = stores.find(store => store.store_number.toLowerCase() === query)
  const matches = !query ? [] : exact ? [exact] : stores.filter(store => store.store_number.toLowerCase().includes(query))
  const row = selectedStore ? data.stores.find(store => store.id === selectedStore)
    : matches.find(store => String(store.id) === identifier) ?? matches[0]
  async function submit(event, correcting) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const payload = correcting
      ? { completion_id: Number(form.get('completion')), reason: form.get('reason'), confirmed: form.has('confirmed') }
      : { store_id: row.id, year: data.year, services: form.getAll('services'), date: form.get('date'),
        source: selectedStore ? 'map' : 'search',
        work_order_number: form.get('work_order_number'), notes: form.get('notes'),
        override: form.has('override'), override_reason: form.get('override_reason') ?? '',
        employee_id: Number(form.get('employee')) || null, team_id: Number(form.get('team')) || null }
    setBusy(true)
    setNotice(null)
    try {
      const result = await post(base, payload)
      const text = correcting ? 'Completion voided. The original entry remains in history.'
        : `Saved ${result.created.length} new service completions.`
      setNotice({ text })
      onSaved(text)
      return true
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setNotice({ error: true, text: failure.message })
    } finally { setBusy(false) }
  }
  const corrections = data.corrections.filter(record => record.store_id === row?.id)
  const identity = data.year + ':' + row?.id
  return <Panel title={selectedStore ? 'Selected store service changes' : 'Find a store and log BET service'}>
    {!selectedStore && <div className="filterbar">
      <label className="select-control">Store number<input onChange={event => {
        setQuery(event.target.value.trim().toLowerCase()); setIdentifier(''); setNotice(null)
      }} /></label>
      {matches.length > 1 && <Select label="Matching store" value={String(row.id)} onChange={setIdentifier}
        options={matches.map(store => ({ value: String(store.id), label: [store.store_number, store.city].filter(Boolean).join(' · ') }))} />}
    </div>}
    {notice && <p role={notice.error ? 'alert' : 'status'}>{notice.text}</p>}
    {query && !row && <p>No active store matches that number.</p>}
    {row && <Panel title={'Store ' + row.store_number} subtitle={row.owner_label}>
      {!row.bet_assigned && <p>Assign this store in Areas &amp; Maps before logging completed work.</p>}
      <ServiceForm key={identity + ':' + row.total_services_completed} identity={identity + ':log'}
        busy={busy} save={event => submit(event, false)}>
        {Object.entries(data.services).map(([key, label]) => <label key={key}>
          <input type="checkbox" name="services" value={key} disabled={row[key + '_complete'] || !row[key + '_applicable']}
            defaultChecked={row[key + '_complete']} /> {label} · {status(row, key)}
        </label>)}
        <label className="select-control">Completed date<input type="date" name="date" required
          defaultValue={data.today.startsWith(String(data.year) + '-') ? data.today : ''} max={data.today} /></label>
        <label className="select-control">Work order number<input name="work_order_number" maxLength={120} /></label>
        <label className="select-control">Notes<textarea name="notes" maxLength={3000} /></label>
        {data.can_override && <details><summary>Optional credit override</summary>
          <label><input type="checkbox" name="override" /> Override credited technician or team</label>
          {[['employee', 'Credit technician', data.credit_technicians], ['team', 'Credit team', data.credit_teams]].map(([name, label, choices]) =>
            <label className="select-control" key={name}>{label}<select aria-label={label} name={name}>
              <option value="">Use current assignment</option>{choices.map(choice => <option value={choice.id} key={choice.id}>{choice.name}</option>)}
            </select></label>)}
          <label className="select-control">Override reason<input name="override_reason" maxLength={3000} /></label>
        </details>}
        <Button type="submit" variant="primary" disabled={busy || !row.bet_assigned || !row.remaining_services}>Save service completion</Button>
      </ServiceForm>
      {!!corrections.length && <details><summary>Undo or correct completion<SectionHint title="Undo or correct completion"/></summary>
        <ServiceForm key={identity} identity={identity + ':void'} busy={busy} save={event => submit(event, true)}>
          <label className="select-control">Completion to correct<select aria-label="Completion to correct" name="completion" required>
            {corrections.map(record => <option key={record.id} value={record.id}>{data.services[record.type]} · {record.date}</option>)}
          </select></label>
          <label className="select-control">Correction reason<input name="reason" required maxLength={1000} /></label>
          <label><input type="checkbox" name="confirmed" required /> Confirm this completion should be voided</label>
          <Button type="submit" disabled={busy}>Void completion</Button>
        </ServiceForm>
      </details>}
    </Panel>}
  </Panel>
}
