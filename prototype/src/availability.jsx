import React from 'react'

export const Availability = React.createContext({})
export function useEnabled() {
  const choices = React.useContext(Availability)
  return name => choices[name] !== false
}
export const label = name => ({equipment:'Equipment Reporting',dashboard:'Dashboard'})[name] || name
