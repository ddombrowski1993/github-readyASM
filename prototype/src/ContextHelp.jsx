import React, {createContext, lazy, Suspense, useContext, useId, useLayoutEffect, useRef, useState} from 'react'
import {createPortal} from 'react-dom'
import {Info} from 'lucide-react'
import {label, useEnabled} from './availability'
import {permitted} from './navigation'
import catalog from './trainingCatalog.json'
import {pages,sections} from './contextTopics'
import './contextHelp.css'

const Help = lazy(()=>import('./Help'))
const Scope = createContext(null)
const lessons = new Map(Object.values(catalog).flat().map(([number,page,,feature])=>[number,{page,feature}]))

export function HelpScope({page,role,children}) {
  const active = useRef(null)
  const [lesson,show] = useState(null)
  const enabled = useEnabled()
  const allowed = id => enabled(id) && permitted({user:{role}},id)
  function available(number) {
    const entry = lessons.get(number)
    return entry && allowed('Help') && allowed(entry.page) && (!entry.feature || allowed(entry.feature))
  }
  return <Scope.Provider value={{page,active,available,show}}>
    {children}
    {available(lesson) && <Suspense fallback={<p role="status">Loading tutorial…</p>}>
      <Help page={lessons.get(lesson).page} role={role} lessonNumber={lesson} close={()=>show(null)}/>
    </Suspense>}
  </Scope.Provider>
}

export function PageHint() {
  const scope = useContext(Scope)
  const topic = pages[scope?.page]
  return topic ? <Hint page title={label(scope.page)} topic={topic}/> : null
}

function position(anchor,box) {
  const rect = anchor.getBoundingClientRect()
  const view = window.visualViewport
  const left = view?.offsetLeft || 0
  const top = view?.offsetTop || 0
  const right = left + (view?.width || window.innerWidth)
  const bottom = top + (view?.height || window.innerHeight)
  const nav = document.getElementById('main-sidebar')?.getBoundingClientRect()
  const start = !document.fullscreenElement && nav?.right <= rect.left ? Math.max(left,nav.right) : left
  const width = Math.min(344,right-start-20)
  const above = rect.top-top-16
  const below = bottom-rect.bottom-16
  box.style.width = width+'px'
  box.style.maxHeight = Math.max(above,below)+'px'
  const height = box.offsetHeight
  const y = below >= height || below >= above ? rect.bottom+6 : rect.top-height-6
  box.style.left = Math.max(start+10,Math.min(right-width-10,rect.left+rect.width/2-width/2))+'px'
  box.style.top = Math.max(top+10,Math.min(bottom-height-10,y))+'px'
}

export function Hint({title,topic,page=false}) {
  const scope = useContext(Scope)
  const [description,number] = topic
  const tutorial = scope?.available(number)
  const id = useId()
  const trigger = useRef(null)
  const popup = useRef(null)
  const timer = useRef()
  const pinned = useRef(false)
  const [open,setOpen] = useState(false)
  function cancel(){ clearTimeout(timer.current) }
  function hide(){
    cancel()
    pinned.current = false
    setOpen(false)
    if(scope?.active.current?.trigger === trigger) scope.active.current = null
  }
  function reveal(pin){
    cancel()
    const other = scope?.active.current
    if(other && other.trigger !== trigger){
      if(!pin && other.pinned.current) return
      other.hide()
    }
    if(scope) scope.active.current = {trigger,pinned,hide}
    pinned.current = pin
    setOpen(true)
  }
  function leave(){
    cancel()
    if(!pinned.current) timer.current = setTimeout(hide,180)
  }
  function inside(node){
    return trigger.current?.contains(node) || popup.current?.contains(node)
  }
  useLayoutEffect(()=>()=>{
    cancel()
    if(scope?.active.current?.trigger === trigger) scope.active.current = null
  },[])
  useLayoutEffect(()=>{
    if(!open) return
    const anchor = trigger.current
    const box = popup.current
    const adjust = ()=>{
      const rect = anchor.getBoundingClientRect()
      if(!anchor.getClientRects().length || rect.bottom<0 || rect.top>window.innerHeight) hide()
      else position(anchor,box)
    }
    const outside = event=>{ if(!inside(event.target)) hide() }
    function escape(event){
      if(event.key !== 'Escape') return
      event.stopPropagation()
      event.preventDefault()
      if(box.contains(document.activeElement)) anchor.focus({preventScroll:true})
      hide()
    }
    adjust()
    const observer = new ResizeObserver(adjust)
    observer.observe(box)
    observer.observe(anchor)
    const events = [[document,'pointerdown',outside],[document,'focusin',outside],[document,'keydown',escape],
      [document,'fullscreenchange',hide],[window,'scroll',adjust],[window,'resize',adjust],
      [window.visualViewport,'resize',adjust],[window.visualViewport,'scroll',adjust]]
    events.forEach(([node,name,fn])=>node?.addEventListener(name,fn,true))
    return ()=>{
      observer.disconnect()
      events.forEach(([node,name,fn])=>node?.removeEventListener(name,fn,true))
    }
  },[open])
  const name = 'About '+title+(page?' page':'')
  return <>
    <button ref={trigger} type="button" aria-label={name} className={'fp-info'+(page?' page-info':'')}
      aria-haspopup={tutorial ? "dialog" : undefined} aria-expanded={open} aria-controls={open?id:undefined} aria-describedby={open?id+'-text':undefined}
      onPointerEnter={e=>{cancel(); if(e.pointerType==='mouse' && !open) timer.current=setTimeout(()=>reveal(false),240)}}
      onPointerLeave={leave}
      onKeyDown={e=>{
        if(e.key==='Tab' && open && tutorial && !e.shiftKey){
          e.preventDefault()
          popup.current.querySelector('button').focus()
        }
      }}
      onClick={e=>{e.preventDefault(); e.stopPropagation(); pinned.current ? hide() : reveal(true)}}>
      <Info size={page?20:16} aria-hidden="true"/>
    </button>
    {open && createPortal(<div className="fp-tip" ref={popup} id={id} role={tutorial?'dialog':'tooltip'}
      aria-label={title} aria-describedby={id+'-text'} onPointerEnter={cancel} onPointerLeave={leave}
      onClick={e=>e.stopPropagation()} onPointerDown={e=>e.stopPropagation()}>
      <strong>{title}</strong>
      <div id={id+'-text'}>{description}</div>
      {tutorial && <button type="button" onKeyDown={e=>{
        if(e.key==='Tab'){
          trigger.current.focus({preventScroll:true})
          if(e.shiftKey) e.preventDefault()
          else hide()
        }
      }} onClick={()=>{
        trigger.current.focus({preventScroll:true})
        hide()
        scope.show(number)
      }}>Watch tutorial · Video {number}</button>}
    </div>,trigger.current.closest('dialog[open]') || document.fullscreenElement || document.body)}
  </>
}

export function SectionHint({title}) {
  return <Hint title={title} topic={sections[title]}/>
}
