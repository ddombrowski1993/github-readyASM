import React, {useState} from 'react'
import {Button,Select} from './ui'
import {post} from './live'
import {useEnabled} from './availability'

export default function BetDestination({path, teams, roster, value, change, disabled, onExpired, drawing=false, reload}) {
  const [created,setCreated] = useState([])
  const [person,pick] = useState(null)
  const [name,rename] = useState('')
  const [saving,wait] = useState(false)
  const [error,fail] = useState('')
  const canCreate = useEnabled()('Employees')
  const available = roster.available.filter(p=>!created.some(team=>team.employee===p.id))
  const options = teams.map(t=>({value:String(t.id),label:[t.name,...(roster.members[t.id]||[])].join(' · ')}))
  async function create() {
    wait(true)
    try {
      const team = await post(path+'/brand-team',{action:'individual',employee:person.id,version:person.version,name,confirm:true})
      if(reload) reload()
      else setCreated(list=>[...list,{employee:person.id,value:String(team.id),label:team.name+' · '+person.name}])
      pick(null)
      change(String(team.id))
    } catch(e) {
      if(e.status===401) onExpired()
      else fail(e.message)
    } finally {wait(false)}
  }
  return <div className="bet-destination">
    <Select label={drawing?'Destination team':'Assign BET team'} disabled={disabled||saving}
      value={person?'new:'+person.id:value}
      options={[{value:'',label:'Choose BET team or technician'},...options,...created,
        ...(canCreate?available.map(p=>({value:'new:'+p.id,label:p.name+' · Create one-person team (#'+p.id+')'})):[]),
        ...(drawing?[]:[{value:'none',label:'Unassigned'}])]}
      onChange={key=>{
        const next=available.find(p=>'new:'+p.id===key)
        pick(next);fail('');rename(next?.name.slice(0,120)||'');change(next?'':key)
      }}/>
    {person ? <>
      <p>Create a team for {person.name} and update their employee profile. Store assignments require a separate review.</p>
      <label className="select-control">BET team name<input maxLength={120} value={name} disabled={saving}
        onChange={e=>rename(e.target.value)}/></label>
      <Button disabled={disabled||saving||!name.trim()} onClick={create}>Create team and link employee</Button>
      {error && <p role="alert">{error}</p>}
    </> : <small>{options.length||created.length?'BET assigns stores to the whole team.':
      available.length&&canCreate?'Choose a technician to create their BET team.':
      'No eligible teams. Check active Brand Enhancement teams and employees in Employees & Teams.'}</small>}
  </div>
}
