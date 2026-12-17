"""Compare decoded speech samples with narration. Run offline with an existing English ASR model."""
import os
import subprocess
import sys
import json
from pathlib import Path
import numpy as np
import imageio_ffmpeg
from faster_whisper import WhisperModel

model = WhisperModel(os.environ['ASR_MODEL'], device='cpu', compute_type='int8',cpu_threads=2)
root = Path(sys.argv[1])
for number in sys.argv[2:]:
    name = 'setup' if number == '01' and not (root/'src/01Video.json').exists() else number
    entry = json.loads((root/f'src/{name}Video.json').read_text())
    audio = subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(),'-loglevel','error',
        '-i',root/'public/training'/f"{entry['id']}.mp4",'-ar','16000','-f','f32le','-'])
    samples = np.frombuffer(audio,'<f4')
    chapters = entry['chapters']
    selected = [chapters[0],chapters[len(chapters)//2],chapters[-1]]
    parts = [samples[round(ch['start']*16000):round((ch['start']+8.5)*16000)] for ch in selected]
    segments,_ = model.transcribe(np.concatenate(parts), language='en',beam_size=2,condition_on_previous_text=False)
    print(number, ' '.join(s.text for s in segments),flush=True)
