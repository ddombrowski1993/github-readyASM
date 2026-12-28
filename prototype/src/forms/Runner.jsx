import React, { useState, useMemo, useRef, useEffect, useId } from 'react'
import {
  Check,
  ChevronLeft,
  ChevronRight,
  Star,
  Camera,
  Upload,
  Plus,
  Minus,
  Pencil,
  NotebookPen,
  X,
} from 'lucide-react'
import { evaluate, ordered, filled, newRow } from './logic'
import { id, info, fieldType } from './builderModel'
import { explain } from './BuilderRules'
import './runner.css'

function Files({ q, v = [], set, context }) {
  const [error, show] = useState('')
  const photo = q.type === 'photo',
    { preview, upload, fileUrl, lock } = context
  async function add(e) {
    let file = e.target.files[0]
    e.target.value = ''
    if (!file) return
    lock(true)
    show('')
    try {
      if (!['image/jpeg', 'image/png', !photo && 'application/pdf'].includes(file.type))
        throw Error('Choose a supported file type.')
      if (file.type.startsWith('image/') && file.size > 5 * 1024 * 1024 && file.size <= 20 * 1024 * 1024) {
        const bitmap = await createImageBitmap(file)
        const scale = Math.min(1, 2200 / Math.max(bitmap.width, bitmap.height))
        const canvas = document.createElement('canvas')
        canvas.width = Math.round(bitmap.width * scale)
        canvas.height = Math.round(bitmap.height * scale)
        canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height)
        bitmap.close()
        const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.86))
        if (blob) file = new File([blob], file.name, { type: blob.type })
      }
      if (file.size > 5 * 1024 * 1024) throw Error('Choose a smaller image or a document up to 5 MB.')
      let item
      if (preview) {
        const url = await new Promise((resolve, reject) => {
          const reader = new FileReader()
          reader.onload = () => resolve(reader.result)
          reader.onerror = () => reject(Error('Could not open that file.'))
          reader.readAsDataURL(file)
        })
        item = { id: id(), name: file.name, type: file.type, url }
      } else item = await upload(file)
      set([...v, item])
    } catch (e) {
      show(e.message || 'Could not upload. Try again.')
    } finally {
      lock(false)
    }
  }
  return (
    <>
      {v.map((f) => {
        const url = f.url?.startsWith('data:image/') ? f.url : fileUrl?.(f.id)
        return (
          <div className="fr-file" key={f.id}>
            {url && f.type.startsWith('image/') && <img loading="lazy" src={url} alt={f.name} />}
            <div className="fr-row">
              <b>{f.name}</b>
              <button onClick={() => set(v.filter((i) => i.id !== f.id))}>
                <X size={16} />
                Remove
              </button>
            </div>
            <input
              aria-label={'Note for ' + f.name}
              maxLength={2000}
              placeholder="Add a file note"
              value={f.note || ''}
              onChange={(e) => set(v.map((i) => (i.id === f.id ? { ...f, note: e.target.value } : i)))}
            />
          </div>
        )
      })}
      {v.length < (q.max ?? 1) && (
        <div className="fr-row">
          {photo && (
            <label className="fr-upload">
              <Camera size={18} />
              Take photo
              <input type="file" capture="environment" accept="image/jpeg,image/png" onChange={add} />
            </label>
          )}
          <label className="fr-upload">
            <Upload size={18} />
            {photo ? 'Choose image' : 'Choose file'}
            <input
              type="file"
              accept={photo ? 'image/jpeg,image/png' : 'image/jpeg,image/png,application/pdf'}
              onChange={add}
            />
          </label>
          <small>{photo ? 'JPG or PNG' : 'JPG, PNG or PDF'}</small>
        </div>
      )}
      {error && <span role="alert">{error}</span>}
    </>
  )
}

function Repeat({ q, v = [], set, context }) {
  return (
    <>
      {v.map((row, index) => {
        const patch = (part) => set(v.map((r) => (r === row ? { ...row, ...part } : r)))
        return (
          <div className="fr-item" key={row.id}>
            <div className="fr-row">
              <b>
                {q.text} {index + 1}
              </b>
              {!q.countFrom && v.length > (q.min ?? 0) && (
                <button
                  onClick={() => {
                    if (confirm('Remove this entry and its attachments?')) set(v.filter((r) => r !== row))
                  }}
                >
                  <X size={16} />
                  Remove
                </button>
              )}
            </div>
            {q.fields.map((f) => (
              <Field
                key={f.id}
                q={f}
                v={row.answers[f.id]}
                set={(x) => patch({ answers: { ...row.answers, [f.id]: x } })}
                note={row.notes?.[f.id]}
                annotate={(x) => patch({ notes: { ...row.notes, [f.id]: x } })}
                context={context}
              />
            ))}
          </div>
        )
      })}
      {!q.countFrom && v.length < (q.max ?? 10) && (
        <button onClick={() => set([...v, newRow()])}>
          <Plus size={16} />
          Add another
        </button>
      )}
      {!!q.countFrom && !v.length && <small>No entries for the current quantity.</small>}
    </>
  )
}

function Measure({ v, set, q }) {
  const [unit, pick] = useState(v?.unit ?? q.units[0])
  return (
    <div className="fr-measure">
      <input
        aria-label={q.text}
        type="number"
        step="any"
        inputMode="decimal"
        value={v?.value ?? ''}
        onChange={(e) => set(e.target.value ? { value: +e.target.value, unit } : null)}
      />
      <select
        aria-label="Units"
        value={unit}
        onChange={(e) => {
          pick(e.target.value)
          if (v) set({ ...v, unit: e.target.value })
        }}
      >
        {q.units.map((u) => (
          <option key={u}>{u}</option>
        ))}
      </select>
    </div>
  )
}

function Control(props) {
  const list = useId()
  const { q, v, set, context } = props
  const { type: t, options: opts } = q
  const input = { value: v ?? '', 'aria-label': q.text, onChange: (e) => set(e.target.value) }
  const choices = opts?.map((o) => (
    <option value={o.id} key={o.id}>
      {o.label}
    </option>
  ))
  if (t === 'repeat') return <Repeat {...props} />
  if (t === 'photo' || t === 'file') return <Files {...props} />
  if (t === 'measurement') return <Measure {...props} />
  if (t === 'calculated') return <output>{v ?? '—'}</output>
  if (t === 'matrix')
    return q.rows.map((row) => (
      <label key={row}>
        {row}
        <select
          value={v?.[row] ?? ''}
          onChange={(e) => {
            const next = { ...v, [row]: e.target.value }
            if (!next[row]) delete next[row]
            set(next)
          }}
        >
          <option value="">Choose…</option>
          {choices}
        </select>
      </label>
    ))
  if (t === 'dropdown')
    return (
      <select {...input}>
        <option value="">Choose…</option>
        {choices}
      </select>
    )
  if (t === 'long') return <textarea {...input} maxLength={10000} rows={3} />
  if (t === 'text' || fieldType(q)) {
    const values = Array.from(
      new Set([...(context.directory?.[t] || []), ...(opts?.map((o) => o.label) || [])]),
    )
    return (
      <>
        <input
          {...input}
          autoComplete="off"
          list={values.length ? list : undefined}
          maxLength={500}
          inputMode={t === 'storeNumber' ? 'numeric' : 'text'}
          placeholder="Your answer"
        />
        {!!values.length && (
          <datalist id={list}>
            {values.map((name, i) => (
              <option key={i}>{name}</option>
            ))}
          </datalist>
        )}
      </>
    )
  }
  if (['date', 'datetime', 'time'].includes(t))
    return <input {...input} type={t === 'datetime' ? 'datetime-local' : t} />
  if (['quantity', 'percent', 'number'].includes(t)) {
    const quantity = t === 'quantity',
      lo = q.min ?? 0,
      hi = q.max ?? 1e12
    return (
      <div className="fr-row">
        {quantity && (
          <button
            aria-label={'Decrease ' + q.text}
            disabled={v == null || v <= lo}
            onClick={() => set(v - 1)}
          >
            <Minus size={18} />
          </button>
        )}
        <input
          {...input}
          inputMode={quantity ? 'numeric' : 'decimal'}
          type="number"
          min={q.min}
          max={q.max}
          step={quantity ? '1' : 'any'}
          onChange={(e) => {
            const x = e.target.value
            if (!quantity || x === '' || (Number.isInteger(+x) && +x >= 0)) set(x === '' ? null : +x)
          }}
        />
        {quantity && (
          <button
            aria-label={'Increase ' + q.text}
            disabled={v >= hi}
            onClick={() => set(Math.max(lo, (v ?? 0) + 1))}
          >
            <Plus size={18} />
          </button>
        )}
        {t === 'percent' && '%'}
      </div>
    )
  }
  if (['rating', 'stars', 'scale'].includes(t)) {
    const lo = q.min ?? 1,
      hi = q.max ?? (t === 'scale' ? 10 : 5)
    return (
      <div className="fr-row">
        {Array.from({ length: Math.max(0, Math.min(51, 1 + hi - lo)) }, (_, i) => i + lo).map((n) => (
          <button
            aria-pressed={v === n}
            aria-label={String(n)}
            key={n}
            onClick={() => set(n === v ? null : n)}
          >
            {t === 'stars' && n ? <Star fill={n <= v ? 'currentColor' : 'none'} size={20} /> : n}
          </button>
        ))}
      </div>
    )
  }
  const multi = t === 'multi' || t === 'ranking'
  const order =
    t === 'ranking'
      ? [...(v || []).map((i) => opts.find((o) => o.id === i)), ...opts.filter((o) => !v?.includes(o.id))]
      : opts
  return (
    <>
      {multi && (
        <small>
          {t === 'ranking'
            ? 'Choose in order, starting with your first choice. Tap again to remove.'
            : 'Choose all that apply.'}
        </small>
      )}
      <div className="fr-choices">
        {order.map((o) => {
          const active = multi ? !!v?.includes(o.id) : v === o.id
          return (
            <button
              key={o.id}
              aria-pressed={active}
              onClick={() =>
                set(
                  multi
                    ? active
                      ? v.filter((i) => i !== o.id)
                      : [...(v || []), o.id]
                    : active
                      ? null
                      : o.id,
                )
              }
            >
              <span>
                {active && (t === 'ranking' ? v.indexOf(o.id) + 1 : <Check size={14} strokeWidth={3} />)}
              </span>
              {o.label}
            </button>
          )
        })}
      </div>
    </>
  )
}

function Field(props) {
  const { q, note, annotate, context, error } = props
  const [open, toggle] = useState(!!note)
  if (q.type === 'divider') return <hr />
  return (
    <div className="fr-field" data-q={q.id} data-type={q.type} tabIndex={-1}>
      {q.text && (
        <h3>
          {q.text} {!q.required && !info(q) && q.type !== 'calculated' && <small>Optional</small>}
        </h3>
      )}
      {q.description && <p>{q.description}</p>}
      {q.image && /^data:image\/(jpeg|png);base64,/.test(q.image) && <img src={q.image} alt={q.text} />}
      {context.preview && q.when && (
        <details>
          <summary>Why is this visible?</summary>
          <small>{explain({ when: q.when }, context.lookup)}</small>
        </details>
      )}
      {!info(q) && (
        <>
          {(q.min != null || q.max != null) &&
            ['quantity', 'number', 'percent', 'measurement'].includes(q.type) && (
              <small>
                {[q.min != null ? 'Minimum ' + q.min : '', q.max != null ? 'Maximum ' + q.max : '']
                  .filter(Boolean)
                  .join(' · ')}
              </small>
            )}
          <Control {...props} />
          {error && <span role="alert">{error}</span>}
          {q.noteRequired ? (
            <b>Required note</b>
          ) : (
            <button className="fr-note" aria-expanded={open} onClick={() => toggle(!open)}>
              <NotebookPen size={15} />
              {open ? 'Close note' : note ? 'View note' : 'Add note'}
            </button>
          )}
          {(open || q.noteRequired) && (
            <textarea
              aria-label={'Note for ' + q.text}
              required={!!q.noteRequired}
              placeholder={q.noteRequired ? 'Explain your answer' : 'Add a detail'}
              rows={2}
              value={note || ''}
              maxLength={2000}
              onChange={(e) => annotate(e.target.value)}
            />
          )}
        </>
      )}
    </div>
  )
}

function label(q, v) {
  if (!filled(v)) return 'Unanswered'
  const choice = (i) => q.options?.find((o) => o.id === i)?.label ?? String(i)
  if (q.type === 'repeat') return v.length + ' entries'
  if (q.type === 'matrix')
    return Object.entries(v)
      .map(([k, x]) => k + ' · ' + choice(x))
      .join(', ')
  if (q.type === 'measurement') return v.value + ' ' + v.unit
  return Array.isArray(v) ? v.map((x) => x.name || choice(x)).join(', ') : choice(v)
}

function Timer({ deadline }) {
  const [now, tick] = useState(Date.now)
  useEffect(() => {
    const t = setInterval(() => tick(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  const left = Math.max(0, Math.ceil((new Date(deadline) - now) / 1000))
  return (
    <b>
      {left
        ? Math.floor(left / 60) + ':' + String(left % 60).padStart(2, '0') + ' remaining'
        : 'Time expired'}
    </b>
  )
}

export default function Runner({
  doc,
  data = {},
  onChange,
  onSubmit,
  onExit,
  upload,
  fileUrl,
  preview,
  saving,
  directory,
  seed,
  deadline,
}) {
  const [position, go] = useState(0)
  const [review, show] = useState(false)
  const [busy, lock] = useState(false)
  const [missing, filter] = useState(false)
  const root = useRef()
  const form = useMemo(() => ordered(doc, seed), [doc, seed])
  const state = useMemo(() => evaluate(form, data), [form, data])
  const { answers, notes, sections, total, done, issues } = state
  const questions = sections.flatMap((s) => s.questions).filter((q) => !info(q))
  const lookup = new Map(questions.map((q) => [q.id, q]))
  const context = { preview, upload, fileUrl, lock, directory, lookup }
  const pages =
    doc.layout === 'question'
      ? sections.flatMap((s) => s.questions.map((q) => [{ ...s, questions: [q] }]))
      : doc.layout === 'section'
        ? sections.map((s) => [s])
        : [sections]
  const index = Math.max(0, Math.min(position, pages.length - 1))
  const errors = Object.keys(issues).length
  function jump(i, review = false, item) {
    show(review)
    go(i)
    requestAnimationFrame(() => {
      const el = item
        ? Array.from(root.current?.querySelectorAll('[data-q]') || []).find((e) => e.dataset.q === item)
        : root.current
      el?.focus({ preventScroll: true })
      el?.scrollIntoView({ block: 'start' })
    })
  }
  function patch(values) {
    const next = evaluate(form, { answers, notes, ...values })
    if (next.lost && !confirm('This change removes answers or files that no longer apply. Continue?')) return
    onChange({ ...data, answers: next.answers, notes: next.notes })
  }
  return (
    <div className="fr-run" data-tone={doc.theme} data-density={doc.density} ref={root} tabIndex={-1}>
      <div className="fr-intro">
        {doc.cover && /^data:image\/(jpeg|png);base64,/.test(doc.cover) && <img src={doc.cover} alt="" />}
        <small>
          {doc.category === 'Blank Form' ? 'Form' : doc.category}
          {!!doc.minutes && ' · About ' + doc.minutes + ' min'}
        </small>
        <h2>{doc.title || 'Untitled form'}</h2>
        {doc.description && <p>{doc.description}</p>}
        {doc.instructions && <p>{doc.instructions}</p>}
      </div>
      <div className="fr-progress">
        <div className="fr-row">
          {total > 0 ? (
            <b>
              {done} of {total} required
            </b>
          ) : (
            <b>{questions.length} questions</b>
          )}
          {deadline && <Timer deadline={deadline} />}
          {busy ? (
            <span>Uploading…</span>
          ) : (
            !review && (
              <button disabled={!!saving} onClick={() => jump(index, true)}>
                Review
              </button>
            )
          )}
        </div>
        {doc.progress !== 'count' && total > 0 && <progress max={total} value={done} />}
      </div>
      <fieldset disabled={busy || !!saving}>
        {review ? (
          <div className="fr-grid">
            <h2>Review your answers</h2>
            {!!errors && (
              <button aria-pressed={missing} onClick={() => filter(!missing)}>
                {missing ? 'Show all answers' : 'Show ' + errors + ' to check'}
              </button>
            )}
            {questions
              .filter((q) => !missing || !errors || issues[q.id])
              .map((q) => (
                <button
                  key={q.id}
                  className="fr-review"
                  onClick={() =>
                    jump(
                      pages.findIndex((p) => p.some((s) => s.questions.includes(q))),
                      false,
                      q.id,
                    )
                  }
                >
                  <span>
                    {q.text}
                    <b data-error={!!issues[q.id]}>{issues[q.id] || label(q, answers[q.id])}</b>
                  </span>
                  <Pencil size={17} />
                </button>
              ))}
          </div>
        ) : (
          (pages[index] || []).map((s) => (
            <section key={s.id} className="fr-grid">
              <div className="fr-heading">
                <h2>{s.title}</h2>
                {s.instructions && <p>{s.instructions}</p>}
              </div>
              {s.questions.map((q) => (
                <Field
                  key={q.id}
                  q={q}
                  v={answers[q.id]}
                  note={notes[q.id]}
                  context={context}
                  error={filled(answers[q.id]) && issues[q.id]}
                  set={(v) => patch({ answers: { ...answers, [q.id]: v } })}
                  annotate={(v) => patch({ notes: { ...notes, [q.id]: v } })}
                />
              ))}
            </section>
          ))
        )}
        <div className="fr-row fr-next">
          {(review || index > 0) && (
            <button onClick={() => jump(review ? index : index - 1)}>
              <ChevronLeft size={16} />
              {review ? 'Back' : 'Previous'}
            </button>
          )}
          {onExit && (
            <button onClick={() => onExit({ ...data, answers, notes })}>
              {preview ? 'Exit preview' : 'Save and exit'}
            </button>
          )}
          {review ? (
            <button
              className="fr-main"
              disabled={!!errors}
              onClick={() => onSubmit({ ...data, answers, notes })}
            >
              Submit
            </button>
          ) : index + 1 < pages.length ? (
            <button className="fr-main" onClick={() => jump(index + 1)}>
              Next
              <ChevronRight size={16} />
            </button>
          ) : (
            <button className="fr-main" onClick={() => jump(index, true)}>
              Review answers
            </button>
          )}
        </div>
      </fieldset>
    </div>
  )
}
