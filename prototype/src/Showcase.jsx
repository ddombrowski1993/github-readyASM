import React, {useLayoutEffect, useRef, useState} from 'react'
import {Download, Play, X} from 'lucide-react'
import './Showcase.css'

// Version the entire release together, including the poster and both caption links.
const showcaseFile = name => `/showcase/${name}?v=68e9509031c6`
const movie = showcaseFile('field-planner.mp4')
const captions = showcaseFile('field-planner.vtt')

function ShowcasePlayer({onClose}) {
  const dialog = useRef(null)
  const video = useRef(null)
  const [unavailable, setUnavailable] = useState(false)

  useLayoutEffect(() => {
    dialog.current.showModal()
    // Mount and request playback only in response to the viewer's play action.
    // If a browser requires a second gesture, the native controls remain available.
    video.current.play().catch(() => {})
  }, [])

  return <dialog className="showcase-player" ref={dialog} aria-labelledby="showcase-title" onClose={onClose}>
    <header>
      <strong id="showcase-title">Discover Field Planner</strong>
      <button type="button" aria-label="Close video" onClick={() => dialog.current.close()}><X /></button>
    </header>
    <video ref={video} aria-labelledby="showcase-title" controls playsInline preload="none"
      src={movie} poster={showcaseFile('field-planner.jpg')} onError={() => setUnavailable(true)}>
      <track kind="captions" src={captions} srcLang="en" label="English" default />
    </video>
    {unavailable && <p role="alert">Playback is unavailable. Try the MP4 download or close this video to sign in.</p>}
    <footer>
      <a href={movie} download title="Full HD, 1080p, 37.2 MB"><Download size={16} aria-hidden="true" />Download MP4</a>
      <a href={showcaseFile('field-planner-720p.mp4')} download title="720p, 16.7 MB">Smaller MP4</a>
      <a href={captions} download title="English WebVTT">Captions</a>
    </footer>
  </dialog>
}

export default function Showcase() {
  const [open, setOpen] = useState(false)
  return <>
    <button className="showcase-link" type="button" aria-label="Play Discover Field Planner, 5 minutes 55 seconds"
      aria-haspopup="dialog" onClick={() => setOpen(true)}>
      <span className="showcase-preview">
        <img alt="" src={showcaseFile('preview.webp')} width="422" height="300" />
        <Play aria-hidden="true" size={20} fill="currentColor" />
      </span>
      <span>
        <strong>Discover Field Planner</strong>
        <span>Watch the overview <span aria-hidden="true">·</span> 5:55</span>
      </span>
    </button>
    {open && <ShowcasePlayer onClose={() => setOpen(false)} />}
  </>
}
