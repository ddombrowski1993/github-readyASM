import React, { useId, useState } from 'react'
import { Info } from 'lucide-react'
import { IconButton } from './ui'
import './SectionActions.css'

export default function SectionActions({ title, help, status, children }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  return <section className="section-actions" aria-labelledby={id}>
    <header><h3 id={id}>{title}</h3>
      {help && <IconButton type="button" label={'About ' + title} icon={Info}
        aria-expanded={open} aria-controls={id + '-help'} onClick={() => setOpen(!open)}
        onKeyDown={event => { if (event.key === 'Escape') setOpen(false) }} />}
      {status && <span>{status}</span>}
    </header>
    {help && <div id={id + '-help'} hidden={!open} className="task-help">{help}</div>}
    {children}
  </section>
}
