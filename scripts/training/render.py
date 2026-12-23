"""Edit Chromium screencast timestamps, narration and chapter data onto one clock."""
import bisect
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import imageio_ffmpeg
import numpy as np
from PIL import Image

work = Path(os.environ['FILM'])
app = Path(sys.argv[1]).resolve()
slug = os.getenv('LESSON','setup')
out = app / 'public/training'
out.mkdir(exist_ok=True, parents=True)
raw = json.loads((work/'shot.json').read_text())
cues = json.loads((work/'cues.json').read_text())
assert list(cues) == [item['key'] for item in raw['timeline']]
fps, rate = 24, 22050
frames = raw['frames']
edit, chapters, track = {}, [], []
audio = bytearray()
time = 0


def stamp(t):
    ms = round(1000*t)
    return f'00:{ms//60000:02}:{ms//1000%60:02}.{ms%1000:03}'


def caption(start, part):
    # Split longer lines near a quiet syllable boundary.
    text = part['text']
    samples = np.fromfile(work/part['file'], '<i2')
    words = text.split()
    count = math.ceil(len(text)/71)
    cursor = sample = 0
    for i in range(count):
        end = round(len(words)*(i+1)/count)
        if end == len(words):
            cut = len(samples)
        else:
            expected = int(len(samples)*len(' '.join(words[:end]))/len(text))
            cut = min(range(expected-4900,expected+4900,200),
                      key=lambda j: np.mean(np.abs(samples[j:j+480]))+abs(j-expected)/65)
        lines = textwrap.fill(' '.join(words[cursor:end]), width=40, break_on_hyphens=False)
        track.append(f'{stamp(start+sample/rate)} --> {stamp(start+cut/rate)} position:66% size:66%\n{lines}')
        cursor, sample = end, cut


for shot in raw['timeline']:
    key = shot['key']
    cue = cues[key]
    if not chapters or cue['chapter'] != chapters[-1]['title']:
        chapters.append(dict(title=cue['chapter'], start=round(time/fps, 3)))
    begin, end = shot['start'], shot['end']
    # Cut waiting between steps. Leave a short reading pause on the final live frame.
    first = bisect.bisect_left(frames, begin)
    last = bisect.bisect_left(frames, end)
    lead = .20
    if slug != 'setup' and key != 'intro':
        lead = .75
    elif key in ('sheet','number','rows','dupes','results','active','recipient','multi','capacity','period','dashboard','directory','base','betsave','zoom','rebuild','released','tech','target','next'):
        lead = .86
    duration = max(round((lead-.20)*fps)+round(cue['seconds']*fps), math.ceil((end-begin)*fps/1120))
    if key == 'intro':
        first = 0
    # The compositor stops sending frames while a network request is idle.
    # Remove those holds without dropping any pointer movement or clicks.
    elapsed = [max(0, frames[i]-begin) for i in range(first,last)]
    span = end-begin
    if os.getenv('FIELD_PLANNER_COURSES') and elapsed and key!='intro':
        for i in reversed(range(len(elapsed))):
            elapsed[i] = min(360, elapsed[i]-(elapsed[i-1] if i else 0))
        for i in range(1,len(elapsed)):
            elapsed[i] += elapsed[i-1]
        span = elapsed[-1]+300
        duration = max(round((lead-.20+cue['seconds'])*fps), math.ceil(span*fps/1150))
    speed = min(1.22, (duration-3)*1000/(fps*max(1,span)))
    edit[time] = max(0,first-1)
    for index in range(first,last):
        tick = max(0,round(elapsed[index-first]*fps*speed/1000))
        if index not in raw.get("omit", []):
            edit[time+tick] = index
    # Limit long frame durations for seeking and mobile decoders.
    for offset in range(fps,duration,fps):
        tick = time+offset
        edit.setdefault(tick,edit[max(k for k in edit if k<=tick)])
    start = time/fps+lead
    for part in cue['parts']:
        caption(start, part)
        audio.extend(bytes(round(start*rate)*2-len(audio)))
        audio.extend((work/part['file']).read_bytes())
        start += part['seconds']+.24
    if key == "finishRun":
        # Let the viewer read the saved run number after publication.
        duration += 2*fps
    print(key,stamp(time/fps),duration/fps,flush=True)
    time += duration

audio.extend(bytes(round(time*rate/fps)*2-len(audio)))
(work/'mix.pcm').write_bytes(audio)
(out/f'{slug}.vtt').write_text('WEBVTT\n\n'+'\n\n'.join(track)+'\n')
metadata = dict(id='setup',title='Getting Started with Field Planner — Initial Workspace Setup',
                description='Import stores, add employees and assign a territory in a sample workspace. Check your PMT schedule settings before generating a draft.',
                duration=round(time/fps,3), chapters=chapters)
if slug != 'setup':
    metadata.update(json.loads((work/'lesson.json').read_text()))
(app/f'src/{slug}Video.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n')
marks = [';FFMETADATA1','title='+metadata['title']]
filters = ['pad=1920:1080:0:0:color=0x101b2e','setsar=1']
font = '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
for n,ch in enumerate(chapters):
    start = ch['start']
    end = chapters[n+1]['start'] if n+1<len(chapters) else time/fps
    marks.extend(['[CHAPTER]','TIMEBASE=1/1000',f'START={round(start*1000)}',
                  f'END={round(end*1000)}','title='+ch['title']])
    when = f":enable='gte(t,{start-.001})*lt(t,{end-.001})'"
    filters.extend([f"drawtext=fontfile={font}:text='{n+1:02}   /   {len(chapters):02}':x=42:y=984:fontsize=23:fontcolor=0x68e3b4"+when,
                    f"drawtext=fontfile={font}:text='{ch['title']}':x=42:y=1023:fontsize=28:fontcolor=white"+when])
(work/'marks.txt').write_text('\n'.join(marks)+'\n')
# Chromium can send a stale dashboard frame before the first painted title.
# Pick the first fully painted navy slate, including for the poster.
for index in range(min(30, len(frames))):
    with Image.open(work/f'frames/{index}.jpg') as initial:
        if all(initial.getpixel(xy)[0] < 60 for xy in ((1840, 34), (1640, 900), (1900, 475))):
            edit = {t: max(frame, index) for t, frame in edit.items()}
            break
else:
    raise ValueError("Missing Field Planner opening title")
ticks = sorted(edit)
with (work/'take.txt').open('w') as manifest:
    for tick,after in zip(ticks,ticks[1:]+[time]):
        manifest.write(f"file 'frames/{edit[tick]}.jpg'\noption framerate {fps}\nduration {(after-tick)/fps:.8f}\n")
    manifest.write(f"file 'frames/{edit[ticks[-1]]}.jpg'\noption framerate {fps}\n")
ff = [imageio_ffmpeg.get_ffmpeg_exe(),'-loglevel','error','-y']
subprocess.run(ff+['-f','concat','-safe','0','-i','take.txt','-ar',str(rate),'-f','s16le','-i','mix.pcm',
               '-i','marks.txt','-map_metadata','2','-map_chapters','2','-vf',','.join(filters),
               '-fps_mode','vfr','-c:v','libx264','-threads','3','-preset','medium','-crf','26','-pix_fmt','yuv420p',
               '-force_key_frames','expr:gte(t,n_forced*10)','-c:a','aac','-b:a','72k','-ar','44100',
               '-movflags','+faststart',out/f'{slug}.mp4'],cwd=work,check=True)
subprocess.run(ff+['-i',out/f'{slug}.mp4','-frames:v','1','-vf','scale=960:540','-q:v','2',out/f'{slug}.jpg'],check=True)
