"""Inputs to each month. All mutation calls use app workflows in the private lab."""
from datetime import date, timedelta
from collections import Counter

from sqlalchemy import text

from . import directory, lab


def name(i):
    return f"asm{i+1:02}"


def growth(i, cfg):
    opts = cfg["directory"]
    people, labels, base = directory.roster(i, **opts)
    extra = cfg["openings"]
    result = []
    for k in range(extra):
        origin = base[k*len(base)//extra]
        n = str(10000+((i*900+len(base)+k)*7919+opts["seed"])%90000)
        r = dict(origin,store_number=n,store_name="Copper Trail "+n,address=n+" Fictional Spur",
                 latitude=round(origin["latitude"]+.001,6))
        if cfg["turnover"] and i == 0 and origin["assigned_pmt"]==people[1]["full_name"]:
            r["assigned_pmt"]="Riley North"
        if cfg["turnover"] and cfg["areas"]>=4 and i == 2 and origin["assigned_calibration"] == people[opts["pmt"]]["full_name"]:
            r["assigned_calibration"]="Alex Lake"
        result.append(r)
    return result


def inventory(cfg, day, moves):
    expected = {}
    for i in range(cfg["areas"]):
        people, _, rows = directory.roster(i,**cfg["directory"])
        if day.year >= 2028:
            rows.extend(growth(i,cfg))
        for j,row in enumerate(rows):
            if i==4 and ((j==0 and cfg.get("temporary_closure", True)
                          and date(2027,5,1)<=day<date(2027,8,1)) or
                         (j==1 and cfg.get("permanent_closure", True) and day>=date(2028,4,1))):
                continue
            p,b,c = row["assigned_pmt"],row["brand_team"],row["assigned_calibration"]
            if cfg["turnover"] and i==0 and day>=date(2027,3,1) and p==people[1]["full_name"]:
                p = "Riley North"
            if cfg["turnover"] and cfg["areas"]>=4 and i==2 and day>=date(2027,12,1) and c==people[cfg["directory"]["pmt"]]["full_name"]:
                c = "Alex Lake"
            key = row["store_number"]
            assert key not in expected
            expected[key] = [name(i),p,b,c]
    for move in moves:
        for key in move["numbers"]:
            assert expected[key][0]==move["from"]
            expected[key]=[move["to"],None,None,None]
    return expected


def audit(engine,cfg,day,moves):
    wanted = inventory(cfg,day,moves)
    actual, workers, completed, scheduled = {}, {}, Counter(), Counter()
    off = 0
    with engine.connect() as db:
        for i in range(cfg["areas"]):
            owner = name(i)
            db.exec_driver_sql(f"set local search_path to fp_{owner}")
            for number,p,b,c in db.exec_driver_sql("""select s.store_number,p.full_name,t.team_name,c.full_name
                    from stores s left join employees p on p.id=s.assigned_pmt_employee_id
                    left join teams t on t.id=s.assigned_brand_team_id
                    left join employees c on c.id=s.assigned_calibration_employee_id where s.active"""):
                assert number not in actual, ("duplicate store",number)
                actual[number]=[owner,p,b,c]
            for number,role in db.exec_driver_sql("select employee_number,role from employees where active"):
                assert number and number not in workers,number
                workers[number]=role
            off += db.exec_driver_sql("select count(*) from calloff_pto").scalar()
            for kind,planned,done in db.execute(text("""select work_type,count(*),
                count(*) filter(where i.status='Completed') from schedule_items i
                join schedules s on s.id=i.schedule_id left join pmt_schedule_runs r on r.id=i.pmt_schedule_run_id
                where s.status='Published' and (r.id is null or r.status='Published')
                and i.schedule_date>=:a and i.schedule_date<:a + interval '1 month' group by work_type"""),dict(a=day)):
                scheduled[kind]+=planned
                completed[kind]+=done
    assert wanted==actual, [(k,wanted.get(k),actual.get(k)) for k in wanted.keys()|actual.keys()
                            if wanted.get(k)!=actual.get(k)][:5]
    return dict(stores=len(wanted),people=len(workers),staff=dict(Counter(workers.values())),
                coverage=[sum(bool(r[i]) for r in actual.values()) for i in (1,2,3)],
                attendance=off,planned=dict(scheduled),done=dict(completed))


def staffing(engine,day,cfg):
    from src import react_employees as staff, react_territories
    from src.models import Employee
    if not cfg["turnover"] or cfg["areas"]<4:
        return {}
    def eligible(db,role):
        return db.query(Employee).filter_by(role=role).order_by(Employee.id).first()
    def change(db,who,active,message):
        staff.change_employee_status(db,who.id,dict(active=active,version=who.updated_at.isoformat(),
                                     reason=message),"asm04")
    with lab.session(engine,"asm04") as db:
        person = eligible(db,"Brand Enhancement")
        if day in (date(2027,4,1),date(2028,3,1)):
            change(db,person,False,"Extended leave" if day.year==2027 else "Resignation")
            return dict(inactive=person.employee_number)
        if day==date(2027,5,1):
            change(db,person,True,"Return")
            return dict(returned=person.employee_number)
        if day==date(2028,6,1):
            team = db.query(Employee).filter_by(role="Brand Enhancement",active=True).order_by(Employee.id).first().team_id
            hire=staff.save_profile(db,None,dict(first_name="Sam",last_name="North",employee_number="NEW-B",
                               role="Brand Enhancement",hire_date=str(day)),"asm04")
            catalog=staff.list_teams(db)
            row=next(r for r in catalog["rows"] if r["id"]==team)
            assert len(row["members"])==1
            saved=dict(team_name=row["team_name"],team_type=row["team_type"],members=row["members"]+[hire["id"]],
                       version=row["updated_at"].isoformat(),roster_version=catalog["roster_version"])
            staff.save_team(db,team,saved,"asm04")
            db.flush()
            assert [p.id for p in db.query(Employee).filter_by(team_id=team,active=True).order_by(Employee.id)]==saved["members"]
            return dict(hired="NEW-B",team=team)
    if day==date(2027,12,1):
        with lab.session(engine,"asm03") as db:
            person = eligible(db,"Calibration")
            hire = staff.save_profile(db,None,dict(first_name="Alex",last_name="Lake",employee_number="NEW-C",
                role="Calibration",home_latitude=str(person.home_latitude),home_longitude=str(person.home_longitude),
                hire_date=str(day)),"asm03")
            args = dict(layer="calibration",source=person.id,target=hire["id"],action="transfer")
            review = react_territories.technician_replacement(db,args,"asm03")
            result = react_territories.technician_replacement(db,dict(args,signature=review["signature"],
                                                        apply=True,confirm=True),"asm03")
            assert result["updated"]==len(review["rows"])
            return dict(hired="NEW-C",retired=person.employee_number,coverage=result["updated"])
    return {}


def attendance(engine,day,cfg):
    from src import react_attendance
    events=[]
    for i in range(cfg["areas"]):
        with lab.session(engine,name(i)) as db:
            for k in range(cfg["absences"]):
                uid=3+(day.month+i+k*3)%22
                if not db.scalar(text("select active from employees where id=:id"),dict(id=uid)):
                    uid=db.scalar(text("select id from employees where active order by id desc limit 1"))
                start=day+timedelta(days=(day.month*7+i*5+k*9)%23)
                if start.weekday()>4:
                    start+=timedelta(days=7-start.weekday())
                kind="Call Off" if (i+day.month+k)%3 else "PTO"
                end=start+timedelta(days=(i%5 if kind=="PTO" else i%2))
                entry=dict(employee_id=uid,event_type=kind,event_date=str(start),end_date=str(end),status="Approved")
                previous = db.scalar(text("""select count(*) from calloff_pto
                    where employee_id=:employee_id and event_type=:event_type and event_date=:event_date
                      and end_date=:end_date and status=:status"""),entry)
                assert previous in (0,1)
                if not previous:
                    react_attendance.save(db,entry,name(i))
                events.append(dict(entry,area=i))
    return events


def closures(engine,day,cfg):
    from src import react_stores,asm_ownership
    from src.models import Store
    actions = {date(2027,5,1):(1,False),date(2027,8,1):(1,True),date(2028,4,1):(2,False)}
    if cfg["areas"]<5 or day not in actions:
        return {}
    identifier, active = actions[day]
    if not cfg.get("temporary_closure" if identifier == 1 else "permanent_closure", True):
        return {}
    with lab.session(engine,"asm05") as db:
        prior=asm_ownership.inspect_group(db,True)
        s=db.get(Store,identifier)
        react_stores.save(db,dict(active=active,version=s.updated_at.isoformat()),"asm05",identifier)
        asm_ownership.ensure_inventory(db,prior)
        return dict(number=s.store_number,active=active)


def move(clients,ids,day,cfg,moves):
    if cfg["areas"]<2 or day.month not in cfg["transfers"]:
        return {}
    i = (day.month+day.year-2027)%cfg["areas"]
    j = (i+min(12,cfg["areas"]-1))%cfg["areas"]
    src,dst=name(i),name(j)
    def apply(user,operation,**extra):
        url=f"/api/workspaces/{ids[user]}/stores/territory"
        body=dict(action="handoff",operation=operation,**extra)
        review=lab.checked(clients[user].post(url,json=body))
        return lab.checked(clients[user].post(url,json=dict(body,review=review["review"],confirm=True)))
    n=1 if day.year==2027 else 3
    rows=directory.roster(i,**cfg["directory"])[2]
    released = {key for prior in moves if prior["from"]==src for key in prior["numbers"]}
    chosen=[r["store_number"] for r in rows if r["store_number"] not in released][-n:]
    assert len(chosen)==n
    request=apply(dst,"request",numbers=chosen,owner=ids[src])
    op={2:"reject",5:"cancel"}.get(day.month,"approve")
    result=apply(dst if op=="cancel" else src,op,batch=request["batch"])
    return {"from":src,"to":dst,"numbers":chosen,"state":result["state"]}


def leadership(clients,ids,day,cfg):
    if cfg["areas"]!=30 or cfg["regions"]!=4 or cfg["directors"]!=3:
        return {}
    admin=clients["steward"]
    changes=[]
    def assign(who,role,parent):
        lab.access(admin,ids[who],role,ids[parent])
        changes.append([who,role,parent])
    def status(who,active):
        old=clients[who] if not active else None
        lab.checked(admin.post(f"/api/admin/accounts/{ids[who]}",json=dict(action="status",active=active,confirmation="DISABLE")))
        if old:
            assert old.get("/api/session").status_code==401
            del clients[who]
        changes.append([who,active])
    if day==date(2027,4,1):
        path=f"/api/workspaces/{ids['asm08']}/dashboard"
        old,new=clients["rsm01"],clients["rsm02"]
        assert old.get(path).is_success and new.get(path).status_code==403
        assign("asm08","User","rsm02")
        assert old.get(path).status_code==403 and new.get(path).is_success
    if day==date(2027,6,1):
        assign("asm08","User","rsm01")
    if day==date(2027,10,1):
        assign("rsm03","Manager","dir02")
    if day==date(2028,1,1):
        ids["rsm05"]=lab.onboard(admin,"rsm05","dir01")
        for area in ("asm07","asm08","asm09"):
            assign(area,"User","rsm05")
    if day==date(2028,2,1):
        # Promotion does not move inventory out of a personal workspace.
        prior=clients["asm06"]
        assign("asm06","Manager","dir01")
        assign("asm05","User","asm06")
        assert prior.get(f"/api/workspaces/{ids['asm05']}/dashboard").is_success
    if day==date(2028,5,1):
        assign("rsm04","Manager","vp01")
        assign("rsm05","Manager","rsm04")
        status("dir03",False)
    if day==date(2028,9,1):
        status("dir03",True)
        assign("rsm05","Manager","dir03")
    return changes
