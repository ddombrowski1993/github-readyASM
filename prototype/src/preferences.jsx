import React from 'react'

// Use the same browser storage as the theme, scoped to the signed-in account,
// independent of the workspace the account is currently viewing.
export const MapWorkspace = React.createContext(null)
export const PreferenceOwner = React.createContext(null)
const key = (owner, name) => 'field-planner:' + owner + ':' + name

export function preference(owner, name) {
  if (owner == null) return
  try { return JSON.parse(localStorage.getItem(key(owner, name))) } catch { return null }
}

export function remember(owner, name, value) {
  if (owner == null) return
  try { localStorage.setItem(key(owner, name), JSON.stringify(value)); return true }
  catch { return false }
}
