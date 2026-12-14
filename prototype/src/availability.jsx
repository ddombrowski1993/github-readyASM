import React from 'react'

export const Availability = React.createContext({})
export function useEnabled() {
  const choices = React.useContext(Availability)
  return name => choices[name] !== false
}
export const label = name => Object.hasOwn(names, name) ? names[name] : name

export const names = {
  dashboard: 'Dashboard', equipment: 'Equipment Reporting', Employees: 'Employees & Teams',
  'Areas & Maps': 'Areas & Assignments', 'PMT Monthly Scheduler': 'PMT Scheduler',
  Calibration: 'Calibration Scheduler', 'View Schedule': 'All Schedules',
  'Brand Enhancement': 'BET Service Tracker', Weather: 'Weather Outlook',
  'Report generation': 'Generate Reports', 'Manager tools': 'Manager Tools',
  'Admin controls': 'Admin Controls', 'My profile': 'My Profile', Help: 'Help & How To',
  'Published schedules': 'Published Schedules', 'Schedule reconciliation': 'Review Schedule Changes',
  'Territory scenarios': 'Planning Scenarios',
}
export const pageKey = value => value === 'Review Assignment Changes' ? 'Schedule reconciliation' : Object.keys(names).find(key => names[key] === value) || value
