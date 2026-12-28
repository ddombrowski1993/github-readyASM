import React, {useRef, useState} from 'react'
import {ArrowDown, ArrowUp, ChevronLeft, Eye, Pencil, Plus} from 'lucide-react'
import {post, useResource} from './live'
import {useDraftGuard} from './draftGuard'

const all=form=>form.sections.flatMap(s=>s.questions)
const fixed=q=>['1','2'].includes(q.id)
const formats={choice:'Choice buttons',quantity:'Whole number',text:'Short text'}

// Reordering the walk leaves the submission spreadsheet in its established order.
function place(form,q,section,position) {
  return form.sections.map((s,i)=>{
    const questions=s.questions.filter(item=>item.id!==q.id)
    if(i===section) questions.splice(position??questions.length,0,q)
    return {...s,questions}
  })
}
function dependencyError(sections){
  const seen=new Map()
  for(const q of all({sections})){
    if(q.when){
      const parent=seen.get(q.when[0])
      if(!parent || parent.when || !parent.options?.includes(q.when[1]))
        return 'Question #'+q.id+' needs “'+q.when[1]+'” from #'+q.when[0]+'. Keep the controlling question first and unconditional, or change the follow-up rule.'
    }
    seen.set(q.id,q)
  }
}

function QuestionForm({form,value,section,position,apply,cancel}) {
  const [target,move]=useState(section)
  const [kind,setKind]=useState(value.type)
  const [required,requireAnswer]=useState(value.required!==false)
  const [text,setText]=useState(value.text)
  const [choices,write]=useState((value.options||['Yes','No']).join('\n'))
  const [when,condition]=useState(value.when||null)
  const [problem,explain]=useState('')
  const index=target===section && position>=0?position:undefined
  const prior=all({sections:place(form,value,target,index)})
  const parents=prior.slice(0,prior.indexOf(value)).filter(q=>!q.when && q.type==='choice')
  const parent=parents.find(q=>q.id===when?.[0])
  function submit(e) {
    e.preventDefault()
    if(!text.trim()) return explain('Enter the question first.')
    if(when && !parent) return explain('Select an earlier question for this section, or choose Always.')
    const item={...value,type:kind,text:text.trim(),required,when}
    if(kind==='choice'){
      item.options=choices.split('\n').map(s=>s.trim()).filter(Boolean)
      if(item.options.length<2 || item.options.length>8 || new Set(item.options.map(s=>s.toLowerCase())).size!==item.options.length)
        return explain('Enter two to eight different answers, one on each line.')
      if(item.options.some(s=>s.length>32||/[",]/.test(s)) || item.options.join(',').length>253)
        return explain('Use up to 32 characters per choice, without commas or quotation marks. Shorten the list to fit Excel.')
    } else delete item.options
    const sections=place(form,item,target,index)
    const error=dependencyError(sections)
    if(error) return explain(error)
    apply(item,sections,target)
  }
  return <form className="ts-box ts-form" onSubmit={submit}>
    <h2>{position>=0?'Edit question':'Add question'} · #{value.id}</h2>
    <label>Question text<textarea aria-label="Question text" value={text} onChange={e=>setText(e.target.value)} maxLength={160} rows={3}/></label>
    {fixed(value)?<p>Store number and address stay first and are always required.</p>:<>
      <label>Response format<select aria-label="Response format" value={kind} onChange={e=>setKind(e.target.value)}>
        {Object.entries(formats).map(([id,name])=><option key={id} value={id}>{name}</option>)}
      </select></label>
      {kind==='choice' && <>
        <label>Choices, one per line<textarea aria-label="Choices, one per line" value={choices} rows={4} onChange={e=>write(e.target.value)}/></label>
        <p>Use 2–8 choices. Each button can have up to 32 characters.</p>
      </>}
      <label className="ts-toggle"><input type="checkbox" checked={required} onChange={e=>requireAnswer(e.target.checked)}/>Required answer</label>
      <label>Move to section<select aria-label="Move to section" value={target} onChange={e=>move(Number(e.target.value))}>
        {form.sections.map((s,i)=><option value={i} key={i}>{s.title}</option>)}
      </select></label>
      <label>Show when<select aria-label="Show when" value={when?.[0]||''} onChange={e=>{
        const p=parents.find(q=>q.id===e.target.value)
        condition(p?[p.id,p.options[0]]:null)
      }}>
        <option value="">Always</option>
        {when && !parent && <option disabled value={when[0]}>Choose an earlier question</option>}
        {parents.map(q=><option value={q.id} key={q.id}>#{q.id} · {q.text}</option>)}
      </select></label>
      {parent && <label>Match answer<select aria-label="Match answer" value={when[1]} onChange={e=>condition([parent.id,e.target.value])}>
        {parent.options.map(opt=><option value={opt} key={opt}>{opt}</option>)}
      </select></label>}
    </>}
    {problem && <p role="alert" className="ts-alert">{problem}</p>}
    <div className="ts-actions"><button type="button" className="ts-outline" onClick={cancel}>Cancel</button>
      <button type="submit" className="ts-primary">Apply question</button></div>
  </form>
}

function Edit({base,exit,onExpired,Preview}){
  const [source,setSource]=useState(base)
  const [form,set]=useState(base)
  const [section,go]=useState(0)
  const [question,edit]=useState(null)
  const [preview,show]=useState(null)
  const [issue,fail]=useState('')
  const [success,notify]=useState('')
  const [busy,wait]=useState(false)
  const lock=useRef(false)
  const dirty=form!==source || Boolean(question)
  useDraftGuard(()=>dirty)
  const current=form.sections[section]
  function begin(item) {
    edit(item);notify('');fail('');window.scrollTo(0,0)
  }
  function apply(q,sections,target){
    const added=!form.order.includes(q.id)
    set({...form,sections,order:added?[...form.order,q.id]:form.order,next_id:form.next_id+Number(added)})
    go(target)
    begin(null)
  }
  function remove(q){
    const sections=place(form,q,-1)
    const error=dependencyError(sections)
    if(error){fail(error);window.scrollTo(0,0);return}
    if(!window.confirm('Remove “'+q.text+'” from the next version? Existing inspections will keep this question.')) return
    set({...form,sections,order:form.order.filter(id=>id!==q.id)})
    begin(null)
  }
  function move(q,index){
    const sections=place(form,q,section,index)
    const error=dependencyError(sections)
    if(error){fail(error);window.scrollTo(0,0);return}
    set({...form,sections})
    fail('');notify('')
    requestAnimationFrame(()=>document.querySelector('[data-id="'+q.id+'"]')?.scrollIntoView({block:'center'}))
  }
  const next=all(form), old=all(source)
  const added=next.filter(q=>!source.order.includes(q.id))
  const removed=old.filter(q=>!form.order.includes(q.id))
  const edited=next.filter(q=>source.order.includes(q.id) && !old.includes(q))
  const reordered=form.sections.some((s,i)=>s.questions.filter(q=>source.order.includes(q.id)).map(q=>q.id).join()!==
    source.sections[i].questions.filter(q=>form.order.includes(q.id)).map(q=>q.id).join())
  const changed=added.length+removed.length+edited.length || reordered
  async function submit(isPreview){
    if(lock.current || (!isPreview && !window.confirm('Publish version '+(source.version+1)+' for all new surveys? Drafts and completed surveys will keep their questions.'))) return
    lock.current=true;wait(true);fail('')
    try {
      const result=await post('turnover-template'+(isPreview?'?preview=1':''),form)
      if(isPreview) show(result)
      else {
        setSource(result);set(result)
        notify('Version '+result.version+' published for new surveys.')
      }
    }catch(e){
      if(e.status===401) onExpired()
      else fail(e.message)
    }finally{
      lock.current=false;wait(false);window.scrollTo(0,0)
    }
  }
  if(preview) return <Preview template={preview} exit={()=>{show(null);window.scrollTo(0,0)}}/>
  return <fieldset disabled={busy} className="ts-admin ts-fields">
    <button className="ts-link" onClick={()=>{if(!dirty||window.confirm('Discard unpublished changes?')) exit()}}><ChevronLeft size={18}/>Return to surveys</button>
    <div><span className="ts-kicker">Administration · Published v{source.version}</span>
      <h1>Edit questions</h1><p>Publish changes for new surveys in every workspace. Existing surveys keep their original version. Walking order and spreadsheet order are separate.</p></div>
    {issue && <div className="ts-alert" role="alert">{issue}</div>}
    {success && <div className="ts-success" role="status">{success}</div>}
    {question?<QuestionForm value={question} form={form} section={section}
      position={current.questions.indexOf(question)} apply={apply} cancel={()=>begin(null)}/>:
      <>
        <label>Walkthrough section<select aria-label="Walkthrough section" value={section} onChange={e=>{go(Number(e.target.value));fail('')}}>
          {form.sections.map((s,i)=><option value={i} key={i}>{s.title}</option>)}
        </select></label>
        <div className="ts-between"><strong>{form.order.length} questions total</strong>
          <button disabled={form.order.length>=100} className="ts-outline" onClick={()=>begin({id:String(form.next_id),type:'choice',text:''})}><Plus size={16}/>Add question</button>
        </div>
        <div className="ts-box">{!current.questions.length && <p>No questions in this section.</p>}
          {current.questions.map((q,i)=><section className="ts-question" data-id={q.id} key={q.id}>
            <h3>#{q.id} · {q.text}</h3>
            <p>{q.required===false?'Optional':'Required'} · {q.options?.join(' / ') || formats[q.type] || 'Store information'}</p>
            {q.when && <p>Shown when #{q.when[0]} is {q.when[1]}.</p>}
            <div className="ts-actions"><button className="ts-link" onClick={()=>begin(q)}><Pencil size={15}/>Edit</button>
              {!fixed(q) && <>
                <button className="ts-link ts-remove" onClick={()=>remove(q)}>Remove</button>
                <button className="ts-outline ts-arrow" aria-label="Move up" title="Move up" disabled={i===(section?0:2)} onClick={()=>move(q,i-1)}><ArrowUp size={18}/></button>
                <button className="ts-outline ts-arrow" aria-label="Move down" title="Move down" disabled={i===current.questions.length-1} onClick={()=>move(q,i+1)}><ArrowDown size={18}/></button>
              </>}
            </div>
          </section>)}
        </div>
        {dirty && <div className="ts-box ts-publish">
          <small>{added.length} added · {edited.length} edited · {removed.length} removed{reordered?' · Order changed':''}</small>
          <div className="ts-actions">
            <button className="ts-outline" onClick={()=>submit(true)}><Eye size={16}/>Preview survey</button>
            <button className="ts-primary" disabled={!changed} onClick={()=>submit(false)}>Publish version</button>
          </div>
        </div>}
      </>}
  </fieldset>
}

export default function TemplateEditor({exit,onExpired,Preview}) {
  const {data,error}=useResource('turnover-template',onExpired)
  return <div className="ts-root">{data?<Edit base={data} Preview={Preview} exit={exit} onExpired={onExpired}/>:
    error?<div role="alert">{error} <button className="ts-link" onClick={exit}>Return to surveys</button></div>:<p>Loading questions…</p>}</div>
}
