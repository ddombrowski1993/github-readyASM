import { useEnabled } from './availability'
import React, { lazy, Suspense, useState } from 'react'
import { Button } from './ui'
import { Pending } from './live'

const ManagedPlanning = lazy(() => import('./ManagedPlanning'))

export default function PlanningScope({ role, service, onExpired, children }) {
  const enabled = useEnabled()
  const available = service === 'PMT' ? enabled('Manager tools') || enabled('Published schedules') : enabled('View Schedule')
  const [requested, setManaged] = useState(false)
  const managed = requested && available
  if (!['Manager', 'Admin'].includes(role)) return children
  return <>
    {available && <div className="filterbar" role="group" aria-label="Planning scope">
      <Button aria-pressed={!managed} onClick={() => setManaged(false)}>Planning workspace</Button>
      <Button explain="Workspace visibility" aria-pressed={managed} onClick={() => setManaged(true)}>Managed areas</Button>
    </div>}
    {managed && <Suspense fallback={<Pending />}>
      <ManagedPlanning service={service} onExpired={onExpired} />
    </Suspense>}
    {/* Keep in-progress drafts and route edits mounted during a read-only comparison. */}
    <div hidden={managed} style={managed ? undefined : { display: 'contents' }}>{children}</div>
  </>
}
