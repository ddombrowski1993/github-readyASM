"""Decode delivery copy, compare against source waveform and build a review sheet."""
import json
import os
from pathlib import Path
import subprocess
import sys

import imageio_ffmpeg
import numpy as np
from PIL import Image

work = Path(os.environ['FILM'])
number = os.environ['LESSON']
app = Path(sys.argv[1])
slug = 'setup' if number == '01' and not (app/'src/01Video.json').exists() else number
base = app/'public/training'/slug
metadata = json.loads((app/f'src/{slug}Video.json').read_text())
assert metadata['id'] == slug
ff = [imageio_ffmpeg.get_ffmpeg_exe(), '-loglevel','error','-xerror','-i',base.with_suffix('.mp4')]
pcm = subprocess.check_output(ff+['-ar','22050','-f','s16le','-'])
signal = np.frombuffer(pcm,'<i2').astype(float)/32768
mix = np.fromfile(work/'mix.pcm','<i2').astype(float)/32768
assert abs(len(signal)-len(mix))<2205
cues = json.loads((work/'cues.json').read_text())
captions = base.with_suffix('.vtt').read_text().split('\n\n')[1:]
words = ' '.join(' '.join(c.splitlines()[1:]) for c in captions)
assert words.split()==[w for cue in cues.values() for part in cue['parts'] for w in part['text'].split()]
def seconds(stamp):
    h,m,s=stamp.split(':')
    return int(h)*3600+int(m)*60+float(s)
times = [tuple(map(seconds,c.splitlines()[0].split()[::2][:2])) for c in captions]
scores=[]
for start,end in times:
    a,b=round(start*22050),round(end*22050)
    scores.append(np.corrcoef(signal[a:b],mix[a:b])[0,1])
assert min(scores)>.9 and times[-1][1]<=metadata['duration']
print(number,metadata['duration'],len(times),'captions, min correlation',min(scores),'RMS dB',20*np.log10(np.mean(signal**2)**.5))
# Extract one frame near the end of every demonstration using its actual presentation time.
points=[]
i=0
for key,cue in cues.items():
    count=len(' '.join(p['text'] for p in cue['parts']).split())
    while count:
        count-=len(' '.join(captions[i].splitlines()[1:]).split())
        assert count>=0
        i+=1
    points.append(times[i-1][1]-.45)
sheet=Image.new('RGB',(1200,((len(points)+2)//3)*225))
import av
with av.open(str(base.with_suffix('.mp4'))) as file:
    previous=None
    for frame in file.decode(video=0):
        while points and frame.time>points[0]:
            index=len(cues)-len(points)
            sheet.paste(previous.to_image().resize((400,225)),(index%3*400,index//3*225))
            points.pop(0)
        previous=frame
    if points:
        sheet.paste(previous.to_image().resize((400,225)),((len(cues)-1)%3*400,(len(cues)-1)//3*225))
sheet.save(work/'sheet.jpg',quality=90)
