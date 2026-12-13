import React, { useEffect, useState } from 'react'
import { Pending, post, useResource } from './live'
import { Button, Panel, SearchBox, Select } from './ui'
import { Grid, Pager } from './workflows'

function PriorWorkOrders({ path, data, onExpired }) {
  const [section, setSection] = useState('')
  const [page, setPage] = useState(1)
  const [text, setText] = useState('')
  const [query, setQuery] = useState('')
  useEffect(() => {
    const timer = setTimeout(() => setQuery(text), 300)
    return () => clearTimeout(timer)
  }, [text])
  const params = new URLSearchParams({ comparison: data.version, section, page, q: query })
  const review = useResource(section && text === query ? path + '?' + params : null, onExpired)
  const columns = { work_order_id: 'Work order', store_number: 'Store', pm_technician: 'PM technician',
    ...(section === 'orders'
      ? { normalized_status: 'Status', assigned_to: 'Assigned to', category: 'Category', short_description: 'Description', close_notes: 'Closing notes' }
      : { event_type: 'Event', field_name: 'Field', previous_value: 'Previous value', new_value: 'New value', detected_at: 'Detected' }) }
  return <section aria-label="Prior work order review">
    <div className="filterbar">
      {['orders', 'events'].map(key => data.analytics[key] > 0 && <Button key={key}
        aria-pressed={key === section} variant={key === section ? 'primary' : 'secondary'}
        onClick={() => { setSection(key === section ? '' : key); setPage(1); setText('') }}>
        {key === 'orders' ? 'Review prior work orders' : 'Review prior changes'}
      </Button>)}
      {section && <SearchBox placeholder="Search prior records…" value={text} onChange={value => { setText(value); setPage(1) }} />}
    </div>
    {section && (review.data ? <>
      <Grid columns={columns} rows={review.data.rows} />
      <Pager page={page} total={review.data.total} setPage={setPage} allowJump />
    </> : <Pending error={review.error} />)}
  </section>
}

function PriorAssignments({ path, data, onExpired }) {
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState('')
  const [text, setText] = useState('')
  const [query, setQuery] = useState('')
  useEffect(() => {
    const timer = setTimeout(() => setQuery(text), 250)
    return () => clearTimeout(timer)
  }, [text])
  const first = !status && !query && page === 1
  const params = new URLSearchParams({ comparison: data.version, q: query, status, page })
  const review = useResource(first || query !== text ? null : path + '?' + params, onExpired)
  const results = first ? { rows: data.priorOwners, total: data.total } : review.data
  return <section aria-label="Store comparisons">
    <div className="filterbar">
      <SearchBox placeholder="Search store or PMT…" value={text} onChange={value => { setText(value); setPage(1) }} />
      <Select label="Assignment comparison" value={status} onChange={value => { setStatus(value); setPage(1) }}
        options={[{value:'',label:'All comparisons'}, 'Changed', 'Same', 'Unmatched']} />
    </div>
    {query !== text || !results ? <Pending error={review.error} /> : <>
      <ul>{results.rows.map((item, i) => <li key={i}><strong>Store {item.Store}</strong> · {item.Comparison}
        {' · '}{item['Previous PMT']} → {item['Current PMT']}</li>)}</ul>
      <Pager page={page} total={results.total} setPage={setPage} allowJump />
    </>}
  </section>
}

export default function WorkspaceUndo({ workspace, name, onExpired, onClose, onRestored }) {
  const path = 'workspaces/' + workspace + '/undo'
  const [revision, setRevision] = useState(0)
  const { data, error } = useResource(path + '?review=' + revision, onExpired)
  const [confirmation, setConfirmation] = useState('')
  const [failure, setFailure] = useState('')
  const [saving, setSaving] = useState(false)

  async function undo() {
    setSaving(true)
    try {
      const response = await post(path, { version: data.version, confirmation })
      onRestored(response.message)
    } catch (err) {
      if (err.status === 401) return onExpired()
      setFailure(err.message)
      setConfirmation('')
      setSaving(false)
    }
  }

  return <Panel title="Undo last change" subtitle={name}
    action={<Button disabled={saving} onClick={onClose}>Close review</Button>}>
    {!data ? <Pending error={error} /> : !data.available ? <p>No undo point saved yet.</p> : data.priorOwners ? <>
      <h3>Previous PMT assignments</h3>
      <p role="alert">This older backup omits the published route. Automatic undo is blocked to keep assignments and schedules together.</p>
      <p><strong>{data.changed} changed</strong> · {data.unmatched} unmatched · {data.total} stores in the backup.
        Comparison uses current employee names and includes later edits.</p>
      <PriorAssignments key={data.version} path={path} data={data} onExpired={onExpired} />
      <a className="button" download href={'/api/' + path + '?recovery=assignments-' + data.version + '-1'}>
        Download all PMT comparisons · Excel</a>
    </> : data.analytics ? <>
      <h3>Work order upload · {new Date(data.created + 'Z').toLocaleString()}</h3>
      <p role="alert">This legacy backup lacks upload history. Restoring it would leave reports inconsistent.
        Review the saved records below. Your current reports stay unchanged.</p>
      <PriorWorkOrders key={data.version} path={path} data={data} onExpired={onExpired} />
      <div className="filterbar">{Object.entries(data.analytics).map(([key, count]) => {
        const label = key === 'orders' ? 'work orders' : 'change events'
        const parts = Math.ceil(count / data.part_size)
        return count ? Array.from({ length: parts }, (_, index) =>
          <a key={key + index} className="button" download href={'/api/' + path + '?recovery=' + key + '-' + data.version + '-' + (index + 1)}>
            Download {count.toLocaleString()} prior {label} · Excel{parts > 1 && ' · Part ' + (index + 1) + ' of ' + parts}</a>
        ) : <span key={key}>No prior {label}</span>
      })}</div>
    </> : <>
      <h3>{data.label}</h3>
      {data.targeted && data.label === 'Import PMT store assignments' && <p>Previous owners and territories will be restored. Newly created technicians will be inactive so their assignment history stays available.</p>}
      {data.label === 'Import existing PMT schedule' && <p>The imported plan and completed visits will remain in history as a read-only snapshot.</p>}
      {data.label === 'Publish PMT cycle' && <p>The published cycle will remain in history as a read-only snapshot. Displaced stops, backlog and any PMT store transfers from this publication will be reversed together.</p>}
      {data.label === 'Reconcile PMT schedules' && <p>Undo restores the previous routes and backlog. The review snapshots stay in history and store ownership stays unchanged.</p>}
      {data.upload ? <p>Archive the latest upload of {data.upload.incoming} work orders and its {data.upload.events} change events.
        Active reports will return to the previous {data.upload.prior} work orders. Earlier uploads stay in history.</p> :
      <p>Saved {new Date(data.created + 'Z').toLocaleString()}. {data.targeted
        ? 'Only records changed by this action will be restored. Later edits to those records block undo.'
        : 'This restores the listed tables for everyone in this workspace. Later edits will be overwritten and records added since this point will be removed.'} Unsaved forms will close.</p>}
      {data.territory && data.tables.some(row => row.table === 'pmt_assignment_changes') &&
        <p>Reversed PMT transfers leave the assignment report and remain available in the audit log.</p>}
      <ul>{data.tables?.map(row => <li key={row.table}><strong>{row.table.replaceAll('_', ' ')}</strong>
        {' · '}{row.restore} to restore · {row.update} to overwrite · {row.remove} to remove</li>)}</ul>
      {failure && <p role="alert">{failure}</p>}
      <div className="filterbar">
        <label className="select-control">Type UNDO to confirm<input value={confirmation} disabled={saving || !!failure}
          autoComplete="off" onChange={event => setConfirmation(event.target.value)} /></label>
        <Button disabled={confirmation !== 'UNDO' || saving || !!failure} onClick={undo}>{saving ? 'Restoring…' : 'Run undo'}</Button>
      </div>
    </>}
    <Button disabled={saving} onClick={() => { setRevision(value => value + 1); setFailure(''); setConfirmation('') }}>Refresh undo review</Button>
  </Panel>
}
