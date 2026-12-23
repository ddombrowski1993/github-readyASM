import { useDraftGuard } from './draftGuard'
import React, { useState } from 'react'
import { Button, Select } from './ui'
import { api } from './live'
import { Grid } from './RecordTable'

export default function WeeklyPmUpload({ path, onExpired }) {
  const now = new Date()
  const [week, setWeek] = useState(new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10))
  const [file, setFile] = useState(null)
  const [mapping, setMapping] = useState({})
  const [review, setReview] = useState(null)
  const [dirty, setDirty] = useState(false)
  const [confirmed, setConfirmed] = useState(false)
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useDraftGuard(() => !!file && !result)
  async function upload(save) {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const params = new URLSearchParams({ name: file.name, week, mapping: JSON.stringify(mapping),
        ...(save ? { confirm: true, review: review.review } : {}),
      })
      const response = await api(path + '?' + params, {
        method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file,
      })
      setConfirmed(false)
      if (save) {
        setReview(null)
        setResult(response)
      } else {
        setReview(response)
        setMapping(response.mapping)
        setDirty(false)
        setResult(null)
      }
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setError(failure.message)
    } finally { setBusy(false) }
  }

  function reset() {
    setReview(null); setResult(null); setConfirmed(false); setError('')
  }

  return <div>
    <div className="filterbar form-fields">
      <label className="select-control">Week ending <input aria-label="Week ending" disabled={busy} type="date" value={week}
        onChange={event => { setWeek(event.target.value); reset() }} /></label>
      <label className="select-control">Weekly PM workbook <input aria-label="Weekly PM workbook" disabled={busy} type="file" accept=".xlsx,.csv"
        onChange={event => { const next = event.target.files[0]
          if (!next) return
          event.target.value = ''
          if (file && !result && !window.confirm('Discard the previous weekly PM workbook and its mappings?')) return
          setFile(next); setMapping({}); reset() }} /></label>
      {file && <span>Selected workbook · {file.name}</span>}
      {file && !result && <Button disabled={busy} onClick={() => {
        if (window.confirm('Discard the weekly PM workbook and its mappings?')) {
          setFile(null); setMapping({}); reset()
        }
      }}>Cancel PM import</Button>}
      <Button variant="primary" disabled={busy || !file || !week} onClick={() => upload(false)}>Preview PM import</Button>
    </div>
    {review && <>
      <div className="filterbar form-fields">{Object.entries(review.fields).map(([key, label]) => <Select key={key} disabled={busy} label={'Workbook ' + label}
        value={mapping[key] == null ? '' : String(mapping[key])}
        options={[{ value: '', label: 'Detect automatically' }, ...review.columns.map((column, index) => ({ value: String(index), label: column }))]}
        onChange={value => {
          const next = { ...mapping }
          if (value === '') delete next[key]
          else next[key] = Number(value)
          setMapping(next); setDirty(true); setConfirmed(false)
        }} />)}</div>
      {dirty ? <p role="status">Preview the mapping again before importing.</p> : <>
        <p>{review.matched} matched work orders out of {review.row_count} uploaded rows.</p>
        {review.missing.length > 0 && <p role="alert">Map the missing columns: {review.missing.join(', ')}.</p>}
        <Grid rows={review.preview} columns={Object.fromEntries(
          Object.entries(review.fields).filter(([key]) => key in (review.preview[0] ?? {})),
        )} />
        <label className="checkbox-row"><input type="checkbox" checked={confirmed}
          onChange={event => setConfirmed(event.target.checked)} /> Confirm importing matched PM work orders</label>
        <Button variant="primary" disabled={busy || !confirmed || !review.matched || !!review.missing.length}
          onClick={() => upload(true)}>Import PM report</Button>
      </>}
    </>}
    {result && <p role="status">Imported {result.matched} rows. {result.created} created and {result.updated} updated.</p>}
    {error && <p role="alert">{error}</p>}
  </div>
}
