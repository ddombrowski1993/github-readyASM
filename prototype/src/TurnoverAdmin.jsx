import React, {useRef, useState} from 'react'
import {ChevronLeft, Pencil, Plus} from 'lucide-react'
import {post, useResource} from './live'
import {useDraftGuard} from './draftGuard'

const all=form=>form.sections.flatMap(s=>s.questions)

function QuestionForm({value,existing,required,apply,cancel}) {
  const [kind,setKind]=useState(value.type)
  const [text,setText]=useState(value.text)
  const [choices,write]=useState((value.options||['Yes','No']).join('\n'))
  const [problem,explain]=useState('')
  function submit(e) {
    e.preventDefault()
    if(!text.trim()) return explain('Enter the question first.')
    const item={...value,type:kind,text:text.trim()}
    if(kind==='choice'){
      item.options=choices.split('\n').map(s=>s.trim()).filter(Boolean)
      if(item.options.length<2 || item.options.length>8 || new Set(item.options.map(s=>s.toLowerCase())).size!==item.options.length)
        return explain('Enter two to eight different answers, one on each line.')
      if(item.options.some(s=>s.length>32||/[",]/.test(s)) || item.options.join(',').length>253)
        return explain('Use up to 32 characters per choice, without commas or quotation marks. Shorten the list to fit Excel.')
      if(required.some(k=>!item.options.includes(k))) return explain('Keep the choices used by follow-up questions or remove the follow-ups first.')
    } else delete item.options
    apply(item)
  }
  return <form className="ts-box ts-form" onSubmit={submit}>
    <h2>{existing?'Edit question':'Add question'}</h2>
    <label>Question text<textarea aria-label="Question text" value={text} onChange={e=>setText(e.target.value)} maxLength={160} rows={3}/></label>
    {!existing && <label>Response format<select aria-label="Response format" value={kind} onChange={e=>setKind(e.target.value)}>
      <option value="choice">Choice buttons</option><option value="quantity">Whole number</option>
    </select></label>}
    {kind==='choice' && <>
      <label>Choices, one per line<textarea aria-label="Choices, one per line" value={choices} rows={4} onChange={e=>write(e.target.value)}/></label>
      <p>Use 2–8 choices. Each button can have up to 32 characters.</p>
      {required.length>0 && <p>Keep {required.join(', ')} for existing follow-up questions.</p>}
    </>}
    {problem && <p role="alert" className="ts-alert">{problem}</p>}
    <div className="ts-actions"><button type="button" className="ts-outline" onClick={cancel}>Cancel</button>
      <button type="submit" className="ts-primary">Apply question</button></div>
  </form>
}

function Edit({base,exit,onExpired}){
  const [source,setSource]=useState(base)
  const [form,set]=useState(base)
  const [section,go]=useState(0)
  const [question,edit]=useState(null)
  const [issue,fail]=useState('')
  const [success,notify]=useState('')
  const [busy,wait]=useState(false)
  const lock=useRef(false)
  const dirty=form!==source || Boolean(question)
  useDraftGuard(()=>dirty)
  const current=form.sections[section]
  const existing=q=>current.questions.some(item=>item.id===q.id)
  const children=id=>all(form).filter(item=>item.when?.[0]===id)
  function begin(item) {
    edit(item);notify('');fail('');window.scrollTo(0,0)
  }
  function update(q,remove=false){
    const added=!existing(q)
    let items=current.questions
    if(remove){
      const related=children(q.id)
      if(related.length) {
        fail('Remove dependent questions '+related.map(item=>'#'+item.id).join(', ')+' before removing this one.')
        window.scrollTo(0,0)
        return
      }
      if(!window.confirm('Remove “'+q.text+'” from the next version? Existing inspections will keep this question.')) return
      items=items.filter(item=>item.id!==q.id)
    } else items=added?[...items,q]:items.map(item=>item.id===q.id?q:item)
    set({...form,sections:form.sections.map((s,i)=>section===i?{...s,questions:items}:s),
      order:remove?form.order.filter(k=>k!==q.id):added?[...form.order,q.id]:form.order,
      next_id:form.next_id+Number(added)})
    begin(null)
  }
  const next=all(form), old=all(source)
  const added=next.filter(q=>!source.order.includes(q.id))
  const removed=old.filter(q=>!form.order.includes(q.id))
  const edited=next.filter(q=>source.order.includes(q.id) && !old.includes(q))
  const changed=added.length+removed.length+edited.length
  async function publish(){
    if(lock.current || !window.confirm('Publish version '+(source.version+1)+' for all new surveys? Drafts and completed surveys will keep their questions.')) return
    lock.current=true;wait(true);fail('')
    try {
      const result=await post('turnover-template',form)
      setSource(result);set(result)
      notify('Version '+result.version+' published for new surveys.')
    }catch(e){
      if(e.status===401) onExpired()
      else fail(e.message)
    }finally{
      lock.current=false;wait(false);window.scrollTo(0,0)
    }
  }
  return <fieldset disabled={busy} className="ts-admin ts-fields">
    <button className="ts-link" onClick={()=>{if(!dirty||window.confirm('Discard unpublished changes?')) exit()}}><ChevronLeft size={18}/>Return to surveys</button>
    <div><span className="ts-kicker">Administration · Published v{source.version}</span>
      <h1>Edit questions</h1><p>Changes apply to new surveys in every workspace after publication. Existing records keep their original questions.</p></div>
    {issue && <div className="ts-alert" role="alert">{issue}</div>}
    {success && <div className="ts-success" role="status">{success}</div>}
    {question?<QuestionForm value={question} existing={existing(question)}
      required={[...new Set(children(question.id).map(q=>q.when[1]))]} apply={item=>update(item)} cancel={()=>begin(null)}/>:
      <>
        <label>Walkthrough section<select aria-label="Walkthrough section" value={section} onChange={e=>{go(Number(e.target.value));fail('')}}>
          {form.sections.map((s,i)=><option value={i} key={i}>{s.title}</option>)}
        </select></label>
        <div className="ts-between"><strong>{form.order.length} questions total</strong>
          <button disabled={form.order.length>=100} className="ts-outline" onClick={()=>begin({id:String(form.next_id),type:'choice',text:''})}><Plus size={16}/>Add question</button>
        </div>
        <div className="ts-box">{current.questions.length===0 && <p>No questions in this section.</p>}
          {current.questions.map(q=><section className="ts-question" data-id={q.id} key={q.id}>
            <h3>#{q.id} · {q.text}</h3>
            {q.when && <p>Shown when #{q.when[0]} is {q.when[1]}.</p>}
            <p>{q.options?.join(' / ') || (q.type==='quantity'?'Whole number':'Required store identifier')}</p>
            <div className="ts-actions"><button className="ts-link" onClick={()=>begin(q)}><Pencil size={15}/>Edit</button>
              {!['1','2'].includes(q.id) && <button className="ts-link ts-remove" onClick={()=>update(q,true)}>Remove</button>}
            </div>
          </section>)}
        </div>
        {dirty && <div className="ts-box ts-publish">
          <small>{added.length} added · {edited.length} edited · {removed.length} removed</small>
          <button className="ts-primary" disabled={!changed} onClick={publish}>{busy?'Publishing…':'Publish version'}</button>
        </div>}
      </>}
  </fieldset>
}

export default function TemplateEditor({exit,onExpired}) {
  const {data,error}=useResource('turnover-template',onExpired)
  return <div className="ts-root">{data?<Edit base={data} exit={exit} onExpired={onExpired}/>:
    error?<div role="alert">{error} <button className="ts-link" onClick={exit}>Return to surveys</button></div>:<p>Loading questions…</p>}</div>
}
