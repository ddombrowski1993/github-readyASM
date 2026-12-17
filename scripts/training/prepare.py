"""Parse browser steps without speech synthesis for a disposable rehearsal."""
import os,json
from pathlib import Path
n=os.environ['LESSON']
folder=Path(os.environ['FILM'])
title,description,*lines=(Path(__file__).parent/'courses'/f'{n}.txt').read_text().splitlines()
(folder/'lesson.json').write_text(json.dumps(dict(id=n,title='Field Planner — '+title,description=description)))
steps={}
for line in lines:
    if line.startswith('# '): continue
    key,words,*actions=line.split('|')
    assert key not in steps
    steps[key]=dict(steps=actions)
(folder/'cues.json').write_text(json.dumps(steps))
