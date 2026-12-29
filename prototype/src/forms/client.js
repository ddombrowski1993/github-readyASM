import { useEffect, useRef, useState } from 'react'
import { useDraftGuard } from '../draftGuard'

export const nonce = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(24)), (x) => x.toString(16).padStart(2, '0')).join('')

export function client(portal = false) {
  return async (action, params = {}, file) => {
    const headers = portal ? { 'X-Forms-Portal': '1' } : {}
    if (file) headers['X-Form-Data'] = encodeURIComponent(JSON.stringify(params))
    else headers['Content-Type'] = 'application/json'
    const res = await fetch('/api/forms/' + action, {
      method: 'POST',
      headers,
      body: file || JSON.stringify(params),
    })
    if (!res.ok) {
      const body = await res.json().catch(() => ({}))
      throw Object.assign(Error(body.error || 'Could not complete this request.'), { status: res.status })
    }
    if (res.headers.get('Content-Type')?.includes('application/json')) return res.json()
    if (action === 'qr' && params.preview) {
      const png = await res.blob()
      if (png.type !== 'image/png') throw Error('QR code unavailable.')
      return new Promise((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(reader.result)
        reader.onerror = () => reject(Error('QR code unavailable.'))
        reader.readAsDataURL(png)
      })
    }
    const link = document.createElement('a')
    link.href = URL.createObjectURL(await res.blob())
    link.download =
      res.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] ||
      'Field Planner.' + (params.export || 'png')
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 30000)
  }
}

// A single writer keeps the exact failed envelope until acknowledgement. New edits
// are coalesced behind it. Revisions and request IDs protect two-tab and lost-ack cases.
export function useWriter(revision, save) {
  const ref = useRef({ revision }),
    [state, say] = useState('Saved')
  const w = ref.current
  useDraftGuard(() => !!(w.next || w.pending || w.active))
  async function flush() {
    clearTimeout(w.timer)
    if (w.active) return w.active
    if (!w.pending && !w.next) return true
    say('Saving…')
    w.active = Promise.resolve()
      .then(async () => {
        while (w.pending || w.next) {
          if (!w.pending) {
            w.pending = { ...w.next, revision: w.revision, requestId: nonce() }
            w.next = null
          }
          try {
            const ack = await save(w.pending)
            w.revision = ack.revision
            w.pending = null
          } catch (e) {
            if (e.status === 422 || e.status === 413) {
              w.next = w.next || w.pending
              w.pending = null
            }
            say(!navigator.onLine ? 'Waiting for connection' : e.message + ' · Retry required')
            return false
          }
        }
        say('Saved')
        return true
      })
      .finally(() => {
        w.active = null
      })
    return w.active
  }
  function edit(patch) {
    w.next = patch
    say(navigator.onLine ? 'Changes not yet saved' : 'Waiting for connection')
    clearTimeout(w.timer)
    w.timer = setTimeout(flush, 600)
  }
  useEffect(() => {
    const retry = () => flush()
    window.addEventListener('online', retry)
    return () => {
      clearTimeout(w.timer)
      window.removeEventListener('online', retry)
    }
  }, [])
  return { state, edit, flush, w }
}
