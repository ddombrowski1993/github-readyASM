import { useEnabled } from './availability'
import React, { useState } from 'react'
import { ArrowUpRight } from 'lucide-react'
import { Button, Panel, SearchBox } from './ui'
import content from './helpContent.json'

const guides = {
  Assignments: 'Areas & Maps', 'PMT Changes': 'PMT Monthly Scheduler',
  Schedules: 'View Schedule', Reports: 'Report generation',
  Imports: 'Stores', 'Schedule Changes': 'BET Scheduler', 'Follow-Ups': 'Follow-Ups',
}

function emphasis(text) {
  return text.split(/(\*\*[^*]+\*\*)/).map((part, index) =>
    part.startsWith('**') ? <strong key={index}>{part.slice(2, -2)}</strong> : part)
}

export default function Help({ navigate }) {
  const enabled = useEnabled()
  const [search, setSearch] = useState('')
  const filter = search.trim().toLowerCase()
  const entryModule = {Dashboard:'dashboard','Areas and Maps':'Areas & Maps',Reports:'Report generation'}
  const sections = content.sections.map(section => {
    if (!['Start Here','Where To Go'].includes(section.title)) return section
    return {...section,items:section.items.filter(item => {
      const key = item.title.replace(/^\d+\. /,'')
      return key === 'Schedulers' ? ['PMT Monthly Scheduler','BET Scheduler','Calibration'].some(enabled) : enabled(entryModule[key] || key)
    })}
  }).filter(section => section.items.length).filter(section => enabled(guides[section.title])).filter(section => [section.title, ...section.items.flatMap(Object.values)]
    .some(text => text.replaceAll('**', '').toLowerCase().includes(filter)))
  return <>
    <h1>Help / How To</h1>
    <Panel title="Field Planner guide" subtitle="Fast guide for stores, assignments, schedules, reports, and manager review."
      action={<SearchBox value={search} onChange={setSearch} placeholder="Search the guide…" />}>
      <p className="help-notice">{content.notice}</p>
      <div className="help-actions">{enabled('Stores') && <Button onClick={() => navigate('Stores')}>Stores</Button>}
        {enabled('Areas & Maps') && <Button onClick={() => navigate('Areas & Maps')}>Areas & Maps</Button>}
        {enabled('Published schedules') && <Button onClick={() => navigate('Published schedules')}>Published schedules</Button>}</div>
    </Panel>
    <Panel title="Instructions">
      {!sections.length && <p className="empty">No instructions match your search.</p>}
      {sections.map(section => <details key={section.title + Boolean(filter)} className="help-section" open={filter ? true : undefined}>
        <summary>{section.title}</summary>
        <div className="help-items">
          {section.items.map((item, index) => item.heading
            ? <h3 key={index}>{item.heading}</h3>
            : <p key={index}>{item.title && <strong>{item.title} · </strong>}{emphasis(item.text)}</p>)}
          {guides[section.title] && enabled(guides[section.title]) && <Button icon={ArrowUpRight} onClick={() => navigate(guides[section.title])}>Open workflow</Button>}
        </div>
      </details>)}
    </Panel>
  </>
}
