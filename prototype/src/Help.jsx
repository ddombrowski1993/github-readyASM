import {PageHint} from './ContextHelp'
import React, {useEffect, useRef, useState} from 'react'
import {ArrowUpRight} from 'lucide-react'
import {label, useEnabled} from './availability'
import {Button, Panel, SearchBox, Select} from './ui'
import {permitted} from './navigation'
import TrainingVideo from './TrainingVideo'
import {trainingLibrary} from './trainingLibrary'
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

export default function Help({topic,navigate,role,playbook,page,close,lessonNumber}) {
  const enabled = useEnabled()
  const [search,setSearch] = useState(topic||'')
  const filter=search.trim().toLowerCase()
  const sections=lessonNumber ? [] : content.sections.filter(item=>
    (!item.module || (enabled(item.module) && permitted({user:{role}},item.module))) &&
    (!item.requires || enabled(item.requires)) && (!page || item.module===page) &&
    [item.title,item.module && label(item.module),...item.items.map(row=>row.text)].some(value=>
      value && value.replaceAll('**','').toLowerCase().includes(filter)))
  const groups = playbook ? [] : trainingLibrary(id=>enabled(id) && permitted({user:{role}},id),page,filter)
    .map(group=>lessonNumber ? {...group,lessons:group.lessons.filter(item=>item.number===lessonNumber)} : group)
    .filter(group=>group.lessons.length)
  const library=useRef(null)
  function jump(value) {
    if (!value) return
    const [kind,index]=value.split('-')
    const destination=library.current.querySelectorAll('[data-guide="'+kind+'"]')[index]
    if(!destination) return
    if(kind==='article') destination.parentElement.open=true
    destination.focus({preventScroll:true})
    destination.scrollIntoView({block:'start'})
  }
  const videos = groups.map(({category,lessons})=><section className="training-section" key={category}>
    <h3 tabIndex={-1} data-guide="videos">{category}
      <span>{lessons.length} {lessons.length===1?'video':'videos'}</span>
    </h3>
    {lessons.map(lesson=><TrainingVideo initialOpen={!!lessonNumber} key={lesson.id} lesson={lesson}/>)}
  </section>)
  const resources=[
    ['Reporting & Analytics', ['equipment','Work Order Analytics','GPS Activity & Store Visits','Report generation']],
    ['Manager & Administrator Training', ['Manager tools','Admin controls']],
  ]
  const target=playbook && sections.some(row=>row.module==='Manager tools')?'Manager/Admin':playbook?'Rules To Remember':''
  const article=useRef(null)
  const dialog=useRef(null)
  useEffect(()=>{
    if(dialog.current) dialog.current.showModal()
    else if(target) article.current?.focus()
  },[target])
  if(page) return <dialog className="context-help" ref={dialog} aria-label={'Help for '+label(page)} onClose={close}>
    <header><h2>{label(page)}</h2><Button onClick={()=>dialog.current.close()}>Close Help</Button></header>
    {videos}
    {sections.map(section=><section key={section.title}><h3>{section.title}</h3>
      <Article section={section} close={()=>dialog.current.close()}/></section>)}
  </dialog>
  return <>
    <h1 className="help-page-title">Help &amp; How To <PageHint/></h1>
    <Panel title="Field Planner guide" subtitle={content.notice}
      action={<SearchBox value={search} onChange={setSearch} placeholder="Search the guide…" />}>
      <div ref={library}>
      {!playbook && <div className="filterbar form-fields">
        {!!sections.length && <Select label="Written guides" value="" onChange={jump} options={[
          {label:'Open a guide…',value:''},...sections.map((s,i)=>({label:s.title,value:'article-'+i}))]}/>}
        {!!groups.length && <Select label="Training videos" value="" onChange={jump} options={[
          {label:'Jump to a category…',value:''},...groups.map((g,i)=>({label:g.category,value:'videos-'+i}))]}/>}
      </div>}
      {videos}
      {!playbook && !filter && resources.map(([name,ids])=>{
        const guides=sections.filter(row=>ids.includes(row.module))
        return guides.length>0 && <section key={name}><h3>{name} guides</h3>
          <div className="help-actions">Written guides
            {guides.map(row=><Button key={row.title} onClick={()=>setSearch(row.title)}>{row.title}</Button>)}
          </div></section>
      })}
      {!groups.length && !sections.length && <p role="status">No instructions match your search.</p>}
      {sections.map(section=><details key={section.title+Boolean(filter)} className="help-section"
        open={!!filter || target===section.title || undefined}>
        <summary data-guide="article" ref={target===section.title?article:null}>{section.title}</summary>
        <Article section={section} navigate={navigate}/>
      </details>)}
      </div>
    </Panel>
  </>
}
