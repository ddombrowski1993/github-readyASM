import React, { useState } from 'react'
import { Pending, post, useResource } from './live'
import { Button } from './ui'

const ignoreExpiry = () => {}

export default function RecoverAccount({ onBack }) {
  const { data, error } = useResource('register', ignoreExpiry)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState('')
  async function recover(event) {
    event.preventDefault()
    setBusy(true)
    setFailure('')
    try {
      const result = await post('recover', Object.fromEntries(new FormData(event.currentTarget)))
      onBack(result.message)
    } catch (failure) {
      setFailure(failure.message)
    } finally {
      setBusy(false)
    }
  }
  return <form onSubmit={recover}>
    <h2>Reset your password</h2>
    <p>Enter your sign-in information and the recovery question and answer you set up.</p>
    {!data ? <Pending error={error} /> : <>
      <label className="login-field">Username or email<input name="identifier" autoComplete="username" maxLength={250} required /></label>
      <label className="login-field">Recovery question<input name="question" list="recovery-questions" maxLength={200} autoComplete="off" required /></label>
      <datalist id="recovery-questions">{data.questions.map(question => <option key={question} value={question} />)}</datalist>
      <label className="login-field">Recovery answer<input name="answer" type="password" maxLength={512} autoComplete="off" required /></label>
      <label className="login-field">New password<input name="password" type="password" autoComplete="new-password" minLength={6} maxLength={1024} required /></label>
      <label className="login-field">Confirm new password<input name="confirmation" type="password" autoComplete="new-password" required /></label>
      {failure && <p className="form-error" role="alert">{failure}</p>}
      <Button variant="primary" type="submit" disabled={busy}>{busy ? 'Resetting password…' : 'Reset password'}</Button>
    </>}
    <div className="login-links"><Button type="button" disabled={busy} onClick={() => onBack()}>Back to sign in</Button></div>
  </form>
}
