import React, { useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  BadgeCheck,
  BookOpen,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  Eye,
  FolderOpen,
  Lock,
  Users,
  Search,
  ShieldCheck,
  Star,
  Send,
  ClipboardList,
  Play,
} from 'lucide-react'
import { People } from './Distribution'
import { labels } from './builderModel'
import { explain } from './BuilderRules'
import Runner from './Runner'
import './catalog.css'

const subjects = [
  'Maintenance',
  'Store inspections',
  'Technician assessments',
  'Equipment',
  'Training',
  'Safety',
  'Team management',
  'Operational reporting',
  'New site turnover',
  'Vendor assessments',
  'General surveys',
  'Other',
]
const folders = {
  main: 'Approved collection',
  shared: 'Shared Forms Library',
  pending: 'Approval queue',
  policies: 'Editing policies',
}
const prompts = {
  purpose: 'Purpose',
  audience: 'Intended audience',
  benefit: 'Expected benefit',
  visibility: 'Proposed results visibility',
}
const rules = {
  questions: 'Edit questions',
  logic: 'Change branching',
  scoring: 'Set scores and answer keys',
  settings: 'Change settings',
  share: 'Share forms and links',
  assign: 'Manage assignments',
  manage: 'Manage collaborators',
  visibility: 'Manage results access',
  publish: 'Publish versions',
  retire: 'Archive and restore',
  approve: 'Approve organization requests',
}
const access = {
  ...rules,
  edit: 'Full editing',
  view: 'View drafts',
  respond: 'Respond',
  review: 'Review responses',
  aggregate: 'View summaries',
  export: 'Export reports',
  copy: 'Copy with answer keys',
}
const status = {
  pending: 'Awaiting approval',
  approved: 'Approved',
  changes: 'Changes requested',
  declined: 'Declined',
  retired: 'Retired',
  cancelled: 'Cancelled',
}
const date = (value) =>
  value && new Date(value).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
const toggle = (arr, id) => (arr.includes(id) ? arr.filter((x) => x !== id) : [...arr, id])
const title = 'New Site Turnover Survey'
const modeTitle = (mode) => (mode === 'live' ? 'Live form' : 'Template')
const humanScope = (scope) => (scope === 'regional' ? 'Regional' : 'Organization-wide')
const keyFor = (item, section) => ({ form: item.id, version: item.version, section })

function Category({ value, change, all = false }) {
  return (
    <select aria-label="Category" value={value} onChange={(e) => change(e.target.value)}>
      {all && <option value="">All categories</option>}
      {subjects.map((name) => (
        <option key={name}>{name}</option>
      ))}
    </select>
  )
}

function Mode({ value, change }) {
  return (
    <div className="fc-modes">
      {['template', 'live'].map((k) => (
        <button key={k} aria-pressed={value === k} onClick={() => change(k)}>
          {k === 'template' ? <Copy size={18} /> : <ClipboardList size={18} />}
          {k === 'template' ? 'Share as a template' : 'Share a live form'}
        </button>
      ))}
    </div>
  )
}

function useOperation() {
  const [busy, wait] = useState(false),
    [error, fail] = useState(''),
    [notice, say] = useState('')
  const inFlight = useRef(false)
  async function run(fn) {
    if (inFlight.current) return
    inFlight.current = true
    wait(true)
    fail('')
    say('')
    try {
      await fn()
    } catch (e) {
      fail(e.message)
    } finally {
      wait(false)
      inFlight.current = false
    }
  }
  return {
    busy,
    run,
    fail,
    say,
    feedback: (
      <>
        {error && <p role="alert">{error}</p>}
        {notice && (
          <p role="status" className="fc-success">
            <Check size={17} />
            {notice}
          </p>
        )}
      </>
    ),
  }
}

function PublishListing({ form, nominate, cancel, save }) {
  const previous = form.proposal || {},
    sharing = form.sharing || {}
  const defaults = {
    Inspection: 'Store inspections',
    Survey: 'General surveys',
    'Quiz or Test': 'Training',
    'Employee Assessment': 'Technician assessments',
  }
  const [category, choose] = useState(
    [nominate && previous.category, sharing.category, defaults[form.doc?.category]].find((v) =>
      subjects.includes(v),
    ) || 'Other',
  )
  const [mode, set] = useState((nominate && previous.mode) || sharing.mode || 'template')
  const [selected, restrict] = useState(sharing.audience === 'selected')
  const [people, select] = useState(sharing.people || [])
  const [proposal, write] = useState(
    Object.fromEntries(Object.keys(prompts).map((k) => [k, previous[k] || ''])),
  )
  const [region, scope] = useState(previous.scope === 'regional' ? previous.region : '')
  const chain = new Set()
  for (
    let p = form.people.find((p) => p.id === form.owner);
    p && !chain.has(p.id);
    p = form.people.find((u) => u.id === p.manager)
  ) {
    chain.add(p.id)
  }
  const managers = form.people.filter((p) => p.role === 'Manager' && (chain.size === 0 || chain.has(p.id)))
  const blocked = nominate
    ? Object.values(proposal).some((v) => !v.trim()) ||
      (region && !managers.some((p) => p.id === Number(region)))
    : selected && !people.length
  function submit() {
    if (nominate) {
      save(
        'nominate',
        form.version,
        {
          proposal: {
            ...proposal,
            category,
            mode,
            scope: region ? 'regional' : 'organization',
            ...(region && { region: Number(region) }),
          },
        },
        'Submitted for approval.',
      )
    } else if (
      window.confirm(
        'Share version ' +
          form.version +
          ' as a ' +
          modeTitle(mode).toLowerCase() +
          ' with ' +
          (selected ? people.length + ' selected accounts' : 'all eligible Field Planner users') +
          '?',
      )
    ) {
      save(
        'share',
        form.version,
        {
          sharing: {
            category,
            mode,
            audience: selected ? 'selected' : 'all',
            people: selected ? people : [],
          },
        },
        'Shared in the library.',
      )
    }
  }
  return (
    <div className="fd-stack fc-sub">
      <h3>
        {nominate ? 'Request official status' : 'Share in the library'} · Version {form.version}
      </h3>
      <Mode value={mode} change={set} />
      <details>
        <summary>Who can see results?</summary>
        <p>The form owner can review and export all responses.</p>
        {form.grants
          .filter((g) => g.rights.some((k) => ['aggregate', 'review'].includes(k)))
          .map((g) => (
            <p key={g.user_id}>
              {form.people.find((p) => p.id === g.user_id)?.name || 'Other authorized account'} ·{' '}
              {g.rights.includes('review') ? 'Individual responses' : 'Summaries'}
              {g.regional ? ' · Reporting area only' : ''}
              {g.rights.includes('export') ? ' · Export' : ''}
            </p>
          ))}
        <small>Sharing a form leaves these permissions unchanged.</small>
      </details>
      <small>
        {mode === 'template'
          ? 'People can start a separate form without receiving submissions, grading keys or collaborator access.'
          : 'People can respond to this published version. Submissions appear under the original form and follow its results permissions.'}
      </small>
      <div className="fd-grid">
        <label>
          Category
          <Category value={category} change={choose} />
        </label>
        {nominate ? (
          <label>
            Approval scope
            <select value={region} onChange={(e) => scope(e.target.value)}>
              <option value="">Organization-wide</option>
              {managers.map((p) => (
                <option value={p.id} key={p.id}>
                  Region · {p.name}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <label>
            Show to
            <select
              value={selected ? 'selected' : 'all'}
              onChange={(e) => restrict(e.target.value === 'selected')}
            >
              <option value="all">All eligible Field Planner users</option>
              <option value="selected">Selected people or groups</option>
            </select>
          </label>
        )}
      </div>
      {nominate ? (
        <>
          <div className="fc-pairs">
            {Object.entries(prompts).map(([key, label]) => (
              <label key={key}>
                {label}
                <textarea
                  rows={2}
                  maxLength={1200}
                  value={proposal[key]}
                  onChange={(e) => write({ ...proposal, [key]: e.target.value })}
                  required
                />
              </label>
            ))}
          </div>
          <small>
            All four fields are required. The visibility proposal describes the intended audience and leaves
            existing permissions in place.
          </small>
        </>
      ) : (
        selected && (
          <People
            people={form.people.filter((p) => p.id > 0 || p.role === 'Coordinator' || p.creator)}
            ids={people}
            select={select}
            owner={form.owner}
          />
        )
      )}
      <div className="fa-row">
        <button className="primary" disabled={blocked} onClick={submit}>
          <Send size={16} />
          {nominate ? 'Send for review' : 'Share version ' + form.version}
        </button>
        <button onClick={cancel}>Cancel</button>
      </div>
    </div>
  )
}

export function Sharing({ form, request, refresh, entry }) {
  const [dialog, open] = useState(entry === 'Library' ? 'library' : entry === 'Approval' ? 'approval' : '')
  const { busy, run, say, feedback } = useOperation()
  const pending = form.proposal?.status === 'pending' || form.nominated
  const shared = form.shared_version,
    official = form.approved_version
  if (!form.version || !form.rights.includes('share')) return null
  function save(operation, version, params, message) {
    run(async () => {
      await request('listing', { operation, version, ...params })
      open('')
      await refresh()
      say(message)
    })
  }
  const active = form.status === 'published'
  const showShare = active && official !== form.version
  const canNominate = active && !pending && official !== form.version
  return (
    <div className="fd fc fa-box" data-form-panel="library" tabIndex={-1}>
      <fieldset disabled={busy} className="fd-stack">
        <div className="fa-row fa-between">
          <h3 className="fa-row">
            <FolderOpen size={20} />
            Library &amp; official approval
          </h3>
          <span className="fa-pill">Version {form.version}</span>
        </div>
        {!shared && !official && !pending && (
          <p>
            Share with colleagues now or ask a reviewer to add this version to Official Forms.
            Both options keep results permissions unchanged.
          </p>
        )}
        {form.dirty && <small>Unpublished changes stay in your draft.</small>}
        {!!official && (
          <div className="fc-band">
            <BadgeCheck size={17} />
            Official Forms · Version {official} · {modeTitle(form.official?.mode)} ·{' '}
            {humanScope(form.official?.scope)}
          </div>
        )}
        {!!shared && (
          <div className="fa-row fa-between">
            <span>
              Shared Forms Library · Version {shared} · {modeTitle(form.sharing?.mode)} ·{' '}
              {form.sharing?.audience === 'selected' ? 'Selected people' : 'All eligible users'}
            </span>
            <button
              onClick={() =>
                window.confirm(
                  'Remove this listing from the shared library? Existing copies and submissions are preserved.',
                ) && save('unshare', shared, {}, 'Removed from the shared library.')
              }
            >
              Stop sharing
            </button>
          </div>
        )}
        {form.proposal && status[form.proposal.status] && (
          <div className="fc-sub fd-stack">
            <div className="fa-row fa-between">
              <strong>
                {status[form.proposal.status]} · Version {form.proposal.version}
              </strong>
              {pending && (
                <button
                  onClick={() =>
                    window.confirm('Cancel this approval request?') &&
                    save(
                      'cancel',
                      form.proposal.version,
                      { request: form.proposal.request },
                      'Approval request cancelled.',
                    )
                  }
                >
                  Cancel request
                </button>
              )}
            </div>
            {form.proposal.feedback && <p>Reviewer feedback · {form.proposal.feedback}</p>}
            {form.proposal.purpose && (
              <details>
                <summary>Request details</summary>
                <Proposal proposal={form.proposal} />
              </details>
            )}
          </div>
        )}
        {(dialog === 'approval' ? canNominate : dialog === 'library' && showShare) ? (
          <PublishListing form={form} nominate={dialog === 'approval'} cancel={() => open('')} save={save} />
        ) : (
          <div className="fa-row">
            {showShare && (
              <button onClick={() => open('library')}>
                <Users size={17} />
                {shared ? 'Update library listing' : 'Share to library'}
              </button>
            )}
            {canNominate && (
              <button onClick={() => open('approval')}>
                <BadgeCheck size={17} />
                Submit for Official Approval
              </button>
            )}
            {!active && <small>Reopen submissions to offer a published version in the library.</small>}
          </div>
        )}
        {feedback}
      </fieldset>
    </div>
  )
}

function Proposal({ proposal }) {
  return (
    <dl className="fc-pairs">
      {Object.entries(prompts).map(([k, label]) => (
        <div key={k}>
          <dt>{label}</dt>
          <dd>{proposal[k]}</dd>
        </div>
      ))}
    </dl>
  )
}

function Preview({ doc }) {
  const [data, change] = useState({}),
    [done, finish] = useState(false),
    [key, reset] = useState(0)
  function restart() {
    change({})
    finish(false)
    reset(key + 1)
  }
  return (
    <div className="fa-stack">
      <div className="fa-row fa-between">
        <strong>Test preview · Sample answers stay on this page</strong>
        <button onClick={restart}>Reset preview</button>
      </div>
      {done ? (
        <p role="status" className="fc-success">
          <Check size={16} />
          Preview complete. No response was submitted.
        </p>
      ) : (
        <Runner key={key} doc={doc} data={data} onChange={change} onSubmit={() => finish(true)} preview />
      )}
    </div>
  )
}

function Outline({ doc }) {
  const lookup = new Map(doc.sections.flatMap((s) => [s, ...s.questions]).map((s) => [s.id, s]))
  return (
    <details className="fc-outline">
      <summary>
        All questions and branches ({doc.sections.reduce((n, s) => n + s.questions.length, 0)})
      </summary>
      {doc.sections.map((s) => (
        <div key={s.id}>
          <h3>{s.title}</h3>
          <small>{explain(s, lookup)}</small>
          <ol>
            {s.questions.map((q) => (
              <li key={q.id}>
                <strong>{q.text}</strong>{' '}
                <small>
                  {labels[q.type]}
                  {q.required ? ' · Required' : ''}
                </small>
                {!!q.options?.length && <p>{q.options.map((o) => o.label).join(' · ')}</p>}
                {!!q.fields?.length && <p>{q.fields.map((o) => o.text).join(' · ')}</p>}
                <small>{explain(q, lookup)}</small>
              </li>
            ))}
          </ol>
        </div>
      ))}
    </details>
  )
}

function Review({ item, info, decide }) {
  const [comment, write] = useState('')
  const p = info.proposal || item.proposal
  const [testing, tryout] = useState(false)
  if (!p) return null
  function submit(operation) {
    const verb = {
      approve: 'Approve this version for ' + humanScope(p.scope).toLowerCase() + ' use',
      decline: 'Decline this request',
      changes: 'Request changes',
    }[operation]
    if (window.confirm(verb + '?')) decide(operation, { request: p.request, feedback: comment.trim() })
  }
  return (
    <>
      <div className="fa-box fd-stack">
        <div className="fa-row fa-between">
          <h3>
            {item.title} · Version {item.version}
          </h3>
          <span className="fa-pill">
            {humanScope(p.scope)} · {modeTitle(p.mode)}
          </span>
        </div>
        <small>
          {item.author} · {p.category} · {item.uses || 0} {item.uses === 1 ? 'adopter' : 'adopters'} ·{' '}
          {item.copies || 0} {item.copies === 1 ? 'copy' : 'copies'}
        </small>
        {info.doc.description && <p>{info.doc.description}</p>}
        <Proposal proposal={p} />
        <div className="fa-row">
          <b>Existing permissions</b>
          {info.permissions?.length ? (
            info.permissions.map((v, i) => (
              <span key={i} className="fa-pill">
                {access[v.right] || v.right} · {v.count}
                {v.regional ? ' regional' : ''}
              </span>
            ))
          ) : (
            <small>No additional grants</small>
          )}
        </div>
        <Outline doc={info.doc} />
        <div>
          <button onClick={() => tryout(!testing)} aria-expanded={testing}>
            <Eye size={16} />
            {testing ? 'Hide preview' : 'Test form'}
          </button>
        </div>
        {testing && <Preview doc={info.doc} />}
      </div>
      {item.canApprove && !item.owned && (
        <div className="fa-box fd-stack">
          <label>
            Reviewer feedback
            <textarea
              rows={2}
              value={comment}
              maxLength={1200}
              placeholder="Required for a decline or change request"
              onChange={(e) => write(e.target.value)}
            />
          </label>
          <small>
            Approval lists this published version in Official Forms. Existing results permissions stay in
            place.
          </small>
          <div className="fa-row">
            <button className="primary" onClick={() => submit('approve')}>
              <BadgeCheck size={18} />
              Approve for {p.scope === 'regional' ? 'region' : 'organization'}
            </button>
            <button disabled={!comment.trim()} onClick={() => submit('changes')}>
              Request changes
            </button>
            <button disabled={!comment.trim()} onClick={() => submit('decline')}>
              Decline
            </button>
          </div>
        </div>
      )}
    </>
  )
}

function Policy({ item, info, save }) {
  const [locked, lock] = useState(info.locked),
    [editors, choose] = useState(info.editors)
  const [exceptions, grant] = useState(info.rules || {}),
    [allowCopy, allow] = useState(info.allowCopy)
  const [search, find] = useState(''),
    [limit, more] = useState(12),
    [other, transfer] = useState('')
  const [review, confirm] = useState(false)
  const [specific, custom] = useState(null)
  const name = (id) => info.people.find((p) => p.id === id)?.name || 'Inactive account'
  const ids = Array.from(new Set([...editors, ...Object.values(exceptions).flat()]))
  const people = info.people.filter((p) =>
    (p.name + ' ' + p.role).toLowerCase().includes(search.trim().toLowerCase()),
  )
  const badge = (id) =>
    Object.keys(rules)
      .filter((k) => exceptions[k]?.includes(id))
      .map((k) => rules[k])
  function member(id) {
    return (
      <div key={id} className="fa-row fa-between">
        <span>
          <b>{name(id)}</b> ·{' '}
          {[editors.includes(id) && 'Full editing', ...badge(id)].filter(Boolean).join(', ')}
        </span>
        <button
          onClick={() => {
            choose(editors.filter((i) => i !== id))
            grant(
              Object.fromEntries(
                Object.entries(exceptions)
                  .map(([k, v]) => [k, v.filter((i) => i !== id)])
                  .filter(([k, v]) => v.length || (locked && k === 'assign')),
              ),
            )
          }}
        >
          Remove
        </button>
      </div>
    )
  }
  function change(k, id) {
    const next = { ...exceptions, [k]: toggle(exceptions[k] || [], id) }
    if (!next[k].length && !(locked && k === 'assign')) delete next[k]
    grant(next)
  }
  const dirty =
    locked !== info.locked ||
    allowCopy !== info.allowCopy ||
    editors !== info.editors ||
    JSON.stringify(exceptions) !== JSON.stringify(info.rules || {})
  function submit() {
    if (
      locked &&
      !editors.length &&
      !exceptions.questions?.length &&
      !window.confirm('This lock leaves no named question editors. Continue?')
    )
      return
    save('edit-policy', {
      locked,
      editors,
      rules: exceptions,
      allowCopy,
      policyRevision: info.policyRevision,
    })
  }
  return (
    <div className="fd-stack">
      <div className="fa-box fd-stack">
        <div className="fa-row fa-between">
          <h3 className="fa-row">
            <ShieldCheck size={20} />
            {item.title}
          </h3>
          <small>
            Owner · {name(info.owner)} · Created by {info.creator || item.author}
          </small>
        </div>
        <div className="fd-grid">
          <label className="fd-check">
            <input
              type="checkbox"
              checked={locked}
              onChange={(e) => {
                lock(e.target.checked)
                if (!e.target.checked) allow(true)
                else if (item.mode === 'live') allow(false)
              }}
            />
            Lock editing
          </label>
          <label className="fd-check">
            <input
              type="checkbox"
              disabled={!locked}
              checked={allowCopy}
              onChange={(e) => allow(e.target.checked)}
            />
            Allow library copies
          </label>
        </div>
        <small>
          {locked
            ? 'The lock applies to the owner and collaborators. Name anyone who should keep editing access.'
            : 'Existing permissions apply alongside these additional permissions.'}{' '}
          Unlocked templates always permit copies. Live forms need a lock and permission to copy. Library
          copies omit results and answer keys.
        </small>
        {locked && (
          <label className="fd-check">
            <input
              type="checkbox"
              checked={!!exceptions.assign}
              onChange={() => {
                const next = { ...exceptions }
                if (next.assign) {
                  if (
                    next.assign.length &&
                    !window.confirm(
                      'Remove the named assignment list and restore existing assignment permissions?',
                    )
                  )
                    return
                  delete next.assign
                } else next.assign = []
                grant(next)
              }}
            />
            <span>
              Restrict assignments to named people
              <small>
                {exceptions.assign
                  ? exceptions.assign.length
                    ? 'Only accounts named for assignments can issue them while locked.'
                    : 'Nobody can issue assignments until you select a person under Permissions.'
                  : 'Existing assignment permissions stay active.'}
              </small>
            </span>
          </label>
        )}
        <label>
          Find editors
          <input
            type="search"
            value={search}
            placeholder="Name or role"
            onChange={(e) => {
              find(e.target.value)
              more(12)
            }}
          />
        </label>
        <small>
          Full editors can change questions, branching, scoring and settings. Choose individual permissions to
          give narrower access.
        </small>
        {!people.length && <small>No matching accounts.</small>}
        <div className="fc-people">
          {people.slice(0, limit).map((p) => (
            <div className="fc-person" key={p.id}>
              <div className="fa-row fa-between">
                <label className="fd-check">
                  <input
                    type="checkbox"
                    checked={editors.includes(p.id)}
                    onChange={() => choose(toggle(editors, p.id))}
                  />
                  <span>
                    {p.name}
                    <small>
                      {p.role}
                      {p.id === info.owner ? ' · Owner' : ''} · Full editor
                    </small>
                  </span>
                </label>
                <button
                  aria-label={'Individual permissions for ' + p.name}
                  aria-expanded={specific === p.id}
                  onClick={() => custom(specific === p.id ? null : p.id)}
                >
                  Permissions {badge(p.id).length || ''}
                </button>
              </div>
              {specific === p.id && (
                <div className="fd-grid">
                  {Object.entries(rules)
                    .filter(([k]) => k !== 'approve' || (p.role === 'Manager' && p.id !== info.owner))
                    .map(([k, label]) => (
                      <label className="fd-check" key={k}>
                        <input
                          type="checkbox"
                          disabled={k === 'assign' && locked && !exceptions.assign}
                          checked={!!exceptions[k]?.includes(p.id)}
                          onChange={() => change(k, p.id)}
                        />
                        {label}
                      </label>
                    ))}
                </div>
              )}
            </div>
          ))}
        </div>
        {people.length > limit && <button onClick={() => more(limit + 24)}>Show more accounts</button>}
        {ids.length > 0 && (
          <div className="fc-sub fd-stack">
            <b>Named access ({ids.length})</b>
            {ids.map(member)}
          </div>
        )}
        <div>
          <button className="primary" disabled={!dirty} onClick={submit}>
            Save editing access
          </button>
        </div>
      </div>
      <details className="fa-box">
        <summary>Transfer ownership</summary>
        <div className="fd-stack">
          <small>
            Save editing changes first. A transfer gives the new owner access to historical and future
            submissions, exports and sharing controls. Verify their authorization before continuing.
          </small>
          <label>
            New owner
            <select
              disabled={dirty}
              value={other}
              onChange={(e) => {
                transfer(e.target.value)
                confirm(false)
              }}
            >
              <option value="">Select an account</option>
              {info.people
                .filter((p) => p.id !== info.owner)
                .map((p) => (
                  <option value={p.id} key={p.id}>
                    {p.name} · {p.role}
                  </option>
                ))}
            </select>
          </label>
          {other && (
            <div className="fc-sub fd-stack">
              <strong>
                {name(info.owner)} → {name(Number(other))}
              </strong>
              <p>
                {item.title} and its response history will stay together. The former owner will lose owner
                access. Authorship remains unchanged.
              </p>
              <label className="fd-check">
                <input type="checkbox" checked={review} onChange={(e) => confirm(e.target.checked)} />
                The new owner is authorized to see individual results.
              </label>
              <div>
                <button
                  disabled={!review || dirty}
                  onClick={() => {
                    if (
                      window.confirm(
                        'Transfer ownership and all response access to ' + name(Number(other)) + '?',
                      )
                    )
                      save('ownership', {
                        previous: info.owner,
                        owner: Number(other),
                        policyRevision: info.policyRevision,
                      })
                  }}
                >
                  Confirm transfer
                </button>
              </div>
            </div>
          )}
        </div>
      </details>
    </div>
  )
}

function Shelf({ api, lib, attempt, edit, section, navigate, refresh }) {
  const [search, find] = useState(''),
    [category, choose] = useState(''),
    [sort, order] = useState('recent')
  const [page, turn] = useState(1),
    [data, show] = useState(),
    [reload, update] = useState(0),
    [failure, retry] = useState('')
  const [detail, open] = useState()
  const [reference, lookup] = useState('')
  const [loading, wait] = useState(false)
  const { busy, run, fail, say, feedback } = useOperation()
  const main = section === 'main',
    shared = section === 'shared',
    pending = section === 'pending',
    policies = section === 'policies'
  const browse = main || shared
  const anchor = useRef(),
    position = useRef(0)
  useEffect(() => {
    let live = true
    wait(true)
    retry('')
    const timer = setTimeout(
      async () => {
        try {
          const results = await api('catalog', { section, search: search.trim(), category, sort, page })
          if (live) {
            if (page > 1 && !results.items.length) turn(page - 1)
            else show(results)
          }
        } catch (e) {
          if (live) retry(e.message)
        } finally {
          if (live) wait(false)
        }
      },
      search ? 220 : 0,
    )
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [section, search, category, sort, page, reload])
  const pinned =
    main &&
    lib.turnover &&
    lib.user.id > 0 &&
    navigate &&
    page === 1 &&
    sort !== 'favorites' &&
    (!category || category === 'New site turnover') &&
    title.toLowerCase().includes(search.trim().toLowerCase())
  function back() {
    open(null)
    say('')
    fail('')
    requestAnimationFrame(() => window.scrollTo(0, position.current))
  }
  async function changed(message) {
    open(null)
    update((n) => n + 1)
    await refresh()
    say(message)
    anchor.current?.scrollIntoView({ block: 'start' })
  }
  function details(item, policy = false) {
    run(async () => {
      const info = await api(policy ? 'policy' : 'catalog-copy', keyFor(item, section))
      position.current = window.scrollY
      open({ item, policy, info })
      requestAnimationFrame(() => anchor.current?.focus({ preventScroll: false }))
    })
  }
  function listing(item, operation, extra = {}) {
    run(async () => {
      await api('listing', { ...keyFor(item, section), operation, ...extra })
      await changed(
        {
          approve: 'Added to Official Forms.',
          decline: 'Request declined.',
          changes: 'Changes requested.',
          demote: 'Official version retired.',
          unshare: 'Removed from the shared library.',
        }[operation],
      )
    })
  }
  function favorite(item) {
    run(async () => {
      await api('favorite', { ...keyFor(item, section), favorite: !item.favorite })
      update((n) => n + 1)
    })
  }
  function save(action, params) {
    run(async () => {
      await api(action, { form: detail.item.id, ...params })
      await changed(action === 'ownership' ? 'Ownership transferred.' : 'Editing access saved.')
    })
  }
  function actions(item) {
    return (
      <div className="fa-row">
        {item.mode === 'live' && (
          <button
            className="primary"
            onClick={() => attempt({ form: item.id, listing: section, version: item.version })}
          >
            <Play size={15} />
            Respond
          </button>
        )}
        {item.allowCopy && (
          <button
            className={item.mode === 'live' ? '' : 'primary'}
            onClick={() =>
              run(async () => {
                const result = await api('reuse', keyFor(item, section))
                await edit(result.id)
              })
            }
          >
            <Copy size={15} />
            Use a copy
          </button>
        )}
        {!detail && (
          <button onClick={() => details(item)}>
            <Eye size={16} />
            Preview
          </button>
        )}
      </div>
    )
  }
  function tile(item) {
    const Icon = main
      ? BadgeCheck
      : policies
        ? Lock
        : pending
          ? ClipboardList
          : item.mode === 'live'
            ? Users
            : BookOpen
    return (
      <article className="fa-item fc-tile" key={item.id}>
        <div className="fa-row fa-between">
          <div className="fa-row">
            <span className={'fa-icon ' + (main ? 'fa-i2' : pending ? 'fa-i4' : '')}>
              <Icon size={20} />
            </span>
            <span className="fa-pill" data-active={main}>
              {main
                ? humanScope(item.scope)
                : pending
                  ? 'Pending review'
                  : policies
                    ? 'Managed'
                    : modeTitle(item.mode)}
            </span>
          </div>
          {browse && (
            <button
              className="fc-star"
              aria-pressed={!!item.favorite}
              aria-label={(item.favorite ? 'Remove from favorites · ' : 'Add to favorites · ') + item.title}
              onClick={() => favorite(item)}
            >
              <Star size={19} fill={item.favorite ? 'currentColor' : 'none'} />
            </button>
          )}
        </div>
        <div className="fa-title">
          <small>
            {item.category}
            {main && ' · ' + modeTitle(item.mode)}
            {shared && status[item.approval] && ' · ' + status[item.approval]}
          </small>
          <h3>{item.title}</h3>
          {item.description && <p>{item.description}</p>}
          <small>
            By {item.author} · Version {item.version}
          </small>
          <small>
            {sort === 'updated' ? 'Updated ' : 'Added '}
            {date((sort === 'updated' ? item.updated : item.added) || item.published_at)}
          </small>
        </div>
        {browse && (
          <div className="fc-meta">
            <Users size={15} />
            {item.uses || 0} {item.uses === 1 ? 'adopter' : 'adopters'} · {item.copies || 0}{' '}
            {item.copies === 1 ? 'copy' : 'copies'}
            {item.locked && (
              <span className="fa-row">
                <Lock size={14} />
                Locked
              </span>
            )}
          </div>
        )}
        {browse && actions(item)}
        {pending && (
          <button className="primary" onClick={() => details(item)}>
            Review
          </button>
        )}
        {lib.admin && (
          <div className="fa-row fc-admin">
            <button onClick={() => details(item, true)}>
              <ShieldCheck size={15} />
              Editing access
            </button>
            {browse && (
              <button
                onClick={() => {
                  if (
                    window.confirm(
                      (main ? 'Retire the official version' : 'Remove the shared listing') +
                        '? Existing copies and responses are preserved.',
                    )
                  )
                    listing(item, main ? 'demote' : 'unshare')
                }}
              >
                {main ? 'Retire' : 'Remove'}
              </button>
            )}
          </div>
        )}
      </article>
    )
  }
  const empty = !!data && !data.items.length && !pinned
  return (
    <div className="fc fd fd-stack" ref={anchor} tabIndex={-1}>
      {detail ? (
        <fieldset className="fd-stack" disabled={busy}>
          <div className="fa-row fa-between">
            <button onClick={back}>
              <ArrowLeft size={16} /> Back to {folders[section]}
            </button>
            <b>
              {detail.policy
                ? 'Editing access'
                : pending
                  ? 'Review request'
                  : 'Version ' + detail.item.version}
            </b>
          </div>
          {detail.policy ? (
            <Policy item={detail.item} info={detail.info} save={save} />
          ) : pending ? (
            <Review
              item={detail.item}
              info={detail.info}
              decide={(op, params) => listing(detail.item, op, params)}
            />
          ) : (
            <>
              <div className="fa-box fd-stack">
                <div className="fa-row fa-between">
                  <h3>{detail.item.title}</h3>
                  {actions(detail.item)}
                </div>
                <Outline doc={detail.info.doc} />
              </div>
              <Preview doc={detail.info.doc} />
            </>
          )}
          {feedback}
        </fieldset>
      ) : (
        <>
          {policies && (
            <details className="fa-box">
              <summary>Find a form by reference</summary>
              <p>
                Use the reference from Manage to recover an inactive owner’s form or reopen an existing
                policy.
              </p>
              <label>
                Form reference
                <input maxLength={32} value={reference} onChange={(e) => lookup(e.target.value.trim())} />
              </label>
              <button
                disabled={busy || !/^[a-f0-9]{32}$/.test(reference)}
                onClick={() => details({ id: reference, title: 'Form ' + reference.slice(-8) }, true)}
              >
                Review access
              </button>
            </details>
          )}
          <div className="fc-filters">
            <label className="fa-search">
              <Search size={16} />
              <input
                type="search"
                maxLength={120}
                aria-label="Search the library"
                placeholder="Find a form or creator"
                value={search}
                onChange={(e) => {
                  find(e.target.value)
                  turn(1)
                }}
              />
            </label>
            <Category
              all
              value={category}
              change={(v) => {
                choose(v)
                turn(1)
              }}
            />
            <select
              aria-label="Sort forms"
              value={sort}
              onChange={(e) => {
                order(e.target.value)
                turn(1)
              }}
            >
              <option value="recent">Recently added</option>
              <option value="updated">Recently updated</option>
              {browse && (
                <>
                  <option value="popular">Most used</option>
                  <option value="favorites">Favorites</option>
                </>
              )}
            </select>
          </div>
          <small>
            {main
              ? 'Approved versions for your organization or region.'
              : shared
                ? 'Shared by colleagues. A copy becomes your own private draft, without responses or answer keys.'
                : pending
                  ? 'Review the proposed audience, permissions and questions before deciding.'
                  : 'Manage locks and named access, including forms removed from the library.'}
          </small>
          {feedback}
          {failure ? (
            <div className="fa-row" role="alert">
              {failure}
              <button onClick={() => update((n) => n + 1)}>Retry</button>
            </div>
          ) : (
            <fieldset disabled={busy || loading} aria-busy={loading} className="fd-stack">
              {!data ? (
                <p role="status">Opening library…</p>
              ) : (
                <>
                  <div className="fc-grid">
                    {pinned && (
                      <article className="fa-item fc-tile">
                        <div className="fa-row">
                          <span className="fa-icon fa-i2">
                            <BadgeCheck size={20} />
                          </span>
                          <span className="fa-pill" data-active>
                            Official
                          </span>
                        </div>
                        <div className="fa-title">
                          <small>New site turnover</small>
                          <h3>{title}</h3>
                          <p>Start a visit, resume a draft or open survey history.</p>
                        </div>
                        <button className="primary" onClick={() => navigate(title)}>
                          Open survey
                        </button>
                      </article>
                    )}
                    {data.items.map(tile)}
                  </div>
                  {empty && (
                    <div className="fa-empty">
                      <FolderOpen size={24} />
                      <h3>
                        {search || category
                          ? 'No matching forms'
                          : sort === 'favorites'
                            ? 'No favorites yet'
                            : pending
                              ? 'No requests awaiting review'
                              : policies
                                ? 'No active editing policies'
                                : main
                                  ? 'No official forms yet'
                                  : 'No shared forms yet'}
                      </h3>
                      {(search || category || sort === 'favorites') && (
                        <button
                          onClick={() => {
                            find('')
                            choose('')
                            order('recent')
                            turn(1)
                          }}
                        >
                          Show all forms
                        </button>
                      )}
                    </div>
                  )}
                  {(page > 1 || data.total > data.pageSize) && (
                    <div className="fa-row">
                      <button disabled={page === 1} onClick={() => turn(page - 1)}>
                        <ChevronLeft size={16} />
                        Previous
                      </button>
                      <small>
                        Page {page} of {Math.ceil(data.total / data.pageSize)}
                      </small>
                      <button disabled={page * data.pageSize >= data.total} onClick={() => turn(page + 1)}>
                        Next
                        <ChevronRight size={16} />
                      </button>
                    </div>
                  )}
                </>
              )}
            </fieldset>
          )}
        </>
      )}
    </div>
  )
}

export function Catalog(props) {
  const { lib, section, change } = props
  return (
    <div className="fc fa-stack">
      <nav className="fa-tabs fc-tabs" aria-label="Organization library">
        {Object.entries(folders)
          .filter(
            ([k]) =>
              k === 'main' ||
              (k === 'shared' && lib.user.creator) ||
              (k === 'pending' && lib.reviewer) ||
              (k === 'policies' && lib.admin),
          )
          .map(([k, label]) => (
            <button key={k} aria-pressed={k === section} onClick={() => change(k)}>
              {label}
            </button>
          ))}
      </nav>
      <Shelf {...props} key={section} />
    </div>
  )
}
