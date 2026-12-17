"""Synthesize each sentence once. Captions and edit points use actual sample counts."""
import hashlib
import json
import os
from pathlib import Path
import re

import numpy as np
revised = os.getenv('FIELD_PLANNER_COURSES') == '1'
if revised:
    from kokoro_onnx import Kokoro
    import onnxruntime as ort
    import subprocess
    import imageio_ffmpeg
else:
    from piper_tts import PiperVoice, SynthesisConfig

work = Path(os.environ['FILM'])
if revised:
    folder = Path(os.environ['KOKORO_MODELS'])
    settings = ort.SessionOptions()
    settings.intra_op_num_threads = 2
    voice = Kokoro.from_session(ort.InferenceSession(str(folder/'kokoro.onnx'),settings),str(folder/'voices.bin'))
    rate = 22050
else:
    voice = PiperVoice.load(work / 'voice.onnx')
    rate = voice.config.sample_rate
cues = {}
chapter = ''
lesson = os.getenv('LESSON')
source = Path(__file__).with_name('narration.txt')
if lesson:
    source = source.parent / ('courses' if revised else 'lessons') / (lesson+'.txt')
    title, description, *lines = source.read_text().splitlines()
    (work/'lesson.json').write_text(json.dumps(dict(id=lesson,title='Field Planner — '+title,description=description)))
else:
    lines = source.read_text().splitlines()
for line in lines:
    if line.startswith('# '):
        chapter = line[2:]
        continue
    key, script, *steps = line.split('|')
    parts = []
    for sentence in re.split(r'(?<=[.!?]) ', script):
        spoken = sentence.replace('2.0', 'two point oh').replace('4106', 'forty one oh six')
        if revised:
            spoken = spoken.replace('ASM','area service manager').replace('RSM','regional service manager').replace('4101','forty one oh one').replace('4102','forty one oh two').replace('4103','forty one oh three').replace('4104','forty one oh four')
        for acronym in ['PMT', 'BET', 'CSV', 'PDF', 'HTML', 'ASM', 'PTO', 'COCM', 'GPS', 'ID']:
            spoken = spoken.replace(acronym, ' '.join(acronym))
        spoken = spoken.replace('CODO', 'Co-doe').replace('ZIP', 'zip')
        name = hashlib.sha256((('heart-093-' if revised else '')+spoken).encode()).hexdigest()[:16] + '.pcm'
        path = work / name
        if not path.exists():
            if revised:
                raw, hz = voice.create(spoken,voice='af_heart',speed=.93)
                samples = np.frombuffer(subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(),
                    '-loglevel','error','-f','f32le','-ar',str(hz),'-i','-','-ar',str(rate),
                    '-f','f32le','-'],input=raw.astype('<f4').tobytes()),'<f4')
            else:
                samples = np.concatenate([c.audio_float_array for c in voice.synthesize(
                    spoken, SynthesisConfig(length_scale=1.04, noise_scale=.45, noise_w_scale=.5))])
            edges = np.flatnonzero(abs(samples) > .006)
            samples = samples[max(edges[0]-900, 0):edges[-1]+1800]
            gain = min(.93/abs(samples).max(), .105/np.sqrt(np.mean(samples**2)))
            path.write_bytes((samples * gain * 32767).astype('<i2').tobytes())
        parts.append(dict(text=sentence, file=name, seconds=path.stat().st_size/(rate*2)))
    cues[key] = dict(chapter=chapter, steps=steps, parts=parts, seconds=sum(p['seconds']+.24 for p in parts)+.48)
    print(key, round(cues[key]['seconds'], 2), flush=True)
(work / 'cues.json').write_text(json.dumps(cues))
print(sum(c['seconds'] for c in cues.values()))
