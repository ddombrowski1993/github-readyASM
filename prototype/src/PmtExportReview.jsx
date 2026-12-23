import React, { useState } from 'react'
import { Button, Select } from './ui'
import { Grid } from './RecordTable'

export default function PmtExportReview({ review, path, busy, download, manage }) {
  const [employee, setEmployee] = useState('')
  const people = new Map(review.monthly.map(row => [String(row.employee_id), row.technician]))
  const selected = people.has(employee) ? employee : ''
  const action = (label, format, id = '') => {
    if (download) return <Button disabled={busy} onClick={() => download(format, id ? { report_employee: Number(id) } : {})}>{label}</Button>
    const params = new URLSearchParams({ variant: format === 'raw' ? 'raw' : 'active',
      format: format === 'raw' ? 'xlsx' : format, employee: id })
    return <a className="button secondary" href={'/api/' + path + '?' + params}>{label}</a>
  }
  return <section className="weekly-service pmt-export">
    <h3>Cycle export check</h3>
    <p>{review.saved} saved or proposed {review.saved === 1 ? 'stop' : 'stops'} · {review.export_rows} active {review.export_rows === 1 ? 'row' : 'rows'} · {people.size} {people.size === 1 ? 'technician' : 'technicians'} with active work</p>
    {!review.valid && <>
      <p role="alert">Export blocked. Check duplicate stops, missing stores and technician assignments before exporting.</p>
      {!!review.conflicts.length && <Grid id="schedule_item_id" columns={{ store_number: 'Store', assigned_technician: 'Assigned technician',
        technician: 'Scheduled technician', month: 'Month', schedule_date: 'Date', sequence_number: 'Stop', status: 'Status', conflict_type: 'Issue' }}
        rows={review.conflicts.map(row => ({ ...row, schedule_date: row.schedule_date?.slice(0, 10) }))} />}
      {manage && <Button destination="PMT Monthly Scheduler" onClick={manage}>Review plan in PMT scheduler</Button>}
    </>}
    <details open={!review.valid}>
      <summary>Export integrity and monthly counts</summary>
      <div className="import-counts">
        {Object.entries({canonical_rows: 'Source rows', export_rows: 'Export rows', canonical_unique_stores: 'Source stores',
          export_unique_stores: 'Export stores', duplicate_store_count: 'Duplicates', missing_store_count: 'Missing', extra_store_count: 'Extra'})
          .map(([key,label]) => <span key={key}><b>{review[key]}</b>{label}</span>)}
      </div>
      {!!review.missing_store_ids.length && <p>Missing store IDs · {review.missing_store_ids.join(', ')}</p>}
      {!!review.extra_store_ids.length && <p>Extra store IDs · {review.extra_store_ids.join(', ')}</p>}
      <Grid columns={{ technician: 'Technician', month: 'Month', stores: 'Stores in export' }} rows={review.monthly} />
    </details>
    {review.valid && !!review.export_rows && <>
      <p>Active reports cover unfinished stops across the full cycle, independent of the map filters.</p>
      {people.size === 1 && <p role="status">Only {people.values().next().value} has active stops in this schedule.</p>}
      <div className="download-row">
        {download && action('Draft route workbook', 'xlsx')}
        {action(download ? 'Draft route report PDF' : 'Active team PDF', 'pdf')}
        {action('Raw export rows Excel', 'raw')}
      </div>
      <div className="filterbar">
        <Select label="Individual technician" value={selected} onChange={setEmployee}
          options={[{value: '', label: 'Choose technician'}, ...Array.from(people, ([value, name]) => ({value, label: name + ' · #' + value}))]} />
        {selected && <>{action('Individual Excel', 'xlsx', selected)}{action('Individual PDF', 'pdf', selected)}</>}
      </div>
    </>}
  </section>
}
