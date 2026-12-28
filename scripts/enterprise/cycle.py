"""Durable schedule checks per area. Restore a clean checkpoint after a partial area."""
import json
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context
from pathlib import Path

from . import lab
from .load import resources


def _begin(root, database):
    global engine
    lab.isolate()
    from . import schedules
    engine = lab.create_engine(lab.configure(root,database))


def _schedule(job):
    from .schedules import month
    folder, day, i, completion = job
    name = f"asm{i+1:02}"
    path = folder/f"{day}-{name}.json"
    if path.exists():
        return json.loads(path.read_text())
    if resources()[0] < 1400:
        raise RuntimeError("Available RAM below 1400 MiB")
    marker = path.with_suffix(".pending")
    marker.touch(exist_ok=False)
    with lab.session(engine,name) as db:
        result = month(db,name,day,i,completion)
    marker.write_text(json.dumps(result))
    marker.replace(path)
    return result


def pool(root, database, workers=4):
    return ProcessPoolExecutor(max_workers=workers,mp_context=get_context("spawn"),
                               initializer=_begin,initargs=(root,database))


def operate(executor, folder, day, areas, completion):
    jobs = [(folder,day,i,min(1,max(0,completion+(i%6-2)*.055))) for i in range(areas)]
    return list(executor.map(_schedule,jobs))
