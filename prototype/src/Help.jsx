import React, { useState } from 'react'
import { ArrowUpRight } from 'lucide-react'
import { Button, Panel, SearchBox } from './ui'
import content from './helpContent.json'

const guides = {
  Assignments: '/legacy/Map_Center', 'PMT Changes': '/legacy/PMT_Monthly_Scheduler',
  Schedules: '/legacy/View_Schedule', Reports: '/legacy/Reports',
}

function emphasis(text) {
  return text.split(/(\*\*[^*]+\*\*)/).map((part, index) =>
    part.startsWith('**') ? <strong key={index}>{part.slice(2, -2)}</strong> : part)
}

export default function Help({ playbook, navigate }) {
  const [search, setSearch] = useState('')
  const filter = search.trim().toLowerCase()
  const sections = content.sections.filter(section => [section.title, ...section.items.flatMap(Object.values)]
    .some(text => text.toLowerCase().includes(filter)))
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
      {sections.map(section => <details key={section.title} className="help-section" open={filter ? true : undefined}>
        <summary>{section.title}</summary>
        <div className="help-items">
          {section.items.map((item, index) => item.heading
            ? <h3 key={index}>{item.heading}</h3>
            : <p key={index}>{item.title && <strong>{item.title} · </strong>}{emphasis(item.text)}</p>)}
          {guides[section.title] && <a className="button" href={guides[section.title]}><ArrowUpRight size={15} />Open workflow</a>}
        </div>
      </details>)}
    </Panel>
  </>
}
