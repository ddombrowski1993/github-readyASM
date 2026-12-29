import PermanentDelete from '../PermanentDelete'
import React, { useState, useEffect, useRef } from 'react'
import {
  Archive,
  ArrowLeft,
  FolderOpen,
  LockKeyhole,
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
  QrCode,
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
import Distribution, { permissions } from './Distribution'
import { Catalog, Sharing } from './Catalog'
import Results from './Results'
import Links from './Links'
import PortalAdmin from './PortalAdmin'
import './workspace.css'

const survey = 'New Site Turnover Survey'
const tabs = ['My Forms', 'Assigned to Me', 'Shared With Me', 'Official Forms', 'Templates', 'Results']
const icons = [FileText, BarChart3, ClipboardCheck, CheckSquare, BookOpen, Users]
const some = (form, ...rights) => rights.some((k) => form.rights.includes(k))
const edits = (f) => some(f, 'edit', 'settings', 'questions', 'logic', 'scoring')
const distributes = (f) => some(f, 'share', 'assign', 'visibility', 'manage')
const readable = (f) => edits(f) || some(f, 'view', 'publish')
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

function Studio({ initial, library, api, back, duplicate, entry, policy }) {
  const [form, set] = useState(initial),
    [doc, update] = useState(form.doc),
    [tab, go] = useState(
      entry === 'Preview'
        ? edits(initial)
          ? 'Build'
          : 'Versions'
        : ['Sharing', 'Access', 'Library', 'Approval'].includes(entry)
          ? 'Assign & Share'
          : entry === 'Settings'
            ? 'Build'
            : entry,
    )
  const [preview, test] = useState(entry === 'Preview' ? initial.doc : null),
    [error, fail] = useState(''),
    [busy, wait] = useState(false)
  const [links, collect] = useState(entry === 'Assign & Share' && some(initial, 'share'))
  const [publishing, confirm] = useState(false),
    [summary, note] = useState('')
  const scroll = useRef(0)
  const studio = useRef(null)
  useEffect(() => {
    const panel = { Settings: 'settings', Library: 'library', Approval: 'library', Access: 'permissions' }[entry]
    if (!panel) return
    const section = studio.current?.querySelector('[data-form-panel="' + panel + '"]')
    if (section && section.getBoundingClientRect().top > window.innerHeight / 3) {
      section.focus({ preventScroll: true })
      section.scrollIntoView({ block: 'start' })
    }
  }, [entry])
  const request = (action, d) => api(action, { ...d, form: form.id })
  const writer = useWriter(form.revision, (patch) => request('draft', patch))
  const edit = edits(form),
    assign = distributes(form),
    read = readable(form),
    share = some(form, 'share')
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
  const distribution = <Distribution access={entry === 'Access'} form={form} request={request} refresh={refresh} />
  const choices = [
    edit && 'Build',
    assign && 'Assign & Share',
    reports(form) && 'Results',
    read && 'Versions',
  ].filter(Boolean)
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
      <div ref={studio} hidden={!!preview}>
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
              {form.locked && (
                <small>
                  <LockKeyhole size={14} /> Locked
                </small>
              )}
              {read && (
                <button onClick={() => run(() => rehearsal(doc))}>
                  <Eye size={17} />
                  Preview
                </button>
              )}
              {published && share && (
                <button
                  className="primary"
                  onClick={() =>
                    run(() => {
                      go('Assign & Share')
                      collect(true)
                    })
                  }
                >
                  <QrCode size={18} aria-hidden="true" />
                  Collect Responses
                </button>
              )}
              {some(form, 'publish') && form.dirty && (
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
              <strong>
                The owner can review and export all submissions. Publishing keeps new forms private.
              </strong>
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
                <p>The official release stays on version {form.approved_version} until the next approval.</p>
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
                  onClick={() => action('publish', { summary }, assign ? 'Assign & Share' : 'Versions')}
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
            {(some(form, 'retire') || share || (doc && some(form, 'copy'))) && (
              <details className="fa-options">
                <summary>
                  <Settings size={16} /> Manage
                </summary>
                <div className="fa-row">
                  {doc && some(form, 'copy') && (
                    <button onClick={() => run(() => duplicate(doc))}>Duplicate</button>
                  )}
                  {share && form.owned && (
                    <button onClick={() => action('template', { template: !form.template })}>
                      {form.template ? 'Remove from templates' : 'Save as template'}
                    </button>
                  )}
                  {share && (
                    <button
                      onClick={() =>
                        run(() => {
                          collect(false)
                          go('Assign & Share')
                        })
                      }
                    >
                      Library sharing
                    </button>
                  )}
                  {share && !!form.version && (
                    <button onClick={() => action('state', { state: published ? 'close' : 'reopen' })}>
                      {published ? 'Close submissions' : 'Reopen'}
                    </button>
                  )}
                  {some(form, 'retire') && (
                    <button
                      onClick={() => {
                        if (window.confirm('Archive this form and stop submissions?'))
                          action('state', { state: 'archive' })
                      }}
                    >
                      Archive
                    </button>
                  )}
                </div>
                {form.owned && <small>Form reference · {form.id}</small>}
              </details>
            )}
          </div>
          {edit && (
            <div hidden={tab !== 'Build'}>
              <Builder
                initialSettings={entry === 'Settings'}
                role={library.user.role}
                rights={form.rights}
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
              {published && share && !links && !['Access', 'Library', 'Approval'].includes(entry) && (
                <button className="primary" onClick={() => collect(true)}>
                  <QrCode size={18}/> Create a link or QR code
                </button>
              )}
              {published && share && (
                <div hidden={!links}>
                  <Links policy={library.admin ? () => run(policy) : null} form={form} request={request} refresh={refresh} external={library.external} />
                </div>
              )}
              {entry === 'Access' && distribution}
              {share && <Sharing form={form} request={request} refresh={refresh} entry={entry} />}
              {share && !form.version && <small>Publish your first version to share in the library or request official approval. Publishing keeps the form private.</small>}
              {entry !== 'Access' && distribution}
              {published && some(form, 'assign') && <Reminder form={form} />}
            </>
          )}
          {tab === 'Results' && reports(form) && <Results form={form} request={request} />}
          {tab === 'Versions' && read && (
            <div className="fa-stack">
              {!form.history.length && <p>Publish your first version to start a history.</p>}
              {form.history.map((v) => (
                <div className="fa-box fa-row fa-between" key={v.version}>
                  <div>
                    <h3>
                      Version {v.version} · {v.author}
                      {v.version === form.approved_version ? ' · Official' : ''}
                      {v.version === form.version ? ' · Published' : ''}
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
    if (entry === 'Duplicate') {
      if (!form.doc) throw Error('Publish a version before copying this form.')
      return create({ ...form.doc, title: form.doc.title.slice(0, 243) + ' · Copy' })
    }
    const ids = [id, ...recent.filter((i) => i !== id)].slice(0, 8)
    try {
      localStorage.setItem(key + '.recent', JSON.stringify(ids))
    } catch {}
    remember(ids)
    window.scrollTo(0, 0)
    open({
      form,
      entry:
        entry ||
        (edits(form)
          ? 'Build'
          : distributes(form)
            ? 'Assign & Share'
            : readable(form)
              ? 'Versions'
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
  if (studio?.form.status === 'archived')
    return (
      <div className="fa-stack">
        <div className="fa-row">
          <button onClick={back}><ArrowLeft size={16} /> Archived forms</button>
          <h2>{studio.form.title}</h2>
        </div>
        <Results form={studio.form} request={(action, data) => request(action, { ...data, form: studio.form.id })} />
      </div>
    )
  if (studio)
    return (
      <Studio
        key={studio.form.id}
        initial={studio.form}
        entry={studio.entry}
        library={lib}
        policy={() => {
          back()
          change('Access')
          window.scrollTo(0, 0)
        }}
        api={request}
        back={back}
        duplicate={(doc) => create({ ...doc, title: doc.title.slice(0, 243) + ' · Copy' })}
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
  const canPurge = f => lib.admin && !f.regional && some(f, 'review') && some(f, 'retire')
  const archived = lib.items.filter(f => f.status === 'archived' && (f.owned || canPurge(f))).length
  const list = lib.items
    .filter(
      (f) =>
        matches(f.title || 'Untitled form') &&
        (status ? f.status === status : f.status !== 'archived') &&
        (mine
          ? f.owned || (status === 'archived' && canPurge(f))
          : tab === tabs[2]
            ? !f.owned && f.direct
            : tab === tabs[3]
              ? f.approved
              : tab === tabs[5]
                ? reports(f)
                : dup
                  ? (f.owned || f.direct) && some(f, 'copy') && (readable(f) || !!f.version)
                  : library && f.template && (f.owned || f.direct) && some(f, 'copy')),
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
  const pinnedSurvey = mine && showTurnover && matches(survey) && (!status || status === 'published')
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
        {tabs
          .filter((k) => lib.user.creator || ![tabs[3], tabs[4]].includes(k))
          .map((k) => (
            <button
              key={k}
              aria-pressed={tab === k || (k === tabs[3] && ['pending', 'policies'].includes(tab))}
              onClick={() => change(k)}
            >
              {k}
            </button>
          ))}
      </nav>
      {error && <p role="alert">{error.message}</p>}
      {mine && lib.user.creator && (
        <div className="fa-row fa-between">
          <small>New forms are private. Publish to collect responses, share in the library or request official approval.</small>
          <div className="fa-row">
          {archived > 0 && <button aria-pressed={status === 'archived'} onClick={()=>{
            find('')
            filter(status === 'archived' ? '' : 'archived')
          }}>
            <Archive size={17}/>Archived ({archived})
          </button>}
          <button onClick={() => change('shared')}>
            <FolderOpen size={17} />
            Shared Forms Library
          </button>
          </div>
        </div>
      )}
      {lib.user.creator && [tabs[3], 'shared', 'pending', 'policies'].includes(tab) ? (
        <Catalog
          api={request}
          lib={lib}
          section={tab === tabs[3] ? 'main' : tab}
          change={(k) => change(k === 'main' ? tabs[3] : k)}
          refresh={refresh}
          edit={edit}
          attempt={attempt}
          navigate={navigate}
        />
      ) : access ? (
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
                        onClick={() =>
                          attempt({
                            form: r.form_id,
                            id: r.id,
                            assignment: r.assignment_id,
                            listing: r.listing,
                            version: r.version,
                          })
                        }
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
              {pinnedSurvey && (
                <button className="fa-survey" aria-label={survey} onClick={() => navigate(survey)}>
                  <Badge category="Inspection" />
                  <span>
                    <strong>{survey}</strong>
                    <small>Official · Start a survey, resume a draft or view history</small>
                  </span>
                  <ArrowRight size={20} />
                </button>
              )}
              {mine && list.length > 0 && (
                <h2>{status === 'archived' ? 'Archived forms' : list.some((f) => recent.includes(f.id)) ? 'Recently opened' : 'Your forms'}</h2>
              )}
              {dup && <h2>Choose a form to duplicate</h2>}
              <div className={'fa-' + layout + (list.length === 1 ? ' fa-single' : '')}>
                {list.map((f) => {
                  const copy =
                    (dup || library || (!distributes(f) && !readable(f) && !reports(f))) &&
                    lib.user.creator &&
                    some(f, 'copy') &&
                    (readable(f) || !!f.version)
                  const editForm = readable(f) || distributes(f) || some(f, 'retire')
                  const shortcuts = []
                  if (!dup && !library && f.status !== 'archived') {
                    if (some(f, 'settings')) shortcuts.push(['Settings', 'Settings', Settings])
                    if (some(f, 'manage', 'visibility')) shortcuts.push(['Access', 'Permissions', Users])
                    if (some(f, 'share') && f.status === 'published') {
                      if (f.version !== f.approved_version)
                        shortcuts.push(['Library', f.shared_version ? 'Update library' : 'Share to library', FolderOpen])
                      shortcuts.push(['Approval', f.nominated ? 'Approval pending' :
                        f.version === f.approved_version ? 'Official status' : 'Request official approval', ShieldCheck])
                    }
                  }
                  const more =
                    !dup &&
                    !library &&
                    f.status !== 'archived' &&
                    (readable(f) || some(f, 'manage', 'visibility', 'retire', 'share'))
                  return (
                    <article className="fa-item" key={f.id}>
                      <div className="fa-row fa-item-state">
                        <Badge category={f.category} />
                        <span className="fa-pill" data-active={f.status === 'published'}>
                          {f.status}
                        </span>
                        {f.locked && (
                          <small>
                            <LockKeyhole size={14} /> Locked
                          </small>
                        )}
                        {f.approved_version && <small>Official · v{f.approved_version}</small>}
                        {f.shared_version && <small>In library · v{f.shared_version}</small>}
                        {f.nominated && <small>Pending review</small>}
                        {more && (
                          <details
                            className="fa-actions"
                            onKeyDown={(e) => {
                              if (e.key === 'Escape') {
                                e.currentTarget.open = false
                                e.currentTarget.querySelector('summary').focus()
                              }
                            }}
                          >
                            <summary aria-label={'More actions for ' + f.title} title="More actions">
                              •••
                            </summary>
                            <div>
                              {readable(f) && (
                                <button onClick={() => run(() => edit(f.id, 'Preview'))}>Preview</button>
                              )}
                              {some(f, 'share') && f.status === 'published' && (
                                <button onClick={() => run(() => edit(f.id, 'Sharing'))}>
                                  Library sharing &amp; approval
                                </button>
                              )}
                              {some(f, 'manage', 'visibility') && (
                                <button onClick={() => run(() => edit(f.id, 'Access'))}>Manage access</button>
                              )}
                              {some(f, 'copy') && (!!f.version || readable(f)) && (
                                <button onClick={() => run(() => edit(f.id, 'Duplicate'))}>Duplicate</button>
                              )}
                              {some(f, 'retire') && (
                                <button
                                  onClick={() =>
                                    run(async () => {
                                      if (window.confirm('Archive this form and pause submissions?')) {
                                        await request('state', { form: f.id, state: 'archive' })
                                        await refresh()
                                      }
                                    })
                                  }
                                >
                                  Archive
                                </button>
                              )}
                            </div>
                          </details>
                        )}
                      </div>
                      <div className="fa-title">
                        <h3>{f.title || 'Untitled form'}</h3>
                        <small>
                          {date(f.updated_at)}
                          {f.responses != null &&
                            ' · ' + f.responses + (f.responses === 1 ? ' response' : ' responses')}
                        </small>
                        {!!f.flagged && <small className="fa-flag-count">{f.flagged} for review</small>}
                      </div>
                      <div className="fa-row">
                        {f.status === 'archived' ? (
                          <>
                          {some(f, 'retire') && (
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
                          )}
                          {reports(f) && <button onClick={() => run(() => edit(f.id, 'Results'))}>Results</button>}
                          {canPurge(f) && <PermanentDelete target={f.id} title={f.title || 'Untitled form'}
                            inspect={() => request('purge-preview', {form:f.id})}
                            remove={async confirmation=>{
                              await request('purge-form',{form:f.id,...confirmation})
                              await refresh()
                            }}/>}
                          </>
                        ) : (
                          <>
                            {editForm && !dup && (
                              <button onClick={() => run(() => edit(f.id))}>
                                {edits(f)
                                  ? 'Edit'
                                  : some(f, 'assign')
                                    ? 'Assign'
                                    : readable(f)
                                      ? 'View'
                                      : 'Manage'}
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
                            {!dup && some(f, 'share') && f.status === 'published' && (
                              <button onClick={() => run(() => edit(f.id, 'Assign & Share'))}>
                                <QrCode size={17} aria-hidden="true" />
                                Collect Responses
                              </button>
                            )}
                          </>
                        )}
                      </div>
                      {!!shortcuts.length && (
                        <div className="fa-shortcuts">
                          {shortcuts.map(([entry, label, Icon]) => (
                            <button key={entry} onClick={() => run(() => edit(f.id, entry))}>
                              <Icon size={16} /> {label}
                            </button>
                          ))}
                        </div>
                      )}
                    </article>
                  )
                })}
              </div>
              {!list.length && !library && !pinnedSurvey && (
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
