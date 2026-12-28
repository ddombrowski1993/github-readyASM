"""Operational schedule replay. Each workflow has its own transaction and undo scope."""
import re
from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date, timedelta
from email import message_from_bytes, policy
from functools import partial
from io import BytesIO
from time import perf_counter

from openpyxl import load_workbook
from sqlalchemy import select, text

from src import (bet_services, pmt_carryover as carry, react_brand_schedule as bet,
                 react_calibration_schedule as cal, react_employees, react_pmt_manage as manage,
                 react_pmt_planning as plan, react_territories, schedule_email, scheduler)
from src.models import Employee, Store, Team, Schedule, ScheduleItem, PMTScheduleRun
from src.pmt_schedule_reader import read_query
from src.react_workflows import workspace_session
from src.schedule_views import report_bytes


def _publish(workspace, model, args, actor, expected, stats):
    """Check eligibility, capacity and saved keys independently of the generated route."""
    started = perf_counter()
    pmt = model is plan
    service = "pmt" if pmt else "bet" if model is bet else "calibration"
    with workspace() as db:
        preview = plan.draft_preview(db, args, review=True) if pmt else model.prepare(db, args)
    assert not preview.get("blocked") and not preview.get("conflicts"), preview.get("blocked")
    rows = preview["draft" if pmt else "rows"]
    backlog = preview.get("unscheduled", [])
    owner = args.get("employee", args.get("team"))
    released = [(r.get("employee_id", owner), r["store_id"]) for r in rows + backlog]
    assert set(released) == expected and len(released) == len(expected), (service, len(released), len(expected))
    dates = Counter()
    keys = set()
    for row in rows:
        day = date.fromisoformat(str(row["schedule_date"])[:10])
        person = row.get("employee_id", owner)
        dates[person, day.strftime("%Y-%m") if pmt else day] += 1
        if not pmt:
            assert day.strftime("%A") in args["weekdays"]
            assert args["start"] <= day.isoformat() <= args["end"]
        keys.add((person, row["store_id"], day, row["sequence_number"]))
    assert max(dates.values()) <= (args["default_target"] if pmt else args["capacity"])
    save = dict(args, signature=preview["signature"], confirm=True)
    with workspace() as db:
        result = plan.draft_preview(db, save, actor=actor) if pmt else model.prepare(db, save, actor=actor)
    stats[service+"_seconds"] += round(perf_counter() - started, 4)
    run = result["run_id" if pmt else "id"]
    with workspace() as db:
        column = ScheduleItem.pmt_schedule_run_id if pmt else ScheduleItem.schedule_id
        person = ScheduleItem.team_id if model is bet else ScheduleItem.employee_id
        saved = db.execute(select(person, ScheduleItem.store_id, ScheduleItem.schedule_date,
                                  ScheduleItem.sequence_number).where(column == run)).all()
        assert keys == set(saved) and len(keys) == len(saved) == result["created"]
        if pmt:
            actual = db.execute(text("""select employee_id,store_id from pmt_schedule_backlog
                where pmt_schedule_run_id=:run and status='Not Scheduled'"""), {"run":run}).all()
            assert sorted(actual) == sorted((r["employee_id"], r["store_id"]) for r in backlog)
    stats[service+"_published"] += 1
    stats[service+"_scheduled"] += len(saved)
    stats[service+"_unscheduled"] += len(backlog)
    return run


def _share(workspace, service, run, stats, *, maps=False):
    """Read back exported store identities and MIME route order against raw saved stops."""
    with workspace() as db:
        catalog, rows, waiting = schedule_email.source(db, service, run, None)
        query = partial(read_query, session=db)
        if service == "PMT":
            frame = manage.plan_export(db, run)
        elif service == "BET":
            frame = bet.published_items(query, run)
        else:
            frame = cal.published_items(db, run)
        column = ScheduleItem.pmt_schedule_run_id if service == "PMT" else ScheduleItem.schedule_id
        saved = list(db.scalars(select(ScheduleItem).where(column == run)))
        stores = {s.id:s for s in db.execute(text("select id,store_number,address from stores"))}
        source = {i.store_id:(str(i.team_id if service=="BET" else i.employee_id), i.schedule_date,
                              i.sequence_number, stores[i.store_id].store_number, stores[i.store_id].address)
                  for i in saved}
        # The Manage Plan workbook lists the active route. The saved-run
        # correspondence intentionally includes completed stops as well.
        exported = [stores[i.store_id].store_number for i in saved
                    if service != "PMT" or i.status != "Completed"]
    assert len(saved) == len(source) == len(rows)
    assert list(catalog["people"].values()) == sorted(catalog["people"].values(), key=str.casefold)
    for row in rows:
        person, day, stop, store, address = source[row["store_id"]]
        assert (person, stop, store, address or "") == (row["person"], row["stop"], row["store"], row["address"])
        assert row["month"] == str(day)[:7] and (not row["day"] or row["day"] == str(day))
    for fmt in ("xlsx", "pdf"):
        payload = report_bytes(frame, fmt, service+" assignments")
        if fmt == "xlsx":
            wb = load_workbook(BytesIO(payload), read_only=True)
            data = wb.active.values
            position = next(data).index("store_number")
            assert sorted(str(row[position]) for row in data) == sorted(exported)
            wb.close()
        else:
            assert payload.startswith(b"%PDF-") and b"%%EOF" in payload[-40:]
        stats[fmt] += 1
    fields = ["name","scheduled","released","remaining","stop","store","address","city","month","date","totals"]
    choices = [dict(fields=fields)]
    if maps:
        first = rows[0]
        choices.append(dict(fields=fields, people=[first["person"]], months=[first["month"]], maps="attached"))
    for args in choices:
        bundle = schedule_email.compose(service, run, catalog, rows, waiting, args)
        mime = message_from_bytes(schedule_email.output(bundle, "eml", False), policy=policy.default)
        assert mime["X-Unsent"] == "1" and mime["To"] is None and mime.get_body(("html",))
        body = mime.get_body(("plain",)).get_content()
        order = list(catalog["people"])
        selected = [r for r in source.values() if r[0] in args.get("people", order)
                    and str(r[1])[:7] in args.get("months", catalog["months"])]
        dates = 7 if service == "PMT" else 10
        expected = sorted(selected, key=lambda r:(order.index(r[0]), str(r[1])[:dates], r[2]))
        assert re.findall(r"Stop \d+ · Store (\d+)", body) == [r[3] for r in expected]
        if service == "PMT" and not args.get("months"):
            assert f"{len(source)+len(waiting)} released" in body
        if args.get("maps"):
            attachments = list(mime.iter_attachments())
            assert attachments and all(part.get_payload(decode=True).startswith(b"\x89PNG") for part in attachments)
            stats["png"] += len(attachments)
        stats["eml"] += 1


def _replace(workspace, actor, start, person, stats):
    """Transfer the territory first, then separately review and rebuild the affected visits."""
    with workspace() as db:
        run = db.scalar(text("""select id from pmt_schedule_runs where cycle_start=:day and status='Published'
            order by id limit 1"""), dict(day=start.replace(month=1)))
        before = manage.route(db, run)
        next_id = react_employees.save_profile(db, None, dict(first_name="Riley", last_name="North", role="PMT",
            employee_number="REPL-0101", hire_date=start.isoformat(), monthly_pmt_store_target="8"), actor)["id"]
        db.commit()
    with workspace() as db:
        change = dict(layer="pmt", source=person, target=next_id, action="transfer")
        review = react_territories.technician_replacement(db, change, actor)
        result = react_territories.technician_replacement(db, dict(change, confirm=True, apply=True,
                                                        signature=review["signature"]), actor)
        assert result["updated"] == len(review["rows"])
        db.commit()
    def identity(route):
        return {row["schedule_item_id"]:(row["store_number"], row["employee_id"], row["schedule_date"],
                                         row["sequence_number"], row["status"]) for row in route["rows"]}
    old = identity(before)
    changing = {k for k,r in old.items() if r[1]==person and r[2]>=str(start)}
    with workspace() as db:
        route = manage.route(db, run)
        assert identity(route) == old
        args = dict(employee=next_id, start=str(start)[:7], capacity=8, version=route["version"], reason="Resignation")
        preview = manage.rebuild(db, run, args, actor, save=False)
        assert not preview["conflicts"] and not preview["overflow"], preview["conflicts"]
        assert {r["store"] for r in preview["rows"]} == {old[k][0] for k in changing}
        manage.rebuild(db, run, dict(args, signature=preview["signature"], confirm=True), actor, save=True)
    with workspace() as db:
        after = identity(manage.route(db, run))
        assert after.keys() == old.keys()
        for k, row in after.items():
            if k in changing:
                assert row[:2] == (old[k][0], next_id)
            else:
                assert row == old[k]
        assert db.scalar(text("select count(*) from pmt_schedule_runs where status='Snapshot'"))
    stats.update(pmt_from=person, pmt_to=next_id, pmt_transferred=result["updated"], pmt_repaired=len(changing))
    stats["revisions"] += 1
    _share(workspace, "PMT", run, stats, maps=True)


def _delay(workspace, actor, service, start, stats):
    with workspace() as db:
        row = db.execute(text("""select schedule_id,id,schedule_date from schedule_items where work_type=:service
            and schedule_date>=:day and status='Scheduled' order by schedule_date,id limit 1"""),
            dict(service=service,day=start)).first()
        if not row:
            return
        run, item, day = row
        args = dict(affected=str(day),resume=str(day+timedelta(days=3)),ids=[item],capacity=1,
                    weekdays=list(bet.DAYS[:5]),reason="Snow Delay" if service==bet.GROUP else "Call Off")
        if service == bet.GROUP:
            preview = bet.adjust_published_run(db, run, dict(args, preview=True), actor)
        else:
            preview = cal.push_published(db, run, args, actor, preview=True)
        # As in the API, preview is rolled back when this workspace session closes.
    with workspace() as db:
        apply = bet.adjust_published_run if service == bet.GROUP else cal.push_published
        apply(db, run, dict(args, review=preview["review"]), actor)
        db.commit()
    with workspace() as db:
        assert db.get(ScheduleItem, item).schedule_date > day
    stats["revisions"] += 1
    stats["delays"] += 1
    _share(workspace, "BET" if service == bet.GROUP else "Calibration", run, stats)


def _rollover(workspace, actor, start, stats):
    """The cancelled-WO importer is distinct from a schedule's unverified backlog."""
    end = start - timedelta(days=1)
    first = end.replace(day=1, month=7 if end.month == 12 else 1)
    with workspace() as db:
        numbers = db.scalars(text("""select s.store_number from schedule_items i join stores s on s.id=i.store_id
            join pmt_schedule_runs r on r.id=i.pmt_schedule_run_id where r.status='Published'
            and i.schedule_date between :a and :b and i.status='Scheduled' and s.active
            and s.assigned_pmt_employee_id is not null order by i.id limit 2"""), dict(a=first,b=end)).all()
        if len(numbers)!=2:
            return
        rows = [f"Cancelled,PM,{n},SIM-{first}-{n}" for n in numbers]
        payload = ("State,Work type,Store number,Number\n"+"\n".join(rows+[rows[0]])+"\n").encode()
        preview = carry.parse_cancelled_import("cancellations.csv", payload)
        assert len(carry.import_review(db, preview)) == 2 and preview.duplicates == 1
        old = len(carry.carryover_records(db))
        batch, fresh = carry.save_cancelled_import(db, preview, first, end, actor, today=start)
        assert fresh and carry.save_cancelled_import(db, preview, first, end, actor, today=start) == (batch,False)
        assert len(carry.carryover_records(db)) == old+2
        for item in carry.carryover_records(db):
            if item.import_id == batch:
                keep = item.store_number == numbers[0]
                carry.review_carryover(db, item.id, carry.OPEN if keep else carry.EXCLUDED, keep,
                    "Manager verified cancelled work" if keep else "Incorrect source status", actor)
        db.commit()
    with workspace() as db:
        priority = [r.store_number for r in carry.carryover_records(db,open_only=True,before=start)
                    if r.import_id == batch and r.routing_priority]
        assert priority == numbers[:1]
    stats["carryover_open"] += 1
    stats["carryover_excluded"] += 1


def month(session, actor, start, area, completion_rate=.8, *, turnover=True):
    engine = session.get_bind()
    schema = session.scalar(text("select current_schema()"))
    if (not __debug__ or engine.url.get_backend_name() != "postgresql" or engine.url.host
            or not re.fullmatch(r"/tmp/field-planner-react-test\.[\w.-]+", engine.url.query.get("host",""))
            or schema != f"fp_asm{area+1:02}" or session.scalar(text("select inet_server_addr()"))
            or session.scalar(text("select metadata_value from public.app_metadata where metadata_key='database_instance_id'"))
            != "national-test"):
        raise RuntimeError("Requires disposable national simulation")
    workspace = partial(workspace_session, engine, schema)
    stats = Counter()
    end = start.replace(day=monthrange(start.year,start.month)[1])
    if area==0 and start.month in (1,7):
        _rollover(workspace, actor, start, stats)
    if start.year == 2029:
        return dict(stats)
    if start.month in (1,7) or (area == 0 and start == date(2027,3,1)):
        with workspace() as db:
            assignments = db.execute(text("""select s.id, e.id from stores s join employees e
                on e.id=s.assigned_pmt_employee_id where e.active and s.active
                and coalesce(service_type,'Standard')='Standard' order by e.id,s.id""")).all()
        roster = defaultdict(list)
        for store, person in assignments:
            roster[person].append(store)
        control = area == 0 and start.year==2027 and start.month in (1,3)
        chosen = next((p for p in roster if len(roster[p])==38), None)
        if control and chosen and len(roster)>1:
            if start.month==1:
                del roster[chosen]
            else:
                outgoing = next(p for p in roster if p!=chosen)
                if turnover:
                    _replace(workspace, actor, start, outgoing, stats)
                roster = {chosen:roster[chosen][:10]}
        elif start.month==3:
            return _close(workspace,actor,start,end,area,completion_rate,stats)
        techs = [dict(id=p,stores=ids) for p,ids in roster.items()]
        target = 7 if area%4==1 else 8
        last = start if start.month==3 else start.replace(month=start.month+5)
        full = not control and max(map(len,roster.values()))<=target*6
        args = dict(technicians=techs, start=str(start)[:7], end=str(last)[:7], default_target=target,
                    mode=plan.MODES[3] if area % 3==0 else plan.MODES[0], daily_limit=2,
                    publication="new-cycle" if full else "add-missing", direction="North to South",
                    name=f"Field maintenance {start:%Y-%m}")
        expected = {(p,s) for p,ids in roster.items() for s in ids}
        run = _publish(workspace, plan, args, actor, expected, stats)
        if area==0 and start.month!=3:
            _share(workspace, "PMT",run,stats,maps=start.month==1)
        if start.month==3:
            _march(workspace,actor,run,stats)
    if start.month==1:
        _annual(workspace,actor,start,area,stats)
    if area == 0 and start.month==2:
        for service in (bet.GROUP, cal.GROUP):
            _delay(workspace,actor,service,start,stats)
    return _close(workspace,actor,start,end,area,completion_rate,stats)


def _annual(workspace,actor,start,area,stats):
    with workspace() as db:
        stores = db.execute(text("""select s.id, t.id as crew, e.id as worker from stores s
            left join teams t on t.id=s.assigned_brand_team_id and t.active
            left join employees e on e.id=s.assigned_calibration_employee_id and e.active
            where s.active and coalesce(service_type,'Standard')='Standard' order by s.id""")).all()
        seen = set(db.scalars(text("""select store_id from schedule_items
            where work_type='Brand Enhancement' and status in ('Scheduled','Completed')""")))
    for model in (bet,cal):
        pools = defaultdict(set)
        for store, crew, worker in stores:
            if model is bet and store in seen:
                continue
            owner = crew if model is bet else worker
            if owner:
                pools[owner].add((owner,store))
        for idx,(person,expected) in enumerate(pools.items()):
            args = dict(start=str(start),end=str(date(start.year,12,31)),capacity=1,
                        weekdays=["Monday","Tuesday","Thursday"],name=f"{model.GROUP} {start.year} {person}")
            if model is bet:
                # Both manual and automatic planning exclude all previously
                # scheduled/completed BET stores. Allocate one two-year wave.
                if start.year == 2027:
                    expected = set(sorted(expected)[::2])
                    args["manual"] = sorted(store for _,store in expected)
                args["weekdays"] = ["Monday","Thursday"]
                args.update(team=person,direction="start north")
            else:
                args.update(employee=person,direction="closest to start",basis="Technician Home Address")
            capacity = 46 * len(args["weekdays"])
            args["capacity"] = (len(expected)+capacity-1)//capacity
            run = _publish(workspace,model,args,actor,expected,stats)
            if area==0 and idx==0:
                _share(workspace,"BET" if model is bet else "Calibration",run,stats,maps=True)


def _march(workspace,actor,run,stats):
    with workspace() as db:
        route = manage.route(db,run)
        rows = route["rows"]
        assert len(rows)==8 and stats["pmt_unscheduled"]==2
        args = dict(version=route["version"],edits=[dict(id=r["schedule_item_id"],
                    completed_on=r["schedule_date"],note="Service documented") for r in rows[:6]])
        review = manage.change(db,run,args,actor,save=False)
        manage.change(db,run,dict(args,signature=review["signature"],confirm=True),actor,save=True)
    with workspace() as db:
        route = manage.route(db,run)
        assert route["counts"]["breakdown"] == {"completed":6,"scheduled":2}
    stats["pmt_completed"] += 6
    stats["march_control"] += 1
    _share(workspace,"PMT",run,stats,maps=True)


def _close(workspace,actor,start,end,area,rate,stats):
    with workspace() as db:
        control_run = db.scalar(text("""select id from pmt_schedule_runs
            where cycle_start=:day and status='Published'"""), dict(day=start)) if stats["march_control"] else None
        visits = db.scalars(select(ScheduleItem).join(Schedule,Schedule.id==ScheduleItem.schedule_id)
            .join(Store,Store.id==ScheduleItem.store_id)
            .outerjoin(Employee,Employee.id==ScheduleItem.employee_id)
            .outerjoin(Team,Team.id==ScheduleItem.team_id)
            .outerjoin(PMTScheduleRun,PMTScheduleRun.id==ScheduleItem.pmt_schedule_run_id).where(
            ScheduleItem.schedule_date.between(start,end), ScheduleItem.status.in_(["Scheduled","Needs Rescheduled"]),
            Schedule.status=="Published",Store.active.is_(True),
            ((ScheduleItem.work_type=="PMT") & Employee.active.is_(True) & (PMTScheduleRun.status=="Published")
             & (Employee.id==Store.assigned_pmt_employee_id))
            | ((ScheduleItem.work_type==bet.GROUP) & Team.active.is_(True) & (Team.id==Store.assigned_brand_team_id)
               & Team.id.in_(select(Employee.team_id).where(Employee.active.is_(True))))
            | ((ScheduleItem.work_type==cal.GROUP) & Employee.active.is_(True)
               & (Employee.id==Store.assigned_calibration_employee_id))
        ).order_by(ScheduleItem.id)).all()
        # This fictional operation holds a visit for manager review when the
        # assigned worker or either member of a normal pair is unavailable.
        # No absence automatically changes the published schedule in the app.
        off = set(db.execute(text("""select employee_id, d::date from calloff_pto,
            lateral generate_series(event_date,coalesce(end_date,event_date),'1 day') d
            where status='Approved' and event_date<=:last and coalesce(end_date,event_date)>=:first"""),
            dict(first=start,last=end)).all())
        crews = defaultdict(set)
        for team, worker in db.execute(text("select team_id,id from employees where active and team_id is not null")):
            crews[team].add(worker)
        chosen = []
        for item in visits:
            service = {bet.GROUP:"bet",cal.GROUP:"calibration","PMT":"pmt"}[item.work_type]
            # Preserve the controlled 6/8 example and the departing worker's January/February evidence.
            if stats["march_control"] and service=="pmt" and item.pmt_schedule_run_id==control_run:
                continue
            if service == "bet":
                available = [p for p in crews[item.team_id] if (p,item.schedule_date) not in off]
                unavailable = len(available)<2
            else:
                unavailable = (item.employee_id,item.schedule_date) in off
            if unavailable:
                stats[service+"_held"] += 1
                continue
            complete = (item.store_id*73+area*7+start.month*19+start.year)%100 < rate*100
            if area==0 and start.year==2027 and start.month<3 and service=="pmt":
                complete = True
            if complete:
                chosen.append(item)
                stats[service+"_completed"] += 1
        if chosen:
            scheduler.apply_schedule_item_status(db,chosen,"Completed","Simulated service record")
            if area==0:
                sample = next((i for i in chosen if i.work_type==bet.GROUP),None)
                if sample and db.scalar(text("select to_regclass('bet_service_completions')")):
                    user = db.execute(text("""select id,username,account_role from public.app_users
                        where 'fp_'||account_slug=current_schema()""")).one()
                    args = dict(store_id=sample.store_id,service_year=start.year,services=["power_washing"],
                                completed_date=sample.schedule_date,actor=bet_services.ServiceActor(*user),today=end)
                    assert len(bet_services.save_bet_service_completion(db,**args))==1
                    assert not bet_services.save_bet_service_completion(db,**args)
                    stats["tracker"] += 1
            keys = [r.id for r in chosen]
            db.commit()
            with workspace() as fresh:
                assert fresh.scalar(text("select count(*) from schedule_items where id=any(:keys) and status='Completed'"),
                                    dict(keys=keys))==len(keys)
    return dict(stats)
