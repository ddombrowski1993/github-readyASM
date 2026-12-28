import React, { useRef } from 'react'
import { Plus, ArrowUp, ArrowDown, X, CornerDownRight } from 'lucide-react'
import { choice, question, info, selectable, numeric, kinds, fieldType } from './builderModel'
import { Toggle, Picks, Rules } from './BuilderRules'

export function Value({ item, k, label, patch, placeholder, number, area, max }) {
  const Field = area ? 'textarea' : 'input'
  return (
    <label>
      {label}
      <Field
        type={number ? 'number' : 'text'}
        placeholder={placeholder}
        value={item[k] ?? ''}
        maxLength={max || 2000}
        onChange={(e) =>
          patch({
            [k]: number ? (e.target.value === '' ? undefined : Number(e.target.value)) : e.target.value,
          })
        }
      />
    </label>
  )
}
export function ImagePicker({ label, value, change }) {
  const send = useRef()
  send.current = change
  async function pick(e) {
    const input = e.target,
      file = input.files[0]
    if (!file) return
    input.value = ''
    try {
      if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 12000000)
        throw Error()
      const bitmap = await createImageBitmap(file),
        canvas = document.createElement('canvas')
      const scale = Math.min(1, 960 / Math.max(bitmap.width, bitmap.height))
      canvas.width = Math.round(scale * bitmap.width)
      canvas.height = Math.round(scale * bitmap.height)
      const ctx = canvas.getContext('2d')
      ctx.fillStyle = '#fff'
      ctx.fillRect(0, 0, canvas.width, canvas.height)
      ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
      bitmap.close()
      let src = canvas.toDataURL('image/jpeg', 0.8)
      if (src.length > 290000) src = canvas.toDataURL('image/jpeg', 0.55)
      if (src.length > 290000 || !src.startsWith('data:image/jpeg;base64,')) throw Error()
      if (input.isConnected) send.current(src)
    } catch {
      window.alert('Choose a smaller JPG, PNG or WebP image up to 12 MB.')
    }
  }
  return (
    <div className="fb-row">
      {value ? (
        <>
          <img alt={label} src={value} />
          <button onClick={() => change()}>Remove {label.toLowerCase()}</button>
        </>
      ) : (
        <label>
          {label}
          <input type="file" accept="image/jpeg,image/png,image/webp" onChange={pick} />
        </label>
      )}
    </div>
  )
}

function Scoring({ q, patch }) {
  const choicesByPoint = q.options?.some((o) => o.points != null)
  const options = selectable(q),
    weighted = ['rating', 'stars', 'scale'].includes(q.type)
  function credit(o, correct) {
    const next = correct
      ? q.type === 'multi'
        ? [...(q.correct || []), o.id]
        : [o.id]
      : q.correct?.filter((i) => i !== o.id)
    patch({ correct: next, points: q.points || 1 })
  }
  return (
    <>
      <div className="fb-row">
        <Value
          item={q}
          k="points"
          number
          label="Points available"
          patch={(v) => patch({ ...v, ...(!options && !weighted ? { manual: true } : {}) })}
        />
        {(options || weighted) && (
          <Toggle checked={q.manual} onChange={(manual) => patch({ manual })}>
            Grade manually
          </Toggle>
        )}
        {q.type === 'multi' && !q.manual && !choicesByPoint && (
          <Toggle checked={q.partial} onChange={(partial) => patch({ partial })}>
            Partial credit
          </Toggle>
        )}
      </div>
      {!options && !weighted && <small>Points require a reviewer’s grade.</small>}
      {weighted && !q.manual && <small>Points scale with the selected rating.</small>}
      {options && !q.manual && (
        <Toggle
          checked={choicesByPoint}
          onChange={(byPoint) =>
            patch({
              points: q.points || 1,
              correct: undefined,
              partial: false,
              options: q.options.map((o) => ({ ...o, points: byPoint ? 0 : undefined })),
            })
          }
        >
          Set points for each choice
        </Toggle>
      )}
      {options &&
        q.options.map((o) => (
          <div key={o.id} className="fb-row fb-tint">
            <b>{o.label}</b>
            {!q.manual && choicesByPoint && (
              <Value
                item={o}
                k="points"
                number
                label="Choice points"
                patch={(v) =>
                  patch({ options: q.options.map((x) => (x === o ? { ...x, points: v.points ?? 0 } : x)) })
                }
              />
            )}
            {!q.manual && !choicesByPoint && (
              <Toggle checked={q.correct?.includes(o.id)} onChange={(v) => credit(o, v)}>
                Correct
              </Toggle>
            )}
            {['flag', 'exclude'].map((k) => (
              <Toggle
                key={k}
                checked={o[k]}
                onChange={(v) => patch({ options: q.options.map((x) => (x === o ? { ...x, [k]: v } : x)) })}
              >
                {k === 'flag' ? 'Flag for review' : 'Exclude from score'}
              </Toggle>
            ))}
          </div>
        ))}
      {(q.flagWhen || q.options?.some((o) => o.flag)) && (
        <Value
          item={q}
          k="recommendation"
          label="Suggested action for reviewers when flagged"
          area
          patch={patch}
        />
      )}
      <Value item={q} k="feedback" label="Feedback for an incorrect answer" area patch={patch} />
    </>
  )
}

export function Fields({ q, patch, prior, later, follow, can, protectedItem, allowType, quiz = false }) {
  const nested = !follow
  function change(type) {
    if (
      q.options &&
      follow &&
      !window.confirm(
        'Replace the current answer choices and grading settings? Linked choices must be detached first.',
      )
    )
      return
    const item = question(type, q.text)
    patch({
      ...Object.fromEntries(Object.keys(q).map((k) => [k, undefined])),
      ...item,
      id: q.id,
      description: q.description,
      image: q.image,
      when: q.when,
      hideWhen: q.hideWhen,
      required: info(item) || type === 'calculated' ? false : q.required,
    })
  }
  const field = (k, label, opts = {}) => <Value item={q} k={k} label={label} patch={patch} {...opts} />
  const options = q.options || []
  const list = (k, label) => (
    <Value
      item={{ [k]: (q[k] || []).join('\n') }}
      k={k}
      label={label + ' · one per line'}
      area
      patch={(v) => patch({ [k]: v[k].split('\n') })}
    />
  )
  const addable = !protectedItem && ['choice', 'multi', 'dropdown', 'matrix', 'ranking'].includes(q.type)
  const bounds = numeric(q) || ['repeat', 'measurement'].includes(q.type)
  const scoring = can.scoring && !nested && !info(q) && !['repeat', 'calculated'].includes(q.type)
  const numericSources = prior.filter(numeric)
  return (
    <>
      {can.questions ? (
        <>
          <div className="fb-row">
            {allowType && (
              <select aria-label="Question type" value={q.type} onChange={(e) => change(e.target.value)}>
                {Object.entries(kinds).map(([label, types]) => (
                  <optgroup label={label} key={label}>
                    {Object.entries(types)
                      .filter(([type]) => type !== 'calculated' || can.logic)
                      .filter(
                        ([type]) => !nested || (!info({ type }) && !['repeat', 'calculated'].includes(type)),
                      )
                      .map(([type, name]) => (
                        <option key={type} value={type}>
                          {name}
                        </option>
                      ))}
                  </optgroup>
                ))}
              </select>
            )}
            {!info(q) && q.type !== 'calculated' && (
              <Toggle checked={q.required} onChange={(required) => patch({ required })}>
                Required
              </Toggle>
            )}
          </div>
          {q.type !== 'divider' && (
            <textarea
              className="fb-title"
              aria-label="Question text"
              rows="2"
              placeholder={info(q) ? 'Write your message' : 'Ask a question'}
              value={q.text}
              maxLength={2000}
              onChange={(e) => patch({ text: e.target.value })}
            />
          )}
          {fieldType(q) && <small>Suggestions depend on the respondent’s directory permissions.</small>}
          {(options.length > 0 || addable) && (
            <div className="fb-grid">
              {options.map((o, i) => (
                <div className="fb-row fb-choice" key={o.id}>
                  <span>{i + 1}</span>
                  <input
                    aria-label={'Choice ' + (i + 1)}
                    maxLength={200}
                    value={o.label}
                    onFocus={(e) => {
                      if (/^Option [0-9]+$/.test(o.label)) e.target.select()
                    }}
                    onChange={(e) =>
                      patch({ options: options.map((x) => (x === o ? { ...x, label: e.target.value } : x)) })
                    }
                  />
                  {addable && (
                    <button
                      disabled={options.length <= 2}
                      aria-label={'Remove ' + o.label}
                      onClick={() =>
                        patch({
                          options: options.filter((x) => x !== o),
                          correct: q.correct?.filter((x) => x !== o.id),
                        })
                      }
                    >
                      <X size={16} />
                    </button>
                  )}
                  {!nested && can.logic && selectable(q) && (
                    <button
                      className="fb-follow"
                      aria-label={'Add Follow-Up to ' + o.label}
                      onClick={() => follow(i)}
                    >
                      <CornerDownRight size={16} />
                      Add Follow-Up
                    </button>
                  )}
                </div>
              ))}
              {addable && options.length < 100 && (
                <div>
                  <button
                    onClick={() => patch({ options: [...options, choice('Option ' + (options.length + 1))] })}
                  >
                    <Plus size={16} />
                    Add choice
                  </button>
                </div>
              )}
            </div>
          )}
          {q.type === 'matrix' && list('rows', 'Rows')}
          {q.type === 'measurement' && list('units', 'Units')}
        </>
      ) : (
        <div className="fb-summary">
          {q.text && <h3 className="fb-title">{q.text}</h3>}
          {q.description && <p>{q.description}</p>}
          {q.image && <img alt="Supporting image" src={q.image} />}
          {!scoring && options.length > 0 && <small>{options.map((o) => o.label).join(' · ')}</small>}
        </div>
      )}
      {q.type === 'repeat' && (
        <>
          {can.logic && (
            <label>
              Number of entries
              <select
                value={q.countFrom || ''}
                onChange={(e) => patch({ countFrom: e.target.value || undefined })}
              >
                <option value="">Add entries manually</option>
                {prior
                  .filter((x) => x.type === 'quantity')
                  .map((x) => (
                    <option value={x.id} key={x.id}>
                      From {x.text}
                    </option>
                  ))}
              </select>
            </label>
          )}
          {can.questions &&
            q.fields.map((f, i) => {
              function adjust(d) {
                const fields = q.fields.filter((x) => x !== f)
                if (d) fields.splice(i + d, 0, f)
                patch({ fields })
              }
              return (
                <details key={f.id}>
                  <summary>
                    {i + 1}. {f.text || 'New field'}
                  </summary>
                  <div className="fb-grid">
                    <Fields
                      q={f}
                      can={can}
                      allowType={!protectedItem}
                      protectedItem={protectedItem}
                      prior={[]}
                      patch={(v) => patch({ fields: q.fields.map((x) => (x === f ? { ...f, ...v } : x)) })}
                    />
                    <div className="fb-row">
                      <button disabled={!i} onClick={() => adjust(-1)} aria-label="Move field up">
                        <ArrowUp size={16} />
                      </button>
                      <button
                        disabled={i === q.fields.length - 1}
                        onClick={() => adjust(1)}
                        aria-label="Move field down"
                      >
                        <ArrowDown size={16} />
                      </button>
                      {!protectedItem && (
                        <button disabled={q.fields.length < 2} onClick={() => adjust(0)}>
                          Remove field
                        </button>
                      )}
                    </div>
                  </div>
                </details>
              )
            })}
          {can.questions && (
            <button
              disabled={q.fields.length >= 30}
              onClick={() => patch({ fields: [...q.fields, question('text')] })}
            >
              <Plus size={16} />
              Add field to group
            </button>
          )}
        </>
      )}
      {can.logic && q.type === 'calculated' && (
        <>
          <select
            aria-label="Calculation"
            value={q.operation}
            onChange={(e) => patch({ operation: e.target.value })}
          >
            {['sum', 'difference', 'average', 'product'].map((x) => (
              <option key={x} value={x}>
                {x}
              </option>
            ))}
          </select>
          {numericSources.length ? (
            <Picks
              options={numericSources.map((x) => ({ ...x, label: x.text }))}
              values={q.operands}
              change={(operands) => patch({ operands })}
            />
          ) : (
            <small>Add a numeric question first.</small>
          )}
        </>
      )}
      {can.questions && q.type === 'image' && (
        <ImagePicker label="Image" value={q.image} change={(image) => patch({ image })} />
      )}
      {can.questions && bounds && (
        <div className="fb-row">
          {field('min', 'Minimum', { number: true })}
          {field('max', 'Maximum', { number: true })}
        </div>
      )}
      {can.questions &&
        ['photo', 'file'].includes(q.type) &&
        field('max', 'Maximum files (1–10)', { number: true, placeholder: '1' })}
      {!nested && (
        <>
          {can.questions && !info(q) && (
            <details>
              <summary>Explanation & image</summary>
              <div className="fb-grid">
                {field('description', 'Explain how to answer', { area: true })}
                <ImagePicker label="Supporting image" value={q.image} change={(image) => patch({ image })} />
              </div>
            </details>
          )}
          {scoring && (
            <details open={quiz || (!can.questions && !can.logic) || undefined}>
              <summary>Scoring & review{q.points ? ' · ' + q.points + ' pt' : ''}</summary>
              <div className="fb-grid">
                <Scoring q={q} patch={patch} />
              </div>
            </details>
          )}
          {can.logic && (!info(q) || prior.some((x) => !info(x))) && (
            <details open={(!can.questions && !can.scoring) || undefined}>
              <summary>Conditions & navigation</summary>
              <Rules q={q} prior={prior} later={later} patch={patch} />
            </details>
          )}
        </>
      )}
    </>
  )
}
