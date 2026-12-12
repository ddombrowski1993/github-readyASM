import React, { useState } from 'react'
import { Button, Panel, Select } from './ui'
import { Pending, post, useResource } from './live'
import { Grid, Pager } from './workflows'

export default function TechnicianReplacement({ path, layer, group, onSaved, onExpired }) {
  const [revision, setRevision] = useState(0)
  const { data, error } = useResource(path + '/options?rev=' + revision, onExpired)
  const [form, setForm] = useState({ source: '', action: 'keep', target: '' })
  const [review, setReview] = useState(null)
  const [page, setPage] = useState(1)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [problem, setProblem] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [saved, setSaved] = useState('')
  const transfer = form.action === 'transfer'
  const choices = data?.[layer].map(person => ({ label: person.name, value: String(person.id) })) || []
  const empty = { label: 'Choose technician', value: '' }
  const change = key => value => {
    setForm({ ...form, [key]: value, target: key === 'target' ? value : '' })
    setReview(null)
    setConfirmed(false)
    setProblem('')
    setNotice('')
  }
  async function submit(apply) {
    setBusy(true)
    setProblem('')
    setNotice('')
    try {
      const result = await post(path + '/replacement', { layer, source: Number(form.source), action: form.action,
        target: transfer ? Number(form.target) : null, apply, confirm: confirmed, signature: review?.signature })
      if (apply) {
        setSaved(review.workbook)
        setNotice('Technician deactivated · ' + result.updated + ' store assignments changed.')
        setForm({ source: '', action: 'keep', target: '' })
        setReview(null)
        setRevision(value => value + 1)
        onSaved()
      } else {
        setReview(result)
        setPage(1)
      }
    } catch (failure) {
      setReview(null)
      if (failure.status === 401) onExpired()
      else setProblem(failure.message)
    } finally { setBusy(false); setConfirmed(false) }
  }
  function download(value) {
    const link = document.createElement('a')
    const url = URL.createObjectURL(new Blob([Uint8Array.from(atob(value), c => c.charCodeAt(0))],
      { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' }))
    link.href = url
    link.download = layer + '_technician_changes.xlsx'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  return <Panel title={'Deactivate or replace a ' + group + ' technician'}
    subtitle="This marks the employee inactive and refreshes technician boundaries. Published schedules, backlog and sign-in accounts stay unchanged.">
    {layer === 'pmt' && <p className="thresholds">To redistribute future stops and backlog together, use PMT transfer in Employees.</p>}
    {notice && <p role="status">{notice}</p>}
    {saved && <Button onClick={() => download(saved)}>Download saved technician changes</Button>}
    {problem && <p role="alert">{problem}</p>}
    {!data ? <Pending error={error} /> : <div className="filterbar">
      <Select label="Technician to deactivate" value={form.source} disabled={busy} onChange={change('source')} options={[empty, ...choices]} />
      <Select label="Store handling" value={form.action} disabled={busy} onChange={change('action')} options={[
        { value: 'keep', label: 'Leave stores assigned for now' }, { value: 'clear', label: 'Mark stores unassigned' },
        { value: 'transfer', label: 'Transfer all to one technician' }]} />
      {transfer && <Select label="Replacement technician" value={form.target} disabled={busy} onChange={change('target')}
        options={[empty, ...choices.filter(person => person.value !== form.source)]} />}
      <Button disabled={busy || !form.source || (transfer && !form.target)} onClick={() => submit(false)}>Review deactivation</Button>
    </div>}
    {review && <>
      <p>{review.rows.length} linked stores, including any inactive locations.</p>
      <Grid rows={review.rows.slice((page - 1) * 25, page * 25)} id="store_id" columns={{ store_number: 'Store', address: 'Address',
        city: 'City', state: 'State', current_technician: 'Current', proposed_technician: 'Proposed', review_flag: 'Review' }} />
      <Pager page={page} setPage={setPage} total={review.rows.length} allowJump />
      <Button onClick={() => download(review.workbook)}>Download deactivation review</Button>
      <label className="checkbox-row"><input type="checkbox" checked={confirmed} disabled={busy}
        onChange={event => setConfirmed(event.target.checked)} /> I reviewed the assignments and approve deactivation of {review.rows[0].current_technician}.</label>
      <Button disabled={!confirmed || busy} onClick={() => submit(true)}>Deactivate technician</Button>
    </>}
  </Panel>
}
