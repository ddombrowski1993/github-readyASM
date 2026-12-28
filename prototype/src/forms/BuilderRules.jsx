import React from 'react'
import { X, Plus } from 'lucide-react'
import { selectable, numeric, info, tests } from './builderModel'

const names = {
  when: 'Show',
  hideWhen: 'Hide',
  requireWhen: 'Make required',
  noteWhen: 'Require a note',
  flagWhen: 'Flag for review',
  endWhen: 'Finish form',
  jump: 'Go to section',
}
const ops = {
  answered: 'is answered',
  blank: 'is blank',
  eq: 'equals',
  ne: 'does not equal',
  contains: 'contains',
  notContains: 'does not contain',
  gt: 'is greater than',
  gte: 'is at least',
  lt: 'is less than',
  lte: 'is at most',
  between: 'is between',
  includes: 'includes',
  any: 'includes any',
  all: 'includes all',
}
const test = (id, op = 'answered') => ({ id, op })
const group = (rule) => (rule.rules ? rule : { mode: 'and', rules: [rule] })
export const Toggle = ({ checked, onChange, children }) => (
  <label className="fb-toggle">
    <input type="checkbox" checked={!!checked} onChange={(e) => onChange(e.target.checked)} />
    {children}
  </label>
)
export function Picks({ options, values = [], change }) {
  return (
    <div className="fb-row">
      {options.map((o) => (
        <Toggle
          key={o.id}
          checked={values.includes(o.id)}
          onChange={(v) => change(v ? [...values, o.id] : values.filter((i) => i !== o.id))}
        >
          {o.label}
        </Toggle>
      ))}
    </div>
  )
}
function Condition({ item, questions, change }) {
  const q = questions.find((x) => x.id === item.id),
    choice = q && selectable(q)
  const more =
    !q || ['photo', 'file', 'matrix', 'ranking', 'repeat', 'measurement'].includes(q.type)
      ? []
      : q.type === 'multi'
        ? ['includes', 'any', 'all']
        : choice
          ? ['eq', 'ne']
          : numeric(q) || q.type === 'calculated'
            ? ['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'between']
            : ['eq', 'ne', 'contains', 'notContains']
  const many = ['any', 'all'].includes(item.op)
  return (
    <>
      <select aria-label="Source question" value={item.id} onChange={(e) => change(test(e.target.value))}>
        {!q && <option value={item.id}>Select another question</option>}
        {questions.map((x, i) => (
          <option key={x.id} value={x.id}>
            {i + 1} · {x.text || 'Untitled'}
          </option>
        ))}
      </select>
      <select
        aria-label="Comparison"
        value={item.op}
        onChange={({ target: { value } }) => {
          const r = test(item.id, value)
          if (more.includes(value))
            r.value = choice ? (['any', 'all'].includes(value) ? [] : q.options[0].id) : ''
          change(r)
        }}
      >
        {[...more, 'answered', 'blank'].map((k) => (
          <option key={k} value={k}>
            {ops[k]}
          </option>
        ))}
      </select>
      {more.includes(item.op) &&
        (many ? (
          <Picks options={q.options} values={item.value} change={(value) => change({ ...item, value })} />
        ) : choice ? (
          <select
            aria-label="Match answer"
            value={item.value}
            onChange={(e) => change({ ...item, value: e.target.value })}
          >
            {q.options.map((o) => (
              <option key={o.id} value={o.id}>
                {o.label}
              </option>
            ))}
          </select>
        ) : (
          (item.op === 'between' ? ['value', 'value2'] : ['value']).map((k) => (
            <input
              key={k}
              type={numeric(q) ? 'number' : 'text'}
              aria-label={k === 'value' ? 'Match value' : 'Upper limit'}
              value={item[k] ?? ''}
              onChange={(e) => change({ ...item, [k]: e.target.value })}
            />
          ))
        ))}
    </>
  )
}
function Group({ rule, questions, change, depth = 0 }) {
  const g = group(rule)
  function update(i, v) {
    const rules = g.rules.map((r, j) => (j === i ? v : r)).filter(Boolean)
    change(rules.length ? { ...g, rules } : undefined)
  }
  const extra = test(questions[0]?.id)
  return (
    <div className="fb-logic">
      {g.rules.length > 1 && (
        <select
          aria-label="Combine conditions"
          value={g.mode}
          onChange={(e) => change({ ...g, mode: e.target.value })}
        >
          <option value="and">All conditions (AND)</option>
          <option value="or">Any condition (OR)</option>
        </select>
      )}
      {g.rules.map((item, i) =>
        item.rules ? (
          <Group key={i} questions={questions} rule={item} depth={depth + 1} change={(v) => update(i, v)} />
        ) : (
          <div key={i} className="fb-row">
            <Condition questions={questions} item={item} change={(v) => update(i, v)} />
            <button aria-label="Remove condition" onClick={() => update(i)}>
              <X size={16} />
            </button>
          </div>
        ),
      )}
      <div className="fb-row">
        <button disabled={!questions.length} onClick={() => change({ ...g, rules: [...g.rules, extra] })}>
          <Plus size={15} />
          Condition
        </button>
        {depth < 3 && (
          <button
            disabled={!questions.length}
            onClick={() => change({ ...g, rules: [...g.rules, group(extra)] })}
          >
            <Plus size={15} />
            Group
          </button>
        )}
      </div>
    </div>
  )
}
export function Rules({ q, prior, later, patch }) {
  const section = !!q.questions
  const input = (x) => !info(x)
  return (
    <div className="fb-grid">
      {Object.entries(names).map(([key, name]) => {
        const self = ['noteWhen', 'flagWhen', 'endWhen', 'jump'].includes(key)
        const sources = (self ? [...prior, q] : prior).filter(input)
        if (
          ((section || info(q)) && (self || key === 'requireWhen')) ||
          (key === 'jump' && !later?.length) ||
          (!sources.length && !q[key])
        )
          return null
        const navigate = key === 'jump',
          rule = navigate ? q.jump?.when : q[key]
        const change = (v) => patch({ [key]: navigate && v ? { to: q.jump?.to || later[0].id, when: v } : v })
        return (
          <div key={key}>
            <Toggle checked={rule} onChange={(v) => change(v ? test(sources.at(-1).id) : undefined)}>
              {name} when…
            </Toggle>
            {rule && (
              <>
                {navigate && (
                  <label>
                    Destination
                    <select
                      value={q.jump.to}
                      onChange={(e) => patch({ jump: { ...q.jump, to: e.target.value } })}
                    >
                      {later.map((x) => (
                        <option key={x.id} value={x.id}>
                          {x.title}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                <Group rule={rule} questions={sources} change={change} />
              </>
            )}
          </div>
        )
      })}
    </div>
  )
}
export function explain(q, lookup) {
  const describe = (r) => {
    if (r.rules) return '(' + r.rules.map(describe).join(' ' + r.mode + ' ') + ')'
    const src = lookup.get(r.id)
    const value = [r.value]
      .flat()
      .map((v) => src?.options?.find((o) => o.id === v)?.label ?? v)
      .join(', ')
    return [src?.text || 'Untitled', ops[r.op], value, r.value2].filter((v) => v !== undefined).join(' ')
  }
  return Object.keys(names)
    .filter((k) => q[k])
    .map(
      (k) =>
        names[k] +
        (k === 'jump' ? ' ' + lookup.get(q.jump.to)?.title : '') +
        ' when ' +
        describe(k === 'jump' ? q.jump.when : q[k]),
    )
    .join(' · ')
}
