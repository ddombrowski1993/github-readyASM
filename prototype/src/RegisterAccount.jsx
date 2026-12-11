import React, { useState } from 'react'
import { Pending, post, useResource } from './live'
import { Button } from './ui'

const ignoreExpiry = () => {}
const fields = {
  'Employee information': { first_name: 'First name', last_name: 'Last name', position_title: 'Position / job title', s_number: 'S Number' },
  'Home base': { street_address: 'Street address', city: 'City', state: 'State', zip_code: 'ZIP code' },
  'Sign-in information': { username: 'Username', email: 'Email', password: 'Password', confirmation: 'Confirm password' },
}

export default function RegisterAccount({ enter, onBack }) {
  const { data, error } = useResource('register', ignoreExpiry)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState('')
  async function register(event) {
    event.preventDefault()
    const values = Object.fromEntries(new FormData(event.currentTarget))
    setBusy(true)
    setFailure('')
    try {
      await post('register', values)
      try {
        await post('login', { identifier: values.username, password: values.password })
        await enter()
      } catch {
        onBack('Account created. Sign in with your new username and password.')
      }
    } catch (failure) {
      setFailure(failure.message)
    } finally {
      setBusy(false)
    }
  }
  return <form onSubmit={register}>
    <h2>Create an account</h2>
    {!data ? <Pending error={error} /> : <>
      {Object.entries(fields).map(([heading, group]) => <section key={heading}>
        <h3>{heading}</h3>
        <div className="filterbar">{Object.entries(group).map(([name, label]) => <label className="login-field" key={name}>
          {label}<input name={name} type={name === 'email' ? 'email' : ['password', 'confirmation'].includes(name) ? 'password' : 'text'}
            maxLength={name === 'state' ? 2 : undefined} autoComplete={['password', 'confirmation'].includes(name) ? 'new-password' : name === 'username' ? 'username' : undefined} required />
        </label>)}</div>
      </section>)}
      <h3>Account recovery</h3>
      <label className="select-control">Recovery question<select name="secret_question" aria-label="Recovery question" required defaultValue="">
        <option value="" disabled>Choose a question</option>
        {data.questions.map(question => <option key={question}>{question}</option>)}
      </select></label>
      <label className="login-field">Recovery answer<input name="secret_answer" type="password" autoComplete="off" required /></label>
      {failure && <p role="alert" className="form-error">{failure}</p>}
      <Button type="submit" variant="primary" disabled={busy}>{busy ? 'Creating account…' : 'Create account'}</Button>
    </>}
    <div className="login-links"><Button type="button" disabled={busy} onClick={() => onBack()}>Back to sign in</Button></div>
  </form>
}
