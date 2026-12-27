import React, {useContext, useLayoutEffect, useState} from 'react'
import {ArrowLeft, Star} from 'lucide-react'
import {label} from './availability'
import {preference, remember} from './preferences'
import './everyday.css'

export const Daily = React.createContext(null)
const key = workspace=>'daily/'+workspace

export function savedHome(session, workspace, pages) {
  const page=preference(session.user.id,key(workspace))?.home
  return pages.includes(page) ? page : null
}

// Persist only explicit choices on this device. Filter and scroll history stays in memory.
export function DailyProvider({owner,workspace,pages,navigate,children}) {
  const [snapshot,set]=useState(null)
  const [error,warn]=useState(false)
  const scope=owner+'/'+workspace
  const prefs=(snapshot?.scope===scope?snapshot.value:preference(owner,key(workspace))) || {}
  const favorites=Array.isArray(prefs.favorites)?prefs.favorites.filter(id=>pages.includes(id)):[]
  function save(change) {
    const value=change===null?{}:{...prefs,...change}
    warn(!remember(owner,key(workspace),value))
    set({scope,value})
  }
  return <Daily.Provider value={{prefs,save,pages,favorites,navigate}}>
    {error && <p role="alert">Browser storage is unavailable. Changes apply to this session only.</p>}
    {children}
  </Daily.Provider>
}

export function PageLinks({previous,page}) {
  const {pages,favorites,save}=useContext(Daily)
  const active=favorites.includes(page)
  return <>
    {previous && pages.includes(previous) && <button className="return-to" onClick={()=>window.history.back()}>
      <ArrowLeft size={15}/>Back to {label(previous)}</button>}
    {pages.includes(page) && page!=='dashboard' && <button className="return-to" aria-pressed={active}
      aria-label={(active?'Remove from':'Add to')+' favorites'} title={active?'Remove from favorites':'Add to favorites'}
      onClick={()=>save({favorites:active?favorites.filter(p=>p!==page):[...favorites,page]})}>
      <Star size={16} fill={active?'currentColor':'none'}/>{active?'Favorite':'Pin'}</button>}
  </>
}

const Memory=React.createContext(null)
export function PageMemory({trail,entry,page,workspace,children}) {
  const [item]=useState(()=>{
    const previous=trail.get(entry)
    return previous?.page===page && previous.workspace===workspace?previous:{page,workspace,values:{},y:0}
  })
  useLayoutEffect(()=>{
    trail.set(entry,item)
    const top=item.y
    let observer
    const stop=()=>observer?.disconnect()
    if(!top) window.scrollTo(0,0)
    if(top) {
      // Wait for lazy sections and their data, yielding immediately to user interaction.
      observer=new ResizeObserver(()=>{
        window.scrollTo(0,top)
        if(window.scrollY>=top-1) stop()
      })
      observer.observe(document.body)
    }
    const timer=setTimeout(stop,3500)
    const events=['wheel','pointerdown','touchstart','keydown']
    for(const name of events) window.addEventListener(name,stop)
    return ()=>{
      item.y=window.scrollY
      stop(); clearTimeout(timer)
      for(const name of events) window.removeEventListener(name,stop)
    }
  },[item,entry,trail])
  return <Memory.Provider value={item.values}>{children}</Memory.Provider>
}

export function usePageState(name,initial) {
  const memory=useContext(Memory)
  const [value,change]=useState(memory && Object.hasOwn(memory,name)?memory[name]:initial)
  useLayoutEffect(()=>{if(memory)memory[name]=value},[memory,name,value])
  return [value,change]
}
