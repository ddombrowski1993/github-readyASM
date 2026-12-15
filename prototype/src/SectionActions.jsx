import React, { useId } from 'react'
import { TaskHeading } from './ui'

export default function SectionActions({ title, help, status, children }) {
  const id = useId()
  return <section className="section-actions" aria-labelledby={id}>
    <header><TaskHeading title={title} help={help} status={status} id={id}/></header>
    {children}
  </section>
}
