import React, {useContext,useState} from 'react'
import {Daily} from './everyday'
import {Button} from './ui'

// Keep these choices independent of the active draft and the publish workflow.
export default function ScheduleDefaults({service,options,settings,apply,locked}) {
  const {prefs,save}=useContext(Daily)
  const key='scheduler-'+service
  const stored=prefs[key]
  const [status,tell]=useState('')
  const pmt=service==='PMT'
  const {direction,mode,dailyLimit,capacity,weekdays}=settings
  const current=pmt?{direction,mode,dailyLimit:Number(dailyLimit)}:{direction,capacity:Number(capacity),weekdays}
  const valid=row=>{
    if(!row || !options.directions.includes(row.direction))return false
    if(pmt)return options.modes.includes(row.mode) && Number.isInteger(row.dailyLimit) && row.dailyLimit>=1 && row.dailyLimit<=60
    return Number.isInteger(row.capacity) && row.capacity>=1 && row.capacity<=(service==='BET'?40:10)
      && Array.isArray(row.weekdays) && row.weekdays.length && row.weekdays.every(day=>options.days.includes(day))
  }
  return <div className="schedule-defaults">
    <small>Keep {service} direction and {pmt?'mode and daily limit':'daily capacity and workdays'} for this workspace on this device. Apply before building a draft.</small>
    <div className="daily-actions">
      <Button type="button" disabled={!valid(current)} onClick={()=>{save({[key]:current});tell('Options selected for reuse.')}}>Remember options</Button>
      {stored && <>
        <Button type="button" disabled={locked||!valid(stored)} onClick={()=>{
          const {direction,mode,dailyLimit,weekdays,capacity}=stored
          apply(pmt?{direction,mode,dailyLimit}:{direction,weekdays,capacity})
          tell('Options applied. Check the settings before generating.')
        }}>Apply remembered options</Button>
        <Button type="button" onClick={()=>{save({[key]:null});tell('Remembered options removed.')}}>Forget options</Button>
      </>}
    </div>
    {stored && !valid(stored) && <p role="alert">These options are no longer available. Save a new selection.</p>}
    {status && <p role="status">{status}</p>}
  </div>
}
