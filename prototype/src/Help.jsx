import React, {useEffect, useRef, useState} from 'react'
import {ArrowUpRight} from 'lucide-react'
import {label, useEnabled} from './availability'
import {Button, Panel, SearchBox} from './ui'
import {permitted} from './navigation'
import TrainingVideo from './TrainingVideo'
import lesson from './setupVideo.json'
import content from './helpContent.json'

function Article({section,navigate,close}) {
  return <div className="help-items">
    {section.items.map(({text},index)=><p key={index}>
      {text.split('**').map((part,i)=>i%2?<strong key={i}>{part}</strong>:part)}
    </p>)}
    {section.module && (close ? <Button onClick={close}>Return to {label(section.module)}</Button>
      : <Button icon={ArrowUpRight} onClick={()=>navigate(section.module,'',section.view?{view:section.view}:null)}>
        Open {label(section.module)}</Button>)}
  </div>
}

export default function Help({topic,navigate,role,playbook,page,close}) {
  const enabled = useEnabled()
  const [search,setSearch] = useState(topic||'')
  const filter=search.trim().toLowerCase()
  const sections=content.sections.filter(item=>
    (!item.module || (enabled(item.module) && permitted({user:{role}},item.module))) &&
    (!item.requires || enabled(item.requires)) && (!page || item.module===page) &&
    [item.title,item.module && label(item.module),...item.items.map(row=>row.text)].some(value=>
      value && value.replaceAll('**','').toLowerCase().includes(filter)))
  const showLesson = !playbook && enabled('Getting Started') && permitted({user:{role}},'Getting Started') &&
    [lesson.title,lesson.description,'video training',...lesson.chapters.map(row=>row.title)]
      .some(text=>text.toLowerCase().includes(filter))
  const target=playbook && sections.some(row=>row.module==='Manager tools')?'Manager/Admin':playbook?'Rules To Remember':''
  const article=useRef(null)
  const dialog=useRef(null)
  useEffect(()=>{
    if(dialog.current) dialog.current.showModal()
    else if(target) article.current?.focus()
  },[target])
  if(page) return <dialog className="context-help" ref={dialog} aria-label={'Help for '+label(page)} onClose={close}>
    <header><h2>{label(page)}</h2><Button onClick={()=>dialog.current.close()}>Close Help</Button></header>
    {sections.map(section=><section key={section.title}><h3>{section.title}</h3>
      <Article section={section} close={()=>dialog.current.close()}/></section>)}
  </dialog>
  return <>
    <h1>Help &amp; How To</h1>
    <Panel title="Field Planner guide" subtitle={content.notice}
      action={<SearchBox value={search} onChange={setSearch} placeholder="Search the guide…" />}>
      {showLesson && <TrainingVideo lesson={lesson}/>}
      {!showLesson && !sections.length && <p role="status">No instructions match your search.</p>}
      {sections.map(section=><details key={section.title+Boolean(filter)} className="help-section"
        open={!!filter || target===section.title || undefined}>
        <summary ref={target===section.title?article:null}>{section.title}</summary>
        <Article section={section} navigate={navigate}/>
      </details>)}
    </Panel>
  </>
}
