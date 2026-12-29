import React, { useRef, useState } from 'react'
import { Copy, QrCode, Mail, Share2 } from 'lucide-react'
import './distribution.css'

const audiences = {
  authenticated: 'Authenticated Field Planner users',
  selected: 'People with response permission',
  anyone: 'Anyone with the link',
}
const accessLabel = audience => audience === 'anyone' ? 'No sign-in required' : 'Sign-in required'
const contact = { name: 'Name', email: 'Email address', employee: 'Employee identifier' }
function status(link) {
  if (!link.active) return 'Revoked'
  if (link.expires && Date.parse(link.expires) <= Date.now()) return 'Expired'
  if (link.settings.maximum && link.completed >= link.settings.maximum) return 'Full'
  return link.recipient && link.completed != null ? (link.completed ? 'Completed' : 'Waiting') : 'Active'
}
export default function Links({ form, request, refresh, external, policy }) {
  const [settings, set] = useState({ audience: 'authenticated' })
  const [created, keep] = useState(null),
    [busy, wait] = useState(false)
  const [message, say] = useState(''),
    [error, fail] = useState('')
  const [qr, setQr] = useState(null)
  const panel = useRef(null)
  const [invitation, write] = useState('')
  const url = useRef(null)
  const patch = (value) => set({ ...settings, ...value })
  const guest = settings.audience === 'anyone',
    individual = !!settings.recipient?.trim()
  const anonymous = guest && !individual && !Object.keys(contact).some((k) => settings[k])
  const subject = (form.dirty ? 'Field Planner form' : form.title || 'Form invitation').replace(
    /[\r\n]/g,
    ' ',
  )
  function check(k, label) {
    return (
      <label className="fd-check">
        <input type="checkbox" checked={!!settings[k]} onChange={(e) => patch({ [k]: e.target.checked })} />
        {label}
      </label>
    )
  }
  async function run(task) {
    if (busy) return
    wait(true)
    fail('')
    say('')
    try {
      await task()
    } catch (e) {
      if (e.name !== 'AbortError') fail(e.message)
    } finally {
      wait(false)
    }
  }
  function copy(text) {
    run(async () => {
      try {
        await navigator.clipboard.writeText(text)
        say('Copied.')
      } catch {
        url.current?.select()
        fail('Clipboard unavailable. Select and copy the text manually.')
      }
    })
  }
  function revoke(id) {
    if (
      !window.confirm(
        'Revoke this link? Even unfinished responses through this link will stop accepting changes.',
      )
    )
      return
    run(async () => {
      await request('revoke', { id })
      if (id === created?.id) keep(null)
      await refresh()
    })
  }
  async function issue() {
    const expires = settings.expires ? new Date(settings.expires).toISOString() : null
    if (expires && Date.parse(expires) <= Date.now()) throw Error('Choose a future expiration date.')
    if (
      guest &&
      !window.confirm(
        'Anyone who receives this link can see the published questions and images. Confirm you have removed private details before continuing.',
      )
    )
      return
    const result = await request('link', { ...settings, expires })
    setQr(null)
    keep({ ...result, audience: result.audience || settings.audience })
    request('qr', {token: result.token, preview: true})
      .then(image => setQr({id: result.id, image}))
      .catch(() => setQr({id: result.id}))
    requestAnimationFrame(() => panel.current?.scrollIntoView({block:'start'}))
    write(
      [
        'Please complete “' + subject + '”.',
        (result.audience || settings.audience) === 'anyone' ? 'No sign-in required.' : 'Sign in to Field Planner to respond.',
        expires ? 'Please submit before ' + new Date(expires).toLocaleString() + '.' : '',
        result.url,
      ]
        .filter(Boolean)
        .join('\n\n'),
    )
    await refresh()
  }
  if (!form.rights.includes('share')) return null
  return (
    <div ref={panel} className="fa-box fd fd-stack fd-collection">
      <h3>
        <QrCode size={20} /> Response link &amp; QR code
      </h3>
      {created ? (
        <div className="fd-preview fd-stack">
          <div className="fd-qr-access" role="status">
            <strong>{accessLabel(created.audience)}</strong>
            <small>{audiences[created.audience]} · Ref {created.id.slice(-6)}</small>
          </div>
          {qr?.id !== created.id ? <small>Preparing QR code…</small> : qr.image ?
            <img className="fd-qr" alt="Scan to open the response form" src={qr.image}/> :
            <small>Preview unavailable. Try Download QR code.</small>}
          <label>
            Shareable link
            <input ref={url} readOnly value={created.url} onFocus={(e) => e.target.select()} />
          </label>
          <small>Save this link or QR code before choosing Done. You can revoke it later.</small>
          <div className="fa-row">
            <button className="primary" onClick={() => copy(created.url)}>
              <Copy size={16} />
              Copy link
            </button>
            <button onClick={() => run(() => request('qr', { token: created.token }))}>
              <QrCode size={16} />
              Download QR code
            </button>
            {navigator.share && (
              <button onClick={() => run(() => navigator.share({ title: subject, text: invitation }))}>
                <Share2 size={16} />
                Share
              </button>
            )}
          </div>
          {external && created.audience !== 'anyone' && (
            <small>Need a public QR code? Save this one first, then choose Done and select Anyone with the link. Each code keeps its own access setting.</small>
          )}
          <label>
            Invitation draft
            <textarea rows={5} value={invitation} onChange={(e) => write(e.target.value)} />
          </label>
          <div className="fa-row">
            <button onClick={() => copy(invitation)}>Copy for Teams or text</button>
            <a
              href={
                'mailto:?subject=' + encodeURIComponent(subject) + '&body=' + encodeURIComponent(invitation)
              }
            >
              <Mail size={16} /> Open email draft
            </a>
          </div>
          <button
            onClick={() => {
              keep(null)
              setQr(null)
              patch({ recipient: '' })
              say('')
              fail('')
            }}
          >
            Done
          </button>
        </div>
      ) : form.status === 'published' ? (
        <>
          <label>
            Who can open this link?
            <select disabled={busy} value={settings.audience} onChange={(e) => patch({ audience: e.target.value })}>
              {Object.entries(audiences)
                .filter(([k]) => external || k !== 'anyone')
                .map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
            </select>
          </label>
          <div className="fa-row">
            <strong>{accessLabel(settings.audience)}</strong>
            {external && !guest && (
              <button type="button" disabled={busy} onClick={() => patch({audience:'anyone'})}>
                Switch to anyone with the link
              </button>
            )}
          </div>
          {settings.audience === 'selected' && (
            <small>
              Use Permissions to grant “Respond on demand” to specific people or groups. For mandatory work,
              use an Assignment link under Responsibilities.
            </small>
          )}
          {guest ? (
            <small>
              {anonymous ? 'Anonymous collection. Avoid identifying questions and uploads. ' : ''}Anyone with
              a copy can respond. Contact details are self-reported. Browser limits cannot verify one response
              per person.
            </small>
          ) : (
            <small>
              This QR code will ask respondents to sign in to Field Planner.
              {!external && ' Account-free collection is disabled by an administrator.'}
            </small>
          )}
          {!external && policy && <button onClick={policy} type="button">Manage account-free links in Access</button>}
          <details>
            <summary>Invitation, expiration & response limits</summary>
            <div className="fd-stack">
              <label>
                Individual invitation label (optional)
                <input
                  maxLength={120}
                  placeholder="Recipient name or reference"
                  value={settings.recipient || ''}
                  onChange={(e) => patch({ recipient: e.target.value })}
                />
              </label>
              {individual && (
                <small>
                  This invitation accepts one submission. Its label tracks completion and cannot verify the
                  recipient.
                </small>
              )}
              <div className="fd-grid">
                <label>
                  Expires (local time)
                  <input
                    type="datetime-local"
                    value={settings.expires || ''}
                    onChange={(e) => patch({ expires: e.target.value })}
                  />
                </label>
                {!individual && (
                  <label>
                    Total responses allowed
                    <input
                      type="number"
                      placeholder="Unlimited"
                      min="1"
                      max="1000000"
                      value={settings.maximum || ''}
                      onChange={(e) => patch({ maximum: e.target.value })}
                    />
                  </label>
                )}
              </div>
              {!individual && check('multiple', 'Allow multiple responses')}
              {check('edit', 'Allow edits after submission for untimed forms with no attempt limit')}
              <b>Ask respondents for</b>
              <div className="fd-grid">
                {Object.entries(contact).map(([k, label]) => (
                  <React.Fragment key={k}>{check(k, label)}</React.Fragment>
                ))}
              </div>
            </div>
          </details>
          <div>
            <button className="primary" disabled={busy} onClick={() => run(issue)}>
              <QrCode size={17} aria-hidden="true" /> Create link
            </button>
          </div>
          <small>
            Links stay on version {form.version} when later revisions are published. Close submissions to
            pause all collection.
          </small>
        </>
      ) : (
        <small>Publish or reopen this form to create a response link.</small>
      )}
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
      {!created && form.links?.length > 0 && (
        <small>Full links and QR codes are shown only when created. If you lost one, create a new link and revoke the old one if needed.</small>
      )}
      {form.links?.length > 0 && (
        <details open>
          <summary>Response links ({form.links.length})</summary>
          <div className="fd-stack fd-scroll">
            {form.links.map((link) => (
              <div key={link.id} className="fa-row">
                <div className="fd-grow">
                  <b>
                    {link.recipient || audiences[link.audience]} · {status(link)}
                  </b>
                  <small>
                    {accessLabel(link.audience)} · {link.recipient && audiences[link.audience] + ' · '}Version {link.version} ·{' '}
                    {link.completed != null ? link.completed + ' submitted · ' : ''}Ref {link.id.slice(-6)}
                    {link.expires && ' · Expires ' + new Date(link.expires).toLocaleString()}
                  </small>
                </div>
                {link.active && (
                  <button disabled={busy} onClick={() => revoke(link.id)}>
                    Revoke
                  </button>
                )}
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  )
}
