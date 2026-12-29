import React, { useState, useEffect, useRef } from 'react'
import { CheckCircle, ArrowLeft, RotateCcw } from 'lucide-react'
import Runner from './Runner'
import { client, useWriter, nonce } from './client'
import { useDraftGuard } from '../draftGuard'

export function Status({ writer }) {
  const { state, flush } = writer
  return (
    <span className="fa-status" role="status">
      {state}
      {/Retry required|Waiting/.test(state) && <button onClick={flush}>Retry</button>}
    </span>
  )
}

export function Confirmation({ result, children }) {
  const s = result.score
  return (
    <div className="fa-box fa-stack fa-confirm">
      <CheckCircle size={40} />
      <h2>{result.date ? 'Response submitted' : 'Preview complete'}</h2>
      {result.date ? (
        <p>
          Attempt {result.attempt} · {new Date(result.date).toLocaleString()}
        </p>
      ) : (
        <p>These sample answers stay out of Results.</p>
      )}
      {!!s?.available && (
        <>
          {s.pending.length ? (
            <p>Pending manual review · {s.pending.length} to grade</p>
          ) : (
            <>
              <strong>
                {s.percent}% · {s.passed ? 'Passed' : 'Did not pass'}
              </strong>
              <p>
                {s.earned} of {s.available} points
              </p>
            </>
          )}
          {Object.entries(s.feedback).map(([id, text]) => (
            <p key={id}>{text}</p>
          ))}
          <small>
            This score records assessment performance only. It does not certify hands-on competence.
          </small>
        </>
      )}
      {children}
    </div>
  )
}

function answersOnly(data) {
  return JSON.parse(JSON.stringify(data, (k, v) => (k === 'url' ? undefined : v)))
}

export function Preview({ doc, request, back }) {
  const [width, size] = useState('Desktop'),
    [data, set] = useState({}),
    [result, show] = useState(),
    [error, fail] = useState(''),
    [key, reset] = useState(0)
  async function run(format) {
    fail('')
    try {
      const value = await request('preview', { doc, data: answersOnly(data), export: format })
      if (!format) show(value)
    } catch (e) {
      fail(e.message)
    }
  }
  return (
    <div className="fa-stack">
      <div className="fa-row">
        <button onClick={back}>
          <ArrowLeft size={17} />
          Back to editor
        </button>
        {['Mobile', 'Tablet', 'Desktop'].map((k) => (
          <button aria-pressed={width === k} key={k} onClick={() => size(k)}>
            {k}
          </button>
        ))}
        <button
          onClick={() => {
            reset(key + 1)
            set({})
            show(null)
            fail('')
          }}
        >
          <RotateCcw size={16} />
          Reset
        </button>
        <button onClick={() => run('pdf')}>PDF</button>
        <button onClick={() => run('xlsx')}>Excel</button>
      </div>
      {error && <p role="alert">{error}</p>}
      <div className="fa-device" style={{ maxWidth: { Mobile: 375, Tablet: 768, Desktop: 1050 }[width] }}>
        {result ? (
          <>
            <Confirmation result={result}>
              <button onClick={() => show(null)}>Test another path</button>
            </Confirmation>
            <details className="fa-box">
              <summary>Reviewer preview</summary>
              {result.fields.map((f) => (
                <div className="fa-review" key={f.id}>
                  <b>
                    {f.flag ? 'Flagged · ' : ''}
                    {f.label}
                  </b>
                  <p>
                    {f.value !== '' ? String(f.value) : f.files.map((a) => a.name).join(', ') || 'Unanswered'}
                  </p>
                  {f.note && <small>{f.note}</small>}
                  {f.items.map((r, i) => (
                    <p key={r.id}>
                      {'Item ' +
                        (i + 1) +
                        ' · ' +
                        r.fields
                          .map(
                            (x) =>
                              x.label +
                              ' ' +
                              (x.value !== '' ? String(x.value) : x.files.map((a) => a.name).join(', ')),
                          )
                          .join(' · ')}
                    </p>
                  ))}
                </div>
              ))}
            </details>
          </>
        ) : (
          <Runner
            preview
            key={key}
            doc={doc}
            onChange={set}
            data={data}
            onExit={back}
            onSubmit={() => run()}
          />
        )}
      </div>
    </div>
  )
}

const Lesson = React.lazy(() => import('./Lesson'))
function Fill({ session, context, request, back, restart, portal, role }) {
  const [data, set] = useState(session.data),
    [identity, identify] = useState(session.identity),
    [directory, load] = useState({})
  const [error, fail] = useState(''),
    [busy, lock] = useState(false),
    [result, show] = useState(null)
  const [changed, change] = useState(false)
  const pending = useRef()
  const base = { ...context, id: session.id, edit: session.edit }
  const writer = useWriter(session.revision, (patch) => request('save', { ...base, ...patch }))
  useDraftGuard(() => !result && ((changed && session.edit) || busy))
  useEffect(() => {
    if (
      !portal &&
      !context.token &&
      session.doc.sections.some((s) =>
        s.questions.some((q) =>
          [
            'store',
            'storeNumber',
            'address',
            'team',
            'technician',
            'employee',
            'service',
            'asm',
            'area',
          ].includes(q.type),
        ),
      )
    )
      request('directory')
        .then(load)
        .catch(() => {})
  }, [])
  function update(value, person = identity) {
    change(true)
    set(value)
    identify(person)
    if (!session.edit) writer.edit({ data: answersOnly(value), identity: person })
  }
  async function send(value, exit = false) {
    if (busy) return
    lock(true)
    fail('')
    try {
      if (!(await writer.flush())) return
      if (exit) {
        back()
        return
      }
      pending.current ||= nonce()
      const ack = await request('submit', {
        ...base,
        website: context.website,
        requestId: pending.current,
        revision: writer.w.revision,
        data: answersOnly(value),
        identity,
      })
      show(ack)
      window.scrollTo(0, 0)
    } catch (e) {
      fail(e.message)
      if (e.status) pending.current = null
    } finally {
      lock(false)
    }
  }
  async function upload(file) {
    const a = await request('upload', { ...base, name: file.name }, file)
    if (a.type.startsWith('image/')) {
      a.url = await new Promise((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(reader.result)
        reader.onerror = () => reject(Error('Image preview unavailable.'))
        reader.readAsDataURL(file)
      })
    }
    return a
  }
  if (result)
    return (
      <Confirmation result={result}>
        {session.settings.edit && !session.doc.timeLimit && (
          <button onClick={() => restart(true)}>Edit this response</button>
        )}
        {session.canRepeat && <button onClick={() => restart(false)}>Start another response</button>}
        {back && <button onClick={back}>Return to forms</button>}
      </Confirmation>
    )
  return (
    <div className="fa-stack">
      <div className="fa-row fa-between">
        <small>
          {session.store ? 'Store ' + session.store + ' · ' : ''}
          {session.guest
            ? session.tracking
              ? 'Recipient invitation · unverified'
              : 'Account-free response'
            : 'Signed in · linked to your account'}
        </small>
        {session.edit ? <b>Editing submission · submit to save</b> : <Status writer={writer} />}
      </div>
      {['name', 'email', 'employee']
        .filter((k) => session.settings[k])
        .map((k) => (
          <label key={k}>
            {{ name: 'Your name', email: 'Email address', employee: 'Employee identifier' }[k]}
            <input
              type={k === 'email' ? 'email' : 'text'}
              value={identity[k] || ''}
              maxLength={180}
              onChange={(e) => update(data, { ...identity, [k]: e.target.value })}
            />
          </label>
        ))}
      {session.lesson && role && (
        <React.Suspense fallback={null}>
          <Lesson role={role} value={session.lesson} />
        </React.Suspense>
      )}
      {session.guest && (
        <div className="fa-trap" aria-hidden="true">
          <label>
            Leave this field blank
            <input
              tabIndex={-1}
              autoComplete="off"
              name="website"
              onChange={(e) => (context.website = e.target.value)}
            />
          </label>
        </div>
      )}
      <Runner
        doc={session.doc}
        data={data}
        seed={session.id}
        deadline={session.deadline}
        directory={directory}
        fileUrl={session.guest ? undefined : (id) => '/api/forms/' + (portal ? 'portal-' : '') + 'file/' + id}
        onChange={(value) => update(value)}
        upload={upload}
        saving={busy}
        onSubmit={(value) => send(value)}
        onExit={back && !session.edit ? (value) => send(value, true) : null}
      />
      {error && <p role="alert">{error}</p>}
    </div>
  )
}

export function SignIn({ onDone, portal = true, collection = false }) {
  const [error, fail] = useState(''),
    [limited, toggle] = useState(portal)
  async function login(e) {
    e.preventDefault()
    const fields = Object.fromEntries(new FormData(e.currentTarget))
    try {
      if (limited) await client(true)('portal', fields)
      else {
        const r = await fetch('/api/login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ identifier: fields.login, password: fields.password }),
        })
        if (!r.ok) throw Error((await r.json()).error)
      }
      onDone(limited)
    } catch (e) {
      fail(e.message)
    }
  }
  return (
    <form className="fa-stack fa-box fa-confirm" onSubmit={login}>
      <h2>{limited ? 'Forms portal' : 'Sign in to respond'}</h2>
      {collection && <p>This link requires an account. If you expected to respond without signing in, ask the sender for an “Anyone with the link” QR code.</p>}
      {!portal && (
        <button type="button" onClick={() => toggle(!limited)}>
          {limited ? 'Use Field Planner account' : 'Use forms-only account'}
        </button>
      )}
      <label>
        Username
        <input name="login" autoComplete="username" required />
      </label>
      <label>
        Password
        <input type="password" name="password" required autoComplete="current-password" />
      </label>
      <button className="primary">Sign in</button>
      {error && <p role="alert">{error}</p>}
    </form>
  )
}

export default function Participate({ context, back, portal = false, role }) {
  const [session, open] = useState(),
    [error, fail] = useState(),
    [limited, set] = useState(portal)
  const request = client(limited)
  const config = useRef({ ...context })
  const running = useRef(false)
  async function start(edit = false, mode = limited, again = false, restart = false) {
    if (running.current) return
    running.current = true
    fail(null)
    const ctx = config.current
    if (again && !edit) delete ctx.id
    if (ctx.token) {
      const key = 'fp.collect.' + ctx.token.slice(-14)
      try {
        ctx.browser = localStorage.getItem('fp.form.browser') || nonce()
        localStorage.setItem('fp.form.browser', ctx.browser)
        ctx.secret = sessionStorage.getItem(key) || nonce()
        sessionStorage.setItem(key, ctx.secret)
      } catch {
        ctx.browser ||= nonce()
        ctx.secret ||= nonce()
      }
    }
    try {
      const r = await client(mode)('start', { ...ctx, edit, restart })
      ctx.id = r.id
      open(r)
    } catch (e) {
      fail(e)
    } finally {
      running.current = false
    }
  }
  useEffect(() => {
    start()
  }, [])
  if (error?.status === 401)
    return (
      <SignIn
        portal={false}
        collection={!!context.token}
        onDone={(mode) => {
          set(mode)
          start(false, mode)
        }}
      />
    )
  if (error)
    return (
      <div className="fa-box fa-stack">
        <p role="alert">
          {error.status === 404 ? 'This link is unavailable or has expired.' : error.message}
        </p>
        {error.message === 'Your submission is available to edit in this session.' && (
          <button onClick={() => start(true)}>Edit my response</button>
        )}
        {[
          'Another response is in progress. Use its private session to continue.',
          'The time limit has elapsed.',
        ].includes(error.message) && (
          <button
            onClick={() => {
              if (
                window.confirm(
                  'Start over? The earlier draft will close and its answers will no longer be available. Timed attempts count toward the limit.',
                )
              )
                start(false, limited, true, true)
            }}
          >
            Start fresh
          </button>
        )}
        {back && <button onClick={back}>Back to forms</button>}
        <button onClick={() => start()}>Try again</button>
      </div>
    )
  return session ? (
    <Fill
      key={session.id + ':' + session.revision}
      session={session}
      role={role}
      back={back}
      request={request}
      restart={(edit) => start(edit, limited, true)}
      context={config.current}
      portal={limited}
    />
  ) : (
    <p>Opening form…</p>
  )
}
