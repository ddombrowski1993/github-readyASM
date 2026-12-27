import {preference} from './preferences'

export const reportKey=(workspace,scope='workspace',manager='')=>['reports',workspace,scope,manager||''].join('/')
export function reportChoices(owner,key) {
  const saved=preference(owner,key)
  return Array.isArray(saved)?saved.filter(p=>typeof p?.name==='string' && p.settings):[]
}

// A saved set of filters cannot widen report scope or set a revision.
export function reportFilters(settings){
  const values={}
  for(const key of ['type','range','work_group','employee','team','city','status','priority','report_week','start','end']){
    if(typeof settings[key]==='string')values[key]=settings[key]
  }
  if(typeof settings.exceptions_only==='boolean')values.exceptions_only=settings.exceptions_only
  return values
}
