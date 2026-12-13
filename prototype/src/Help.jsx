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

export default function Help({ playbook, navigate }) {
  const [search, setSearch] = useState('')
  const filter = search.trim().toLowerCase()
  const sections = content.sections.filter(section => [section.title, ...section.items.flatMap(Object.values)]
    .some(text => text.replaceAll('**', '').toLowerCase().includes(filter)))
  return <>
    <h1>{playbook ? 'Manager Playbook' : 'Help / How To'}</h1>
    <Panel title="Field Planner guide" subtitle="Fast guide for stores, assignments, schedules, reports, and manager review."
      action={<SearchBox value={search} onChange={setSearch} placeholder="Search the guide…" />}>
      <p className="help-notice">{content.notice}</p>
      <div className="help-actions"><Button onClick={() => navigate('Stores')}>Stores</Button>
        <Button onClick={() => navigate('Areas & Maps')}>Areas & Maps</Button>
        <Button onClick={() => navigate('Published schedules')}>Published schedules</Button></div>
    </Panel>
    <Panel title="Instructions">
      {!sections.length && <p className="empty">No instructions match your search.</p>}
      {sections.map(section => <details key={section.title + Boolean(filter)} className="help-section" open={filter ? true : undefined}>
        <summary>{section.title}</summary>
        <div className="help-items">
          {section.items.map((item, index) => item.heading
            ? <h3 key={index}>{item.heading}</h3>
            : <p key={index}>{item.title && <strong>{item.title} · </strong>}{emphasis(item.text)}</p>)}
          {guides[section.title] && <Button icon={ArrowUpRight} onClick={() => navigate(guides[section.title])}>Open workflow</Button>}
        </div>
      </details>)}
    </Panel>
  </>
}
