import React, {createContext, useContext, useEffect, useState} from 'react'
import {SectionActions, SectionCenter} from './SectionExports'
import catalog from './toolSections.json'
import {useEnabled} from './availability'

const ToolScope = createContext(null)

export function ToolPage({group, workspace, filters={}, names, children}) {
  const [views, setViews] = useState({})
  const enabled = useEnabled()
  const options = catalog[group].sections
  const sections = Object.fromEntries((names || Object.keys(options))
    .filter(name => options[name].slice(1).every(module => enabled(module)))
    .map(name => [group+'.'+name, options[name][0]]))
  return <ToolScope.Provider value={{group, workspace, filters, sections, setViews}}>
    {children}
    <SectionCenter workspace={workspace} context={group} filters={{...filters,views}} sections={sections}/>
  </ToolScope.Provider>
}

export function ToolAction({name, params={}, disabled}) {
  const {group, workspace, filters, sections, setViews} = useContext(ToolScope)
  const id = group+'.'+name
  const title = sections[id]
  const values = JSON.stringify(params)
  useEffect(()=>{
    if (!title || values === '{}') return
    setViews(old=>({...old,[name]:JSON.parse(values)}))
    return ()=>setViews(old=>Object.fromEntries(Object.entries(old).filter(([key])=>key!==name)))
  },[name,title,values,setViews])
  return title ? <SectionActions workspace={workspace} id={id} title={title}
    filters={{...filters,views:{[name]:params}}} disabled={disabled}/> : null
}
