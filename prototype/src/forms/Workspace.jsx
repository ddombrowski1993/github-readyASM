import React, { useState, useEffect, useRef } from 'react'
import {
  ArrowLeft,
  Plus,
  Files,
  ClipboardCheck,
  BarChart3,
  BookOpen,
  CheckSquare,
  FileText,
  Users,
  LayoutGrid,
  List,
  Link2,
  Eye,
  Search,
  Clock3,
  Settings,
  ArrowRight,
  ShieldCheck,
  Send,
  Copy,
} from 'lucide-react'
import { blank, categories, templates } from './templates'
import { client, useWriter } from './client'
import { Confirmation, Preview, Status, SignIn } from './Participate'
import Participate from './Participate'
import Builder from './Builder'
import Distribution from './Distribution'
import Results from './Results'
import Links from './Links'
import PortalAdmin from './PortalAdmin'
import './workspace.css'

const survey = 'New Site Turnover Survey'
const tabs = ['My Forms', 'Assigned to Me', 'Shared With Me', 'Organization Forms', 'Templates', 'Results']
const icons = [FileText, BarChart3, ClipboardCheck, CheckSquare, BookOpen, Users]
const reports = (f) => f.version > 0 && f.rights.some((k) => ['aggregate', 'review'].includes(k))
const date = (value) =>
  new Date(value).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
function Badge({ category }) {
  const index = Math.max(0, categories.indexOf(category)),
    Icon = icons[index]
  return (
    <span className={'fa-icon fa-i' + index}>
      <Icon size={22} />
    </span>
  )
}

function Studio({ initial, library, api, back, duplicate, entry }) {
  const [form, set] = useState(initial),
    [doc, update] = useState(form.doc),
    [tab, go] = useState(entry)
  const [preview, test] = useState(),
    [error, fail] = useState(''),
    [busy, wait] = useState(false)
  const [links, collect] = useState(entry === 'Assign & Share' && initial.owned)
  const [publishing, confirm] = useState(false),
    [summary, note] = useState('')
  const scroll = useRef(0)
  const request = (action, d) => api(action, { ...d, form: form.id })
  const writer = useWriter(form.revision, (patch) => request('draft', patch))
  const edit = form.rights.includes('edit'),
    assign = form.rights.includes('assign')
  const published = form.status === 'published'
  async function run(task) {
    if (busy) return
    wait(true)
    fail('')
    try {
      if (await writer.flush()) await task()
    } catch (e) {
      fail(e.message)
    } finally {
      wait(false)
    }
  }
  async function refresh() {
    const result = await request('open')
    if (result.revision !== writer.w.revision) throw Error('Changed elsewhere. Reopen the form.')
    set(result)
  }
  function action(key, body, next) {
    run(async () => {
      const res = await request(key, { ...body, revision: writer.w.revision })
      if (key === 'state') return back()
      if (res.revision) writer.w.revision = res.revision
      await refresh()
      confirm(false)
      note('')
      if (next) go(next)
    })
  }
  function rehearsal(d) {
    scroll.current = window.scrollY
    test(d)
    window.scrollTo(0, 0)
  }
  const choices = [
    edit && 'Build',
    assign && 'Assign & Share',
    reports(form) && 'Results',
    edit && 'Versions',
  ].filter(Boolean)
  const permissions = {
    edit: 'Edit questions',
    assign: 'Issue assignments',
    respond: 'Respond',
    review: 'Review responses',
    aggregate: 'See summaries',
    export: 'Export',
    copy: 'Copy questions and keys',
  }
  return (
    <>
      {preview && (
        <Preview
          doc={preview}
          request={request}
          back={() => {
            test(null)
            requestAnimationFrame(() => window.scrollTo(0, scroll.current))
          }}
        />
      )}
      <div hidden={!!preview}>
        <div className="fa-stack">
          <div className="fa-row fa-between">
            <button onClick={() => run(back)}>
              <ArrowLeft size={16} />
              Forms
            </button>
            <div className="fa-row">
              <small>
                {form.version ? 'Version ' + form.version + ' · ' : ''}
                {form.status}
                {form.version > 0 && form.dirty ? ' · Unpublished edits' : ''}
              </small>
              {edit && <Status writer={writer} />}
              {edit && (
                <button onClick={() => run(() => rehearsal(doc))}>
                  <Eye size={17} />
                  Preview
                </button>
              )}
              {published && form.owned && (
                <button
                  className="primary"
                  onClick={() =>
                    run(() => {
                      go('Assign & Share')
                      collect(true)
                    })
                  }
                >
                  <Link2 size={16} />
                  Collect Responses
                </button>
              )}
              {form.owned && form.dirty && (
                <button className="primary" disabled={busy} onClick={() => run(() => confirm(true))}>
                  <Send size={16} />
                  Publish
                </button>
              )}
            </div>
          </div>
          {error && <p role="alert">{error}</p>}
          {publishing && (
            <div className="fa-box fa-stack">
              <h2>Publish {doc.title || 'this form'}?</h2>
              <p>
                Version {form.version + 1} will be available for new assignments. Existing assignments and
                links keep their original versions.
              </p>
              <strong>You own this form and can review and export all submissions.</strong>
              {Object.entries(permissions).map(([k, label]) => {
                const names = form.grants
                  .filter((g) => g.rights.includes(k))
                  .map(
                    (g) =>
                      (form.people.find((p) => p.id === g.user_id)?.name || 'Previous recipient') +
                      (g.regional ? ' (region)' : ''),
                  )
                return names.length ? (
                  <p key={k}>
                    {label} · {names.join(', ')}
                  </p>
                ) : null
              })}
              {form.approved && (
                <p>
                  Form creators can copy these published questions. Grading keys require separate permission.
                </p>
              )}
              <input
                aria-label="Version notes"
                placeholder="What changed? (optional)"
                maxLength={500}
                value={summary}
                onChange={(e) => note(e.target.value)}
              />
              <div className="fa-row">
                <button onClick={() => confirm(false)}>Cancel</button>
                <button
                  disabled={busy}
                  className="primary"
                  onClick={() => action('publish', { summary }, 'Assign & Share')}
                >
                  Publish version {form.version + 1}
                </button>
              </div>
            </div>
          )}
          <div className="fa-row fa-between">
            <div className="fa-tabs">
              {choices.map((k) => (
                <button key={k} aria-pressed={tab === k} onClick={() => run(() => go(k))}>
                  {k}
                </button>
              ))}
            </div>
            {form.owned && (
              <details className="fa-options">
                <summary>
                  <Settings size={16} /> Manage
                </summary>
                <div className="fa-row">
                  <button onClick={() => run(() => duplicate(doc))}>Duplicate</button>
                  <button onClick={() => action('template', { template: !form.template })}>
                    {form.template ? 'Remove from templates' : 'Save as template'}
                  </button>
                  {form.template && library.admin && (
                    <button
                      onClick={() => {
                        if (
                          form.approved ||
                          window.confirm(
                            'Allow all form creators to copy the published questions without grading keys?',
                          )
                        )
                          action('template', { template: true, approved: !form.approved })
                      }}
                    >
                      {form.approved ? 'Withdraw approval' : 'Approve for organization'}
                    </button>
                  )}
                  {!!form.version && (
                    <button onClick={() => action('state', { state: published ? 'close' : 'reopen' })}>
                      {published ? 'Close submissions' : 'Reopen'}
                    </button>
                  )}
                  <button
                    onClick={() => {
                      if (window.confirm('Archive this form and stop submissions?'))
                        action('state', { state: 'archive' })
                    }}
                  >
                    Archive
                  </button>
                </div>
              </details>
            )}
          </div>
          {edit && (
            <div hidden={tab !== 'Build'}>
              <Builder
                role={library.user.role}
                doc={doc}
                onChange={(value) => {
                  update(value)
                  set((f) => ({ ...f, dirty: true }))
                  writer.edit({ doc: value })
                }}
              />
            </div>
          )}
          {tab !== 'Build' && <h2>{doc?.title || form.title || 'Untitled form'}</h2>}
          {tab === 'Assign & Share' && assign && (
            <>
              {published && form.owned && (
                <div hidden={!links}>
                  <Links form={form} request={request} refresh={refresh} external={library.external} />
                </div>
              )}
              <Distribution form={form} request={request} refresh={refresh} />
              {published && <Reminder form={form} />}
            </>
          )}
          {tab === 'Results' && reports(form) && <Results form={form} request={request} />}
          {tab === 'Versions' && edit && (
            <div className="fa-stack">
              {!form.history.length && <p>Publish your first version to start a history.</p>}
              {form.history.map((v) => (
                <div className="fa-box fa-row fa-between" key={v.version}>
                  <div>
                    <h3>
                      Version {v.version} · {v.author}
                    </h3>
                    <small>
                      {date(v.published_at)} {v.responses != null && ' · ' + v.responses + ' responses'}
                    </small>
                    <p>{v.summary}</p>
                  </div>
                  <button
                    onClick={() =>
                      run(async () => rehearsal(await request('history', { version: v.version })))
                    }
                  >
                    Preview version {v.version}
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </>
  )
}

function Reminder({ form }) {
  const [portal, usePortal] = useState(false),
    [done, mark] = useState(false)
  const address = location.origin + (portal ? '/#portal' : '/?page=Forms%20%26%20Assessments')
  const text =
    'Please complete “' + form.title + '” by the due date shown under Assigned to Me. Sign in at ' + address
  return (
    <details className="fa-box">
      <summary>Draft a reminder</summary>
      <div className="fa-stack">
        <label>
          <input
            type="checkbox"
            checked={portal}
            onChange={(e) => {
              usePortal(e.target.checked)
              mark(false)
            }}
          />{' '}
          Use forms-only sign-in
        </label>
        <textarea rows={3} readOnly onFocus={(e) => e.target.select()} value={text} />
        <div className="fa-row">
          <button
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(text)
                mark(true)
              } catch {
                mark('failed')
              }
            }}
          >
            {done === 'failed' ? 'Select and copy the reminder above' : done ? 'Copied' : 'Copy reminder'}
          </button>
          <a href={'mailto:?subject=Form%20reminder&body=' + encodeURIComponent(text)}>Open reminder draft</a>
        </div>
      </div>
    </details>
  )
}

function Home({ navigate, portal, initial }) {
  const request = client(portal)
  const [lib, load] = useState(),
    [tab, set] = useState(initial || tabs[0]),
    [error, fail] = useState(),
    [studio, open] = useState(),
    [fill, start] = useState()
  const [q, find] = useState(''),
    [status, filter] = useState(''),
    [layout, view] = useState('cards'),
    [recent, remember] = useState([])
  const [receipt, showReceipt] = useState()
  const [page, turn] = useState(1),
    [complete, done] = useState(false),
    [busy, wait] = useState(false)
  const counter = useRef(0)
  const key = lib && 'fa.layout.' + lib.user.id
  async function run(task) {
    if (busy) return
    wait(true)
    fail(null)
    try {
      await task()
    } catch (e) {
      fail(e)
    } finally {
      wait(false)
    }
  }
  async function refresh() {
    const id = ++counter.current
    const data = await request('library', {
      page,
      search: tab === tabs[1] ? q : '',
      completed: tab === tabs[1] && complete,
    })
    if (id === counter.current) load(data)
  }
  useEffect(() => {
    const timer = setTimeout(() => refresh().catch(fail), tab === tabs[1] && q ? 250 : 0)
    return () => clearTimeout(timer)
  }, [page, tab === tabs[1] ? q : null, complete])
  useEffect(() => {
    if (key)
      try {
        view(localStorage.getItem(key) || 'cards')
        remember(JSON.parse(localStorage.getItem(key + '.recent') || '[]'))
      } catch {}
  }, [key])
  function change(t) {
    set(t)
    filter('')
    find('')
    turn(1)
    done(false)
    fail(null)
  }
  function back() {
    open(null)
    start(null)
    refresh().catch(fail)
  }
  async function edit(id, entry) {
    const form = await request('open', { form: id })
    if (entry === 'Duplicate') return create({ ...form.doc, title: form.doc.title + ' · Copy' })
    const ids = [id, ...recent.filter((i) => i !== id)].slice(0, 8)
    try {
      localStorage.setItem(key + '.recent', JSON.stringify(ids))
    } catch {}
    remember(ids)
    open({
      form,
      entry:
        entry ||
        (form.rights.includes('edit')
          ? 'Build'
          : form.rights.includes('assign')
            ? 'Assign & Share'
            : 'Results'),
    })
  }
  async function create(doc) {
    const { id } = await request('create', { doc })
    change(tabs[0])
    await edit(id, 'Build')
  }
  function attempt(ctx) {
    start(ctx)
    window.scrollTo(0, 0)
  }
  if (error?.status === 401 && portal)
    return (
      <SignIn
        onDone={() => {
          fail(null)
          refresh().catch(fail)
        }}
      />
    )
  if (!lib) return error ? <p role="alert">{error.message}</p> : <p>Opening forms…</p>
  if (receipt)
    return (
      <Confirmation result={receipt}>
        <button onClick={() => showReceipt(null)}>Back to assignments</button>
      </Confirmation>
    )
  if (studio)
    return (
      <Studio
        key={studio.form.id}
        initial={studio.form}
        entry={studio.entry}
        library={lib}
        api={request}
        back={back}
        duplicate={(doc) => create({ ...doc, title: doc.title + ' · Copy' })}
      />
    )
  if (fill) return <Participate role={lib.user.role} context={fill} back={back} portal={portal} />
  const mine = tab === tabs[0],
    assigned = tab === tabs[1],
    library = tab === tabs[4],
    choose = tab === 'Create New',
    dup = tab === 'Duplicate Existing Form',
    access = tab === 'Access'
  const matches = (v) => v?.toLowerCase().includes(q.trim().toLowerCase())
  const list = lib.items
    .filter(
      (f) =>
        matches(f.title || 'Untitled form') &&
        (status ? f.status === status : f.status !== 'archived') &&
        (mine
          ? f.owned
          : tab === tabs[2]
            ? !f.owned
            : tab === tabs[3]
              ? f.approved
              : tab === tabs[5]
                ? reports(f)
                : dup
                  ? f.rights.includes('copy') || f.rights.includes('edit')
                  : library && f.template),
    )
    .sort(
      (a, b) =>
        Number(!recent.includes(a.id)) - Number(!recent.includes(b.id)) ||
        recent.indexOf(a.id) - recent.indexOf(b.id),
    )
  const assignedCount = lib.jobs[0]?.total || 0
  const shortcuts = lib.drafts.length + assignedCount
  const newCard = (title, description, category, fn) => (
    <button key={title} className="fa-choice" onClick={fn} disabled={busy}>
      <Badge category={category} />
      <strong>{title}</strong>
      {description && <small>{description}</small>}
    </button>
  )
  const showTurnover = lib.turnover && !portal && navigate
  return (
    <div className="fa-stack">
      <div className="fa-row fa-between">
        <h1>Forms & Assessments</h1>
        <div className="fa-row">
          {(lib.admin || showTurnover || lib.handoffs.length > 0) && (
            <button onClick={() => change(access ? tabs[0] : 'Access')}>
              <ShieldCheck size={17} />
              {portal ? 'Shared inspections' : 'Access'}
            </button>
          )}
          {portal && (
            <button
              onClick={() =>
                run(async () => {
                  await request('signout')
                  location.reload()
                })
              }
            >
              Sign out
            </button>
          )}
          {lib.user.creator && (
            <button className="primary" onClick={() => change('Create New')}>
              <Plus size={18} />
              Create New
            </button>
          )}
        </div>
      </div>
      <nav className="fa-tabs" aria-label="Forms">
        {tabs.map((k) => (
          <button key={k} aria-pressed={tab === k} onClick={() => change(k)}>
            {k}
          </button>
        ))}
      </nav>
      {error && <p role="alert">{error.message}</p>}
      {access ? (
        <PortalAdmin library={lib} request={request} refresh={refresh} />
      ) : choose ? (
        <>
          <h2>What would you like to create?</h2>
          <div className="fa-cards">
            {categories.map((k, i) =>
              newCard(
                k,
                [
                  'Start with a text question',
                  'Collect opinions and feedback',
                  'Record a walkthrough',
                  'Confirm each step',
                  'Grade answers and give feedback',
                  'Evaluate skills and observations',
                ][i],
                k,
                () => run(() => create(blank(k))),
              ),
            )}
            {newCard('Start From Template', 'Browse ready-to-use forms', 'Checklist', () => change(tabs[4]))}
            {newCard('Duplicate Existing Form', 'Start with a separate copy', 'Blank Form', () =>
              change('Duplicate Existing Form'),
            )}
          </div>
        </>
      ) : (
        <>
          {mine && shortcuts > 0 && (
            <button className="fa-attention" onClick={() => change(tabs[1])}>
              <Clock3 size={19} />
              {assignedCount} {assignedCount === 1 ? 'assignment' : 'assignments'} · {lib.drafts.length}{' '}
              unfinished <ArrowRight size={17} />
            </button>
          )}
          <div className="fa-row fa-between">
            <div className="fa-row fa-tools">
              <label className="fa-search">
                <Search size={16} />
                <input
                  type="search"
                  aria-label="Search forms"
                  placeholder={assigned ? 'Find a form or store' : 'Find a form'}
                  value={q}
                  onChange={(e) => {
                    find(e.target.value)
                    turn(1)
                  }}
                />
              </label>
              {assigned ? (
                <button
                  aria-pressed={complete}
                  onClick={() => {
                    turn(1)
                    done(!complete)
                  }}
                >
                  {complete ? 'Show open' : 'Show completed'}
                </button>
              ) : (
                <select value={status} aria-label="Status" onChange={(e) => filter(e.target.value)}>
                  <option value="">All active</option>
                  {['draft', 'published', 'closed', 'archived'].map((s) => (
                    <option key={s} value={s}>
                      {s[0].toUpperCase() + s.slice(1)}
                    </option>
                  ))}
                </select>
              )}
            </div>
            {!assigned && (
              <div className="fa-row">
                {['cards', 'list'].map((k, i) => (
                  <button
                    aria-label={k + ' view'}
                    aria-pressed={layout === k}
                    key={k}
                    onClick={() => {
                      view(k)
                      try {
                        localStorage.setItem(key, k)
                      } catch {}
                    }}
                  >
                    {i ? <List size={17} /> : <LayoutGrid size={17} />}
                  </button>
                ))}
              </div>
            )}
          </div>
          {assigned ? (
            <>
              {!complete &&
                lib.drafts
                  .filter((r) => matches(r.title))
                  .map((r) => (
                    <div className="fa-box fa-row fa-between" key={r.id}>
                      <div>
                        <h3>{r.title}</h3>
                        <small>Draft · {date(r.updated_at)}</small>
                      </div>
                      <button
                        onClick={() => attempt({ form: r.form_id, id: r.id, assignment: r.assignment_id })}
                      >
                        Resume draft
                      </button>
                    </div>
                  ))}
              {lib.jobs.map((j) => (
                <div key={j.id} className="fa-box fa-row fa-between">
                  <div>
                    <h3>
                      {j.title}
                      {j.store ? ' · Store ' + j.store : ''}
                    </h3>
                    <small>
                      {j.period}
                      {j.due &&
                        ' · ' +
                          (complete ? 'Due' : j.overdue ? 'Overdue' : j.soon ? 'Due soon' : 'Due') +
                          ' ' +
                          j.due}
                    </small>
                  </div>
                  <div className="fa-row">
                    {complete && (
                      <button
                        onClick={() =>
                          run(async () => showReceipt(await request('mine', { assignment: j.id })))
                        }
                      >
                        View receipt
                      </button>
                    )}
                    {(!complete || j.can_retry) && (
                      <button
                        disabled={!j.available}
                        onClick={() => attempt({ form: j.form_id, assignment: j.id })}
                      >
                        {!j.available
                          ? 'Outside response window'
                          : complete
                            ? 'Try another attempt'
                            : 'Open assignment'}
                      </button>
                    )}
                  </div>
                </div>
              ))}
              {!lib.jobs.length && <p className="fa-box">No matching assignments.</p>}
              {(page > 1 || assignedCount > 25) && (
                <div className="fa-row">
                  <button disabled={page === 1} onClick={() => turn(page - 1)}>
                    Previous
                  </button>
                  {page}
                  <button disabled={assignedCount <= 25 * page} onClick={() => turn(page + 1)}>
                    Next
                  </button>
                </div>
              )}
            </>
          ) : (
            <>
              {library && !status && (
                <div className={'fa-' + layout}>
                  {showTurnover && matches(survey) && (
                    <div className="fa-box fa-stack">
                      <Badge category="Inspection" />
                      <strong>{survey}</strong>
                      <small>Official · Original workflow and reports</small>
                      <div className="fa-row">
                        <button className="primary" onClick={() => navigate(survey)}>
                          Open survey
                        </button>
                        <button onClick={() => run(async () => create(await request('turnover-copy')))}>
                          Use a copy
                        </button>
                      </div>
                    </div>
                  )}
                  {lib.user.creator &&
                    templates
                      .filter((t) => matches(t.title))
                      .map((t) => newCard(t.title, t.description, t.category, () => run(() => create(t))))}
                </div>
              )}
              {mine && list.length > 0 && (
                <h2>{list.some((f) => recent.includes(f.id)) ? 'Recently opened' : 'Your forms'}</h2>
              )}
              {dup && <h2>Choose a form to duplicate</h2>}
              <div className={'fa-' + layout + (list.length === 1 ? ' fa-single' : '')}>
                {list.map((f) => {
                  const copy =
                    (dup ||
                      library ||
                      !f.rights.some((k) => ['assign', 'edit', 'review', 'aggregate'].includes(k))) &&
                    lib.user.creator &&
                    (f.rights.includes('copy') || f.rights.includes('edit'))
                  const editForm = f.rights.includes('edit') || f.rights.includes('assign')
                  return (
                    <article className="fa-item" key={f.id}>
                      <div className="fa-row">
                        <Badge category={f.category} />
                        <span className="fa-pill" data-active={f.status === 'published'}>
                          {f.status}
                        </span>
                        {!!f.flagged && <small>{f.flagged} for review</small>}
                      </div>
                      <div className="fa-title">
                        <h3>{f.title || 'Untitled form'}</h3>
                        <small>
                          {date(f.updated_at)}
                          {f.responses != null &&
                            ' · ' + f.responses + (f.responses === 1 ? ' response' : ' responses')}
                        </small>
                      </div>
                      <div className="fa-row">
                        {f.status === 'archived' ? (
                          f.owned && (
                            <button
                              onClick={() =>
                                run(async () => {
                                  await request('state', { form: f.id, state: 'restore' })
                                  await refresh()
                                })
                              }
                            >
                              Restore
                            </button>
                          )
                        ) : (
                          <>
                            {editForm && !dup && (
                              <button onClick={() => run(() => edit(f.id))}>
                                {f.rights.includes('edit') ? 'Edit' : 'Assign'}
                              </button>
                            )}
                            {copy && (
                              <button onClick={() => run(() => edit(f.id, 'Duplicate'))}>
                                <Copy size={15} />
                                Use a copy
                              </button>
                            )}
                            {!dup && f.status === 'published' && f.rights.includes('respond') && (
                              <button onClick={() => attempt({ form: f.id })}>Respond</button>
                            )}
                            {!dup && reports(f) && (
                              <button onClick={() => run(() => edit(f.id, 'Results'))}>
                                <BarChart3 size={15} />
                                Results
                              </button>
                            )}
                            {!dup && f.owned && f.status === 'published' && (
                              <button onClick={() => run(() => edit(f.id, 'Assign & Share'))}>
                                <Link2 size={15} />
                                Collect Responses
                              </button>
                            )}
                          </>
                        )}
                      </div>
                    </article>
                  )
                })}
              </div>
              {!list.length && !library && (
                <div className="fa-empty">
                  <Files size={28} />
                  <h2>{mine && !q && !status ? 'Start with a question' : 'No matching forms'}</h2>
                  {mine && lib.user.creator && <p>Choose Create New or try a template below.</p>}
                </div>
              )}
              {mine && !q && !status && lib.user.creator && (
                <>
                  <div className="fa-row fa-between">
                    <h2>Start from a template</h2>
                    <button onClick={() => change(tabs[4])}>
                      All templates <ArrowRight size={15} />
                    </button>
                  </div>
                  <div className="fa-cards">
                    {showTurnover &&
                      newCard(survey, 'Open the official survey', 'Inspection', () => navigate(survey))}
                    {[templates[1], templates[6], templates[2]].map((t) =>
                      newCard(t.title, t.description, t.category, () => run(() => create(t))),
                    )}
                  </div>
                </>
              )}
            </>
          )}
        </>
      )}
    </div>
  )
}

export default function Workspace({ token, direct, portal, ...props }) {
  return (
    <div className={'fa' + (token || direct || portal ? ' fa-alone' : '')}>
      {token || direct ? <Participate context={direct || { token }} /> : <Home {...props} portal={portal} />}
    </div>
  )
}
