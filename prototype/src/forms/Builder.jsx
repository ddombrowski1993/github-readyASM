import React, { useRef, useState } from 'react'
import {
  FoldVertical,
  Undo2,
  Redo2,
  List,
  Workflow,
  Plus,
  Settings2,
  Copy,
  Trash2,
  ArrowUp,
  ArrowDown,
  GripVertical,
  ChevronDown,
  ChevronRight,
  ArrowUpLeft,
  Focus,
  ZoomIn,
  ZoomOut,
  Maximize,
} from 'lucide-react'
import {
  actions,
  question,
  tests,
  section,
  duplicate,
  dependencyError,
  labels,
  descendants,
  parentId,
  match,
} from './builderModel'
import { categories } from './templates'
import { Rules, Toggle, explain } from './BuilderRules'
import { Fields, Value, ImagePicker } from './BuilderFields'
import './builder.css'

const Lesson = React.lazy(() => import('./Lesson'))
function Settings({ doc, patch, role, can }) {
  const val = (k, label, opts = {}) => <Value item={doc} k={k} label={label} patch={patch} {...opts} />
  const select = (k, label, opts) => (
    <label>
      {label}
      <select value={doc[k] || Object.keys(opts)[0]} onChange={(e) => patch({ [k]: e.target.value })}>
        {Object.entries(opts).map(([v, name]) => (
          <option key={v} value={v}>
            {name}
          </option>
        ))}
      </select>
    </label>
  )
  return (
    <div className="fb-grid">
      {can.settings && (
        <>
          <div className="fb-cols">
            {select('category', 'Category', Object.fromEntries(categories.map((k) => [k, k])))}
            {select('layout', 'Layout', {
              continuous: 'Scroll',
              section: 'One section',
              question: 'One question',
              inspection: 'Walkthrough',
            })}
            {select('theme', 'Theme', {
              neutral: 'Neutral',
              blue: 'Corporate blue',
              green: 'Forest green',
              slate: 'Slate',
              charcoal: 'Charcoal',
              violet: 'Violet',
            })}
            {select('density', 'Spacing', { comfortable: 'Comfortable', compact: 'Compact' })}
            {select('progress', 'Progress', { bar: 'Progress bar', count: 'Count' })}
            {val('minutes', 'Estimated minutes', { number: true })}
          </div>
          {val('instructions', 'Instructions', { area: true })}
          {role && role !== 'Portal' && (
            <React.Suspense fallback={null}>
              <Lesson role={role} value={doc.lesson} change={(lesson) => patch({ lesson })} />
            </React.Suspense>
          )}
          <ImagePicker label="Cover image" value={doc.cover} change={(cover) => patch({ cover })} />
          <div className="fb-cols">
            {val('maxAttempts', 'Maximum attempts', { number: true })}
            {val('timeLimit', 'Time limit (minutes)', { number: true })}
          </div>
          {Object.entries({
            shuffleQuestions: 'Shuffle questions',
            shuffleAnswers: 'Shuffle choices',
          }).map(([k, v]) => (
            <Toggle key={k} checked={doc[k]} onChange={(b) => patch({ [k]: b })}>
              {v}
            </Toggle>
          ))}
        </>
      )}
      {can.scoring && (
        <div className="fb-cols">
          {val('passing', 'Passing score (%)', { number: true })}
          <Toggle checked={doc.release} onChange={(release) => patch({ release })}>
            Show score after submission
          </Toggle>
        </div>
      )}
    </div>
  )
}

function usesLogic(item) {
  return [...actions, 'jump', 'countFrom', 'operation', 'operands'].some((k) => item[k] != null)
}

function moved(items, from, to) {
  const copy = items.slice()
  copy.splice(to, 0, ...copy.splice(from, 1))
  return copy
}
// Long forms keep every card in the DOM for keyboard navigation and search.
// Let the browser defer layout below the viewport and reuse measured heights.
const deferredCard = { contentVisibility: 'auto', containIntrinsicBlockSize: 'auto 54px' }
const deferredConditional = { ...deferredCard, containIntrinsicBlockSize: 'auto 96px' }

export default function Builder({ doc, onChange, role, rights, initialSettings = false }) {
  const authorized = (key) => !rights || rights.includes('edit') || rights.includes(key)
  const can = Object.fromEntries(['questions', 'settings', 'logic', 'scoring'].map((k) => [k, authorized(k)]))
  const permissions = { questions: 'questions', settings: 'settings', logic: 'branching', scoring: 'scoring' }
  const allowed = Object.keys(permissions)
    .filter((k) => can[k])
    .map((k) => permissions[k])

  const { sections } = doc,
    list = sections.flatMap((s) => s.questions)
  // A limited editor receives no scoring metadata. Keep the IDs, types and
  // sections of existing questions intact so hidden keys survive a draft save.
  const [original] = useState(() => new Set([...sections, ...list].map((item) => item.id)))
  const protectedItem = (item) => !can.scoring && original.has(item.id)
  const canClone = (items) => can.logic || !items.some(usesLogic)
  const canRemove = (items) => canClone(items) && !items.some(protectedItem)
  const references = new Set()
  if (!can.logic) {
    for (const item of [...sections, ...list]) {
      for (const key of actions) tests(item[key]).forEach((c) => references.add(c.id))
      tests(item.jump?.when).forEach((c) => references.add(c.id))
      if (item.countFrom) references.add(item.countFrom)
      item.operands?.forEach((id) => references.add(id))
    }
  }
  const [current, set] = useState(list[0]?.id || null)
  const [tree, show] = useState(false),
    [settings, tune] = useState(can.settings && (initialSettings || !can.questions))
  const [focus, pin] = useState(null),
    [zoom, scale] = useState(1),
    [search, find] = useState('')
  const [folded, fold] = useState({})
  const [drag, grab] = useState(null)
  const history = useRef({ past: [], future: [] }).current
  const map = new Map([...sections, ...list].map((q) => [q.id, q]))
  const parents = new Set()
  const trails = new Map()
  for (const q of list) {
    const p = parentId(q)
    if (p) parents.add(p)
    trails.set(q.id, trails.has(p) ? [...trails.get(p), map.get(p)] : [])
  }
  const focused = focus && map.get(focus) ? descendants(list, map.get(focus)) : null
  function change(value, check = false) {
    if (!allowed.length) return false
    const next = { ...doc, ...value }
    const error = check && dependencyError(next.sections)
    if (error) {
      window.alert(error)
      return false
    }
    const field = check ? null : document.activeElement
    if (
      !field ||
      !['TEXTAREA', 'INPUT'].includes(field.tagName) ||
      field !== history.field ||
      Date.now() - history.time > 1000
    ) {
      history.past = [...history.past.slice(-39), doc]
    }
    history.time = Date.now()
    history.field = field
    history.future = []
    onChange(next)
    return true
  }
  function back(forward = false) {
    const { past, future } = history
    ;(forward ? past : future).push(doc)
    history.field = null
    onChange((forward ? future : past).pop())
    fold({})
    pin(null)
    find('')
  }
  function go(q, edit = true) {
    find('')
    fold({})
    set(q.id)
    if (!focused?.some((x) => x.id === q.id)) pin(null)
    requestAnimationFrame(() => {
      const node = document.getElementById('fb-' + q.id)
      node?.scrollIntoView({ block: 'nearest' })
      if (edit) node?.querySelector('.fb-title')?.focus({ preventScroll: true })
    })
  }
  function toggle(id) {
    fold({ ...folded, [id]: !folded[id] })
  }
  const crumbs = (q) => trails.get(q.id)
  function insert(s, items, at) {
    const questions = s.questions.slice()
    questions.splice(at, 0, ...items)
    if (change({ sections: sections.map((x) => (x === s ? { ...s, questions } : x)) }, true)) go(items[0])
  }
  function move(q, destination, index) {
    const branch = descendants(list, q)
    if (!can.questions || branch.some((item) => protectedItem(item) && !destination.questions.includes(item)))
      return
    if (branch.includes(destination.questions[index])) return
    const prefix = destination.questions.slice(0, index).filter((x) => !branch.includes(x))
    const updated = sections.map((s) => {
      const questions = s.questions.filter((x) => !branch.includes(x))
      if (s === destination) questions.splice(prefix.length, 0, ...branch)
      return { ...s, questions }
    })
    if (change({ sections: updated }, true)) go(q, false)
  }
  function remove(items, s) {
    if (
      !window.confirm(
        'Remove ' +
          (s
            ? 'this section'
            : items.length > 1
              ? 'this branch of ' + items.length + ' questions'
              : 'this question') +
          ' from this draft?',
      )
    )
      return
    if (
      change(
        {
          sections: sections
            .filter((x) => x !== s)
            .map((x) => ({ ...x, questions: x.questions.filter((q) => !items.includes(q)) })),
        },
        true,
      )
    ) {
      set(null)
      pin(null)
    }
  }
  const icon = (name, Icon, click, disabled = false) => (
    <button disabled={disabled} title={name} aria-label={name} onClick={click}>
      <Icon size={17} />
    </button>
  )
  const add = (s, i = s.questions.length) => {
    const type =
      { 'Quiz or Test': 'choice', Survey: 'choice', Inspection: 'yesna', Checklist: 'ack' }[doc.category] ||
      'text'
    insert(s, [question(type)], i)
  }
  function render(q, s, si, i) {
    const path = crumbs(q)
    if (
      search
        ? !q.text.toLowerCase().includes(search.toLowerCase())
        : path.some((p) => folded[p.id] && (!focused || focused.includes(p)))
    )
      return null
    if (focused && !focused.includes(q)) return null
    const selected = q.id === current
    const edit = selected && !folded[q.id]
    const n = list.indexOf(q),
      indent = Math.max(0, path.length - (focused ? crumbs(focused[0]).length : 0))
    const branch = edit ? descendants(list, q) : []
    const end = s.questions.lastIndexOf(branch.filter((x) => s.questions.includes(x)).at(-1)) + 1
    const after = () => add(s, end)
    const next = edit && s.questions[end]
    const nextBranch = next ? descendants(s.questions, next) : []
    const previous = edit && s.questions[i - 1]
    const prevSibling = previous && [...crumbs(previous), previous].find((p) => parentId(p) === parentId(q))
    const follow = (index) => insert(s, [question('yesno', '', { when: match(q, index) })], end)
    const patch = (value) => {
      const updated = { ...q, ...value }
      const changed = q.type !== updated.type
      if (changed && list.some((x) => parentId(x) === q.id)) {
        window.alert('Detach follow-ups before changing this question type.')
        return
      }
      const check = changed || q.options?.length > updated.options?.length
      change(
        {
          sections: sections.map((x) =>
            x === s ? { ...s, questions: s.questions.map((item) => (item === q ? updated : item)) } : x,
          ),
        },
        check,
      )
    }
    const active = selected || path.some((p) => p.id === current)
    const explanation = explain(q, map)
    return (
      <div
        key={q.id}
        style={{ '--branch': Math.min(indent, tree ? 12 : 4) }}
        className={'fb-branch' + (indent ? ' fb-linked' : '') + (active ? ' fb-active' : '')}
      >
        <article
          id={'fb-' + q.id}
          className={'fb-card' + (edit ? ' fb-edit' : '')}
          style={edit || list.length < 50 ? undefined : explanation ? deferredConditional : deferredCard}
          onDragOver={(e) => {
            if (drag && (can.scoring || s.questions.includes(drag))) e.preventDefault()
          }}
          onDrop={(e) => {
            if (drag) {
              e.preventDefault()
              move(drag, s, i)
              grab(null)
            }
          }}
        >
          <div className="fb-row fb-head">
            {can.questions && (
              <span
                draggable
                onDragStart={(e) => {
                  e.dataTransfer.setData('text/plain', q.id)
                  grab(q)
                }}
                onDragEnd={() => grab(null)}
                title="Drag to another question"
              >
                <GripVertical size={18} />
              </span>
            )}
            <button
              className="fb-select"
              onClick={() => {
                if (edit) set(null)
                else {
                  set(q.id)
                  fold({ ...folded, [q.id]: false })
                }
              }}
            >
              <small>
                {n + 1} · {labels[q.type]}
                {q.required && ' · Required'}
                {q.points ? ' · ' + q.points + ' pt' : ''}
              </small>
              {!edit && <strong>{q.text || labels[q.type]}</strong>}
            </button>
            {parents.has(q.id) &&
              icon('Focus on branch', Focus, () => {
                go(q, false)
                pin(q.id)
              })}
            {(edit || parents.has(q.id) || folded[q.id]) &&
              icon(folded[q.id] ? 'Expand' : 'Collapse', folded[q.id] ? ChevronRight : ChevronDown, () =>
                toggle(q.id),
              )}
          </div>
          {edit && path.length > 0 && (
            <div className="fb-row fb-crumb">
              {path.length > 2 && (
                <select aria-label="Earlier parents" value="" onChange={(e) => go(map.get(e.target.value))}>
                  <option value="" disabled>
                    {path.length - 2} earlier questions
                  </option>
                  {path.slice(0, -2).map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.text || 'Parent'}
                    </option>
                  ))}
                </select>
              )}
              {path.slice(-2).map((p) => (
                <button key={p.id} onClick={() => go(p)}>
                  <ArrowUpLeft size={14} />
                  {p.text || 'Parent'}
                </button>
              ))}
            </div>
          )}
          {explanation && <small className="fb-when">{explanation}</small>}
          {edit && (
            <>
              <Fields
                q={q}
                can={can}
                protectedItem={protectedItem(q)}
                allowType={!protectedItem(q) && (can.logic || (!references.has(q.id) && !usesLogic(q)))}
                patch={patch}
                prior={list.slice(0, n)}
                later={sections.slice(si + 1)}
                follow={follow}
                quiz={doc.category === 'Quiz or Test'}
              />
              {(can.questions || (can.logic && q.when)) && (
                <div className="fb-row fb-actions">
                  {can.questions && (
                    <>
                      {icon(
                        'Move up',
                        ArrowUp,
                        () =>
                          move(
                            q,
                            s,
                            prevSibling && s.questions.includes(prevSibling)
                              ? s.questions.indexOf(prevSibling)
                              : i - 1,
                          ),
                        i === 0 || path.includes(previous),
                      )}
                      {icon(
                        'Move down',
                        ArrowDown,
                        () => move(q, s, s.questions.indexOf(nextBranch.at(-1)) + 1),
                        !next,
                      )}
                      {canClone(branch) &&
                        icon('Duplicate branch', Copy, () => insert(s, duplicate(branch), end))}
                      {canRemove(branch) && icon('Delete branch', Trash2, () => remove(branch))}
                      {sections.length > 1 && !branch.some(protectedItem) && (
                        <select
                          aria-label="Move to section"
                          value=""
                          onChange={(e) => move(q, map.get(e.target.value))}
                        >
                          <option value="" disabled>
                            Move to section
                          </option>
                          {sections
                            .filter((x) => x !== s)
                            .map((x) => (
                              <option value={x.id} key={x.id}>
                                {x.title}
                              </option>
                            ))}
                        </select>
                      )}
                      <button onClick={() => add(s, i)}>Insert before</button>
                      <button onClick={after}>Insert after</button>
                    </>
                  )}
                  {can.logic && q.when && (
                    <button onClick={() => patch({ when: undefined })}>Make main question</button>
                  )}
                </div>
              )}
            </>
          )}
        </article>
        {can.questions && !tree && i !== s.questions.length - 1 && (
          <button
            className="fb-between"
            aria-label={'Insert question after ' + (n + 1)}
            onClick={() => add(s, i + 1)}
          >
            <Plus size={16} />
          </button>
        )}
      </div>
    )
  }
  return (
    <div className={'fb' + (tree ? ' fb-tree' : '')}>
      <div className="fb-bar fb-row">
        <button
          aria-pressed={!tree}
          onClick={() => {
            show(false)
            pin(null)
          }}
        >
          <List size={17} />
          List
        </button>
        <button aria-pressed={tree} onClick={() => show(true)}>
          <Workflow size={17} />
          Tree
        </button>
        {allowed.length > 0 && icon('Undo', Undo2, () => back(), !history.past.length)}
        {allowed.length > 0 && icon('Redo', Redo2, () => back(true), !history.future.length)}
        {icon('Collapse all', FoldVertical, () => {
          set(null)
          fold({})
        })}
        {tree && (
          <>
            {icon('Zoom out', ZoomOut, () => scale(zoom - 0.1), zoom <= 0.7)}
            {icon('Zoom in', ZoomIn, () => scale(zoom + 0.1), zoom >= 1.4)}
            {icon('Fit to width', Maximize, () => scale(1))}
          </>
        )}
        <input
          aria-label="Find question"
          type="search"
          placeholder="Find a question"
          value={search}
          onChange={(e) => find(e.target.value)}
        />
        {focused && (
          <button
            onClick={() => {
              pin(null)
              fold({})
            }}
          >
            Show full form
          </button>
        )}
      </div>
      <div className="fb-card fb-intro" data-form-panel="settings" tabIndex={-1}>
        {can.settings ? (
          <>
            <textarea
              rows={1}
              aria-label="Form title"
              placeholder="Untitled form"
              value={doc.title}
              maxLength={160}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.nativeEvent.isComposing) {
                  e.preventDefault()
                  e.target.nextElementSibling.focus()
                }
              }}
              onChange={(e) => change({ title: e.target.value.replace(/[\r\n]+/g, ' ') })}
            />
            <textarea
              aria-label="Description"
              rows="1"
              placeholder="Add a description"
              maxLength={2000}
              value={doc.description || ''}
              onChange={(e) => change({ description: e.target.value })}
            />
          </>
        ) : (
          <>
            <h2>{doc.title || 'Untitled form'}</h2>
            {doc.description && <p>{doc.description}</p>}
          </>
        )}
        {allowed.length < 4 && (
          <small className="fb-access">
            {allowed.length ? 'You can edit ' + allowed.join(', ') + '.' : 'View only'}
            {can.questions &&
              !can.scoring &&
              ' Existing question types and choice counts stay fixed to preserve grading.'}
          </small>
        )}
        <div className="fb-row">
          <small>
            {doc.category} · {list.length} questions
          </small>
          {(can.settings || can.scoring) && (
            <button aria-expanded={settings} onClick={() => tune(!settings)}>
              <Settings2 size={16} />
              {can.settings ? 'Design & settings' : 'Scoring settings'}
            </button>
          )}
        </div>
        {settings && <Settings role={role} doc={doc} patch={change} can={can} />}
      </div>
      <div className="fb-work" style={{ zoom: tree ? zoom : 1 }}>
        {sections.map((s, i) => {
          const patch = (value) =>
            change({ sections: sections.map((x) => (x === s ? { ...s, ...value } : x)) })
          const reposition = (to) => change({ sections: moved(sections, i, to) }, true)
          const prior = sections.slice(0, i).flatMap((x) => x.questions)
          if (
            (search || focused) &&
            !s.questions.some(
              (q) => (!focused || focused.includes(q)) && q.text.toLowerCase().includes(search.toLowerCase()),
            )
          )
            return null
          return (
            <section key={s.id} id={'fb-' + s.id}>
              <div className="fb-row fb-section">
                {icon(
                  folded[s.id] ? 'Expand section' : 'Collapse section',
                  folded[s.id] ? ChevronRight : ChevronDown,
                  () => toggle(s.id),
                )}
                {can.questions ? (
                  <input
                    aria-label={'Section ' + (i + 1) + ' title'}
                    value={s.title}
                    maxLength={160}
                    onChange={(e) => patch({ title: e.target.value })}
                  />
                ) : (
                  <h3>{s.title}</h3>
                )}
                {(can.questions || can.scoring || (can.logic && prior.length > 0)) &&
                  icon('Section settings', Settings2, () => toggle('edit' + s.id))}
              </div>
              {explain(s, map) && <small className="fb-when">{explain(s, map)}</small>}
              {folded['edit' + s.id] && (
                <div className="fb-card">
                  {can.questions && (
                    <Value item={s} k="instructions" label="Section instructions" area patch={patch} />
                  )}
                  {can.scoring && <Value item={s} k="weight" label="Score weight (%)" number patch={patch} />}
                  {can.logic && <Rules q={s} prior={prior} patch={patch} />}
                  {can.questions && (
                    <div className="fb-row">
                      {icon('Move section up', ArrowUp, () => reposition(i - 1), !i)}
                      {icon(
                        'Move section down',
                        ArrowDown,
                        () => reposition(i + 1),
                        i === sections.length - 1,
                      )}
                      {canClone([s, ...s.questions]) &&
                        icon('Duplicate section', Copy, () =>
                          change(
                            {
                              sections: [
                                ...sections.slice(0, i + 1),
                                duplicate(s.questions, s),
                                ...sections.slice(i + 1),
                              ],
                            },
                            true,
                          ),
                        )}
                      {canRemove([s, ...s.questions]) &&
                        icon('Delete section', Trash2, () => remove(s.questions, s), sections.length === 1)}
                    </div>
                  )}
                </div>
              )}
              {(!folded[s.id] || search) && (
                <>
                  {s.questions.map((q, j) => render(q, s, i, j))}
                  {can.questions && (
                    <button className="fb-add" onClick={() => add(s)}>
                      <Plus size={17} />
                      Add Question
                    </button>
                  )}
                </>
              )}
            </section>
          )
        })}
      </div>
      {can.questions && (
        <button
          onClick={() => {
            const s = section('Section ' + (sections.length + 1))
            change({ sections: [...sections, s] })
            go(s, false)
            requestAnimationFrame(() =>
              document
                .getElementById('fb-' + s.id)
                ?.querySelector('input')
                ?.select(),
            )
          }}
        >
          <Plus size={17} />
          Add Section
        </button>
      )}
    </div>
  )
}
