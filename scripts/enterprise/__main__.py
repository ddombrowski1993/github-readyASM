"""Isolated operational simulation. No arbitrary URL or server parameters."""
import argparse
import json
from datetime import date
from pathlib import Path

from . import lab, directory, lifecycle, load, recovery


def options(preset):
    config = dict(lifecycle.CONFIG)
    if preset in ("quick","area"):
        config.update(areas=1,regions=1,directors=1,workers=1,transfers=[],months=3 if preset=="quick" else 25)
    elif preset=="region":
        config.update(areas=8,regions=1,directors=1)
    return config


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["init","cycle","load","restore","stages"])
    parser.add_argument("--root",type=Path)
    parser.add_argument("--preset",choices=["quick","area","region","national"],default="quick")
    parser.add_argument("--overrides",type=Path,help="JSON configuration for init or stages")
    parser.add_argument("--sessions",type=int,default=10)
    parser.add_argument("--rounds",type=int,default=6)
    parser.add_argument("--database",default="national")
    parser.add_argument("--destination",default="nationalrestore")
    parser.add_argument("--through",type=int,help="Stop after the specified number of months, including prior months")
    args=parser.parse_args()
    if not __debug__:
        parser.error("Assertions must be enabled")
    lab.isolate()
    if args.action in ("init","stages"):
        if args.root or args.database!="national":
            parser.error("Initialization always creates a fresh lab")
        cfg=options("national" if args.action=="stages" else args.preset)
        if args.overrides:
            delta=json.loads(args.overrides.read_text())
            assert not set(delta)-set(cfg)
            cfg["directory"]={**cfg["directory"],**delta.pop("directory",{})}
            cfg.update(delta)
        d=cfg["directory"]
        assert 1<=cfg["areas"]<=30 and 1<=cfg["directors"]<=cfg["regions"]<=cfg["areas"]
        assert 1<=cfg["workers"]<=6 and 1<=cfg["months"]<=25
        start=date.fromisoformat(cfg["start"])
        if start.day!=1 or start.year!=2027 or (start.month>1 and start.month+cfg["months"]>13):
            parser.error("Use Jan 1, 2027 for the full replay, or a month start within 2027 for a shorter study")
        if start.month>1 and cfg["months"]>1:
            parser.error("The continuous scenario requires Jan 1. Other start months support single-period probes.")
        assert 0<=cfg["completion"]<=1 and 0<=cfg["absences"]<=5
        assert d["size"]+cfg["openings"]<=900 and 0<=cfg["openings"]<=d["size"]
        assert d["pmt"]>=2 and d["calibration"]>=1 and d["bet"]>=d["teams"]*2>0
        if cfg["directory"]!=lifecycle.CONFIG["directory"] and any(
            d[key]!=lifecycle.CONFIG["directory"][key] for key in ("size","calibration","pmt","teams","bet")
        ):
            # The March control and vacancy calendar use specific technician IDs.
            assert cfg["months"]<=2 and not cfg["turnover"] and not cfg["absences"], "Use the setup or load profile"
        if args.action=="stages":
            assert cfg["areas"]==30
        root=lab.start()
        print("Private lab",root,flush=True)
        (root/"config.json").write_text(json.dumps(cfg,indent=2))
        lab.bootstrap(root)
        with lab.api(root) as app:
            admin=lab.login(app,"steward")
            for who,parent in lab.hierarchy(cfg["areas"],cfg["regions"],cfg["directors"]).items():
                print(who,lab.onboard(admin,who,parent),flush=True)
        prior=0
        stages=[(1,1),(6,10),(15,20),(30,38),(30,50)] if args.action=="stages" else [(cfg["areas"],0)]
        for size,count in stages:
            with lab.api(root) as app:
                for i in range(prior,size):
                    load.guard(app.state.engine)
                    print(i+1,directory.seed_area(app,i,files=(i==0),**d),flush=True)
            prior=size
            if count:
                with lab.api(root) as app:
                    data=load.wave(app,size,count,args.rounds)
                    print(json.dumps(data),flush=True)
                    (root/f"stage-{count}.json").write_text(json.dumps(data))
        return
    if not args.root:
        parser.error("Supply --root from init or stages")
    root=args.root.resolve()
    lab.configure(root,args.database)
    if args.action=="restore":
        print(json.dumps(recovery.rehearse(root,args.database,args.destination)))
        return
    cfg=json.loads((root/"config.json").read_text())
    with lab.api(root,args.database) as app:
        if args.action=="load":
            print(json.dumps(load.wave(app,cfg["areas"],args.sessions,args.rounds)))
        else:
            folder=root/"ledger"
            folder.mkdir(exist_ok=True)
            lifecycle.replay(app,root,args.database,folder,cfg,through=args.through)


if __name__=="__main__":
    main()
