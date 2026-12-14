import React from 'react'
import { SectionActions, SectionCenter } from './SectionExports'
import catalog from './ScheduleExports.json'

// Section selection is separate from saved PMT workbook column preferences.
export function scheduleReports(workspace, group, filters, names, ready = true, buildRequest) {
  const titles = catalog[group].titles
  const keys = (names || Object.keys(titles)).filter(Boolean)
  const sections = Object.fromEntries(keys.map(name => [group + '.' + name, titles[name]]))
  const action = (name, only) => ready && keys.includes(name) && <SectionActions workspace={workspace} buildRequest={buildRequest}
    id={group + '.' + name} only={only} filters={filters} title={titles[name]} />
  const heading = name => ready && keys.includes(name) && <div className="filterbar">
    <h3>{titles[name]}</h3>{action(name)}
  </div>
  const center = ready && <SectionCenter workspace={workspace} buildRequest={buildRequest} sections={sections}
    context={group + (filters.group ? '-' + filters.group : '')} filters={filters} />
  return { action, heading, center }
}
