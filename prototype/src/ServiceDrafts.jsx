import React, { createContext, useContext, useRef } from 'react'
import { useDraftGuard } from './draftGuard'
import { Button } from './ui'

const Drafts = createContext(null)

// Mounted once per workspace and destination. No notes are written to browser storage.
export function ServiceDrafts({children}) {
  const drafts = useRef(new Map())
  useDraftGuard(() => drafts.current.size > 0)
  return <Drafts.Provider value={drafts.current}>{children}</Drafts.Provider>
}

export function ServiceForm({identity, busy, children, save}) {
  const drafts = useContext(Drafts)
  const formRef = useRef(null)
  const restore = React.useCallback(form => {
    formRef.current = form
    const draft = drafts.get(identity)
    if (!form || !draft) return
    for (const field of form.elements) {
      if (!field.name || field.name === 'confirmed' || field.disabled || !draft.has(field.name)) continue
      const values = draft.getAll(field.name)
      if (field.type === 'checkbox') field.checked = values.includes(field.value)
      else field.value = values[0]
    }
  }, [drafts, identity])
  function discard() {
    if (drafts.has(identity) && !window.confirm('Discard the unsaved changes to this service form?')) return
    drafts.delete(identity)
    formRef.current.reset()
  }
  return <form ref={restore} onChange={event => {
    if (event.target.name === 'completion') event.currentTarget.elements.namedItem('confirmed').checked = false
    const changes = new FormData(event.currentTarget)
    changes.delete('confirmed')
    drafts.set(identity, changes)
  }}
    onSubmit={async event => {
      event.preventDefault()
      if (busy) return
      const form = event.currentTarget
      const submitted = drafts.get(identity)
      if (await save(event) && drafts.get(identity) === submitted) {
        drafts.delete(identity)
        form.reset()
      }
    }}>
    <fieldset className="filterbar form-fields" disabled={busy}>
      {children}
      <Button type="button" onClick={discard}>Reset form</Button>
    </fieldset>
  </form>
}
