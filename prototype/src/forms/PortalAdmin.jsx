import React, { useEffect, useState } from 'react'
import { FileSpreadsheet, FileText, ShieldCheck } from 'lucide-react'
import './distribution.css'

function TurnoverRecord({ row, download, exportFile }) {
  return (
    <div className="fd-stack">
      <b>
        Store {row.store_number} · {row.survey_date} · {row.survey_type}
      </b>
      <small>
        Surveyed by {row.asm} · Version {row.template_version}
      </small>
      {download && (
        <div className="fa-row">
          <button onClick={() => exportFile('xlsx')}>
            <FileSpreadsheet size={16} />
            Excel
          </button>
          <button onClick={() => exportFile('pdf')}>
            <FileText size={16} />
            PDF
          </button>
        </div>
      )}
      {row.template.sections.map((s, i) => (
        <div key={i} className="fd-stack">
          <h3>{s.title}</h3>
          {s.questions
            .filter((q) => !q.when || row.answers[q.when[0]] === q.when[1])
            .map((q) => (
              <div key={q.id}>
                <b>{q.text}</b>
                <p>{row.answers[q.id] ?? 'Unanswered'}</p>
                {row.notes[q.id] && <small>Note · {row.notes[q.id]}</small>}
              </div>
            ))}
        </div>
      ))}
    </div>
  )
}

function Handoff({ accounts, run, request, refresh }) {
  const [record, show] = useState(null),
    [survey, pick] = useState('')
  const [member, to] = useState(''),
    [download, allow] = useState(false)
  async function load() {
    const result = await request('turnover-list', {})
    show(result)
    if (!survey) pick(result.items[0]?.id || '')
  }
  async function update(member, revoke = false) {
    await request('turnover-grant', { survey, member, download, revoke })
    await load()
    await refresh()
    return revoke ? 'Access removed.' : 'Survey shared.'
  }
  return (
    <div className="fa-box fd-stack">
      <h3>New Site Turnover Survey</h3>
      <p>Share one completed survey with a forms-only account.</p>
      {!record ? (
        <div>
          <button onClick={() => run(load)}>Choose completed survey</button>
        </div>
      ) : !record.items.length ? (
        <small>No completed surveys in your area.</small>
      ) : (
        <>
          <label>
            Recent surveys (last 100) and earlier shares
            <select value={survey} onChange={(e) => pick(e.target.value)}>
              {record.items.map((r) => (
                <option value={r.id} key={r.id}>
                  Store {r.store_number} · {r.survey_date} · {r.id.slice(-6)}
                </option>
              ))}
            </select>
          </label>
          {record.grants
            .filter((g) => g.survey === survey)
            .map((g) => (
              <div key={g.member} className="fa-row">
                <b>
                  {accounts.find((a) => a.id === g.member)?.name || 'Unavailable account'} ·{' '}
                  {g.download ? 'Review & export' : 'Review only'}
                </b>
                <button onClick={() => run(() => update(g.member, true))}>Remove</button>
              </div>
            ))}
          {accounts.length ? (
            <>
              <label>
                Reviewer
                <select value={member} onChange={(e) => to(e.target.value)}>
                  <option value="">Select a reviewer</option>
                  {accounts.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} · {p.role}
                    </option>
                  ))}
                </select>
              </label>
              <label className="fd-check">
                <input type="checkbox" checked={download} onChange={(e) => allow(e.target.checked)} />
                Allow Excel & PDF exports
              </label>
              <div>
                <button
                  className="primary"
                  disabled={!member || !survey}
                  onClick={() => run(() => update(Number(member)))}
                >
                  Share survey
                </button>
              </div>
            </>
          ) : (
            <small>Ask an administrator to set up a forms-only reviewer for your area.</small>
          )}
        </>
      )}
    </div>
  )
}
export default function PortalAdmin({ library, request, refresh }) {
  const [people, set] = useState([]),
    [staff, list] = useState([]),
    [area, choose] = useState('')
  const [busy, wait] = useState(false),
    [error, fail] = useState(''),
    [message, say] = useState('')
  const [record, inspect] = useState(null)
  const { user, admin, external, turnover, handoffs = [] } = library
  const portal = user.id < 0,
    accounts = people.filter((p) => p.id < 0)
  const url = location.origin + '/#portal'
  async function run(task) {
    if (busy) return
    wait(true)
    say('')
    fail('')
    try {
      say((await task()) || '')
    } catch (e) {
      fail(e.message)
    } finally {
      wait(false)
    }
  }
  async function reload() {
    const result = await request('people', {})
    set(result.people)
  }
  useEffect(() => {
    if (!portal) run(reload)
  }, [user.id])
  async function create(form) {
    const params = Object.fromEntries(new FormData(form))
    params.creator = params.creator === 'on'
    await request('member', params)
    form.reset()
    choose('')
    list([])
    await reload()
    return 'Forms-only account created. Share the sign-in address and credentials privately.'
  }
  async function review(item, format) {
    const row = await request('turnover-review', { area: item.area_id, survey: item.survey, export: format })
    if (!format) inspect({ item, row })
  }
  return (
    <div className="fd fd-stack">
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
      {busy && <small role="status">Working…</small>}
      <fieldset disabled={busy} className="fd-stack">
        {!portal && (
          <label>
            Forms-only sign-in address
            <input value={url} readOnly onFocus={(e) => e.target.select()} />
          </label>
        )}
        {admin && (
          <>
            <div className="fa-box fd-stack">
              <h3>
                <ShieldCheck size={17} /> Collection policy
              </h3>
              <p>
                Account-free links are {external ? 'enabled' : 'disabled'}. Turning them off revokes all
                existing account-free links.
              </p>
              <div>
                <button
                  onClick={() => {
                    if (
                      window.confirm(
                        external
                          ? 'Disable collection and permanently revoke all account-free links?'
                          : 'Allow owners to issue account-free links?',
                      )
                    )
                      run(async () => {
                        await request('external', { enabled: !external })
                        await refresh()
                        return 'Collection policy updated.'
                      })
                  }}
                >
                  {external ? 'Disable' : 'Enable'} account-free links
                </button>
              </div>
            </div>
            <div className="fa-box fd-stack">
              <h3>Forms-only accounts</h3>
              <p>
                These accounts have no dashboard or operational workspace access. Assign forms and grant
                review permissions separately.
              </p>
              <details>
                <summary>Create a restricted account</summary>
                <form
                  className="fd-stack"
                  onSubmit={(e) => {
                    e.preventDefault()
                    const form = e.currentTarget
                    run(() => create(form))
                  }}
                >
                  <div className="fd-grid">
                    <label>
                      Display name
                      <input name="name" maxLength={100} required />
                    </label>
                    <label>
                      Sign-in name
                      <input name="login" autoComplete="off" maxLength={100} required />
                    </label>
                    <label>
                      Password (14+ characters)
                      <input
                        type="password"
                        name="password"
                        autoComplete="new-password"
                        minLength={14}
                        maxLength={256}
                        required
                      />
                    </label>
                  </div>
                  <label>
                    Reporting area
                    <select
                      required
                      name="area"
                      value={area}
                      onChange={(e) => {
                        const v = e.target.value
                        choose(v)
                        list([])
                        if (v)
                          run(async () => list((await request('directory', { area: Number(v) })).staff || []))
                      }}
                    >
                      <option value="">Choose an area</option>
                      {people
                        .filter((p) => p.id > 0)
                        .map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                    </select>
                  </label>
                  {staff.length > 0 && (
                    <label>
                      Employee association
                      <select key={area} name="employee">
                        <option value="">No association</option>
                        {staff.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.full_name}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  <label className="fd-check">
                    <input type="checkbox" name="creator" />
                    Coordinator · allow form creation
                  </label>
                  <div>
                    <button type="submit" className="primary">
                      Create account
                    </button>
                  </div>
                </form>
              </details>
              <div className="fd-stack fd-scroll">
                {accounts.map((p) => (
                  <div className="fa-row" key={p.id}>
                    <span className="fd-grow">
                      {p.name} · {p.role}
                      <small>{people.find((a) => a.id === p.area)?.name}</small>
                    </span>
                    <button
                      onClick={() => {
                        if (
                          window.confirm(
                            'Disable forms-only access for ' + p.name + ' and end their sessions?',
                          )
                        )
                          run(async () => {
                            await request('disable', { member: p.id })
                            await reload()
                            return 'Account disabled.'
                          })
                      }}
                    >
                      Disable
                    </button>
                  </div>
                ))}
              </div>
            </div>
          </>
        )}
        {turnover && !portal && <Handoff accounts={accounts} run={run} request={request} refresh={refresh} />}
        {turnover && portal && (
          <div className="fa-box fd-stack">
            <h3>Shared turnover surveys</h3>
            {!handoffs.length && <small>No surveys shared with this account.</small>}
            {handoffs.map((item) => (
              <button key={item.survey} onClick={() => run(() => review(item))}>
                Review survey · {item.survey.slice(-6)} · {item.download ? 'Export enabled' : 'Read only'}
              </button>
            ))}
            {record && (
              <TurnoverRecord
                row={record.row}
                download={record.item.download}
                exportFile={(fmt) => run(() => review(record.item, fmt))}
              />
            )}
          </div>
        )}
      </fieldset>
    </div>
  )
}
