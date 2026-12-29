import React, {useRef, useState} from 'react'
import {ChevronDown, Play} from 'lucide-react'
import './training.css'

function clock(seconds) {
  const whole = Math.floor(seconds)
  return Math.floor(whole / 60) + ':' + String(whole % 60).padStart(2, '0')
}

export default function TrainingVideo({lesson,initialOpen=false}) {
  const [open, setOpen] = useState(initialOpen)
  const player = useRef(null)
  const base = '/training/' + lesson.id
  function jump(seconds) {
    const video = player.current
    video.currentTime = seconds
    video.scrollIntoView({block:'nearest'})
    video.focus({preventScroll:true})
  }
  return <details open={open} className="training" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>
      <span className="training-play"><Play size={18} fill="currentColor" aria-hidden="true"/></span>
      <span>
        <strong>{lesson.title.replace(/^Field Planner — /, '')}</strong>
        <span className="training-meta">Video {lesson.number} · {clock(lesson.duration)} · {lesson.level}</span>
      </span>
      <ChevronDown className="training-chevron" aria-hidden="true" size={21}/>
    </summary>
    {open && <div className="training-body">
      <p>{lesson.description}</p>
      {lesson.number==='47' && <p><strong>Updated location</strong> · Forms &amp; Assessments → My Forms → New Site Turnover Survey</p>}
      <video ref={player} aria-label={lesson.title} controls playsInline preload="none"
        poster={base+'.jpg'} src={base+'.mp4'}>
        <track kind="captions" src={base+'.vtt'} srcLang="en" label="English"/>
        <a href={base+'.mp4'}>Open training video</a>
      </video>
      <div className="training-tools">
        <label>Playback speed <select defaultValue="1" onChange={event => {
          player.current.playbackRate = Number(event.target.value)
        }}>
          {[0.5,0.75,1,1.25,1.5,2].map(rate=><option key={rate} value={rate}>{rate}×</option>)}
        </select></label>
        <span>Jump to a chapter, then press Play if paused.</span>
      </div>
      <ol aria-label="Video chapters">
        {lesson.chapters.map(({title,start})=><li key={start}>
          <button type="button" onClick={()=>jump(start)}>
            <b>{clock(start)}</b>{title}
          </button>
        </li>)}
      </ol>
    </div>}
  </details>
}
