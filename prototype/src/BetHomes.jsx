import React, {useState} from 'react'
import {useEnabled} from './availability'
import {useResource} from './live'

export function useBetHomes(workspace, revision, onExpired, active, ...filters) {
  const [show, setShow] = useState(true)
  const allowed = useEnabled()('Areas & Maps') && active
  const path = allowed && show ? 'workspaces/'+workspace+'/map?bases=bet&rev='+revision : null
  const {data, error, pending} = useResource(path, onExpired)
  const homes = (data || []).filter(person => filters.every(key =>
    !key || key === 'team:'+person.team_id || key === 'employee:'+person.id))
  const control = allowed && <>
    <label className="checkbox-row"><input type="checkbox" checked={show}
      onChange={event=>setShow(event.target.checked)}/> Show BET home bases</label>
    {show && <span className="thresholds" role="status">
      {error || (pending ? 'Loading home bases…' : homes.length
        ? '⌂ '+homes.length+' mapped · Private locations are excluded from downloads.'
        : 'No mapped BET employees in this view. Check the filters, employee role, team and home coordinates.')}
    </span>}
  </>
  return {homes, control}
}
