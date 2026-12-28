"""Explicit membership refresh never rewrites opened tasks or frozen schedules."""

from datetime import date, timedelta

from sqlalchemy import text

from test_forms_api import ANS, clients, api_environment, private_postgres, react_test_url, call, create


def details(c, f):
    return call(c, "plan", form=f, membership="list")["schedules"]


def issue(c, f, payload):
    plan = call(c, "plan", form=f, **payload)
    return call(c, "assign", form=f, proof=plan["proof"], **payload)


def add_person(admin, employee, label):
    call(
        admin, "member", login=label, password="personal-fiction-test", name=label, area=3, employee=employee
    )


def test_employee_changes_require_authorized_confirmation(clients, api_environment):
    owner, admin, other = clients("member"), clients("admin"), clients("manager")
    f = create(owner)
    add_person(admin, 1, "first")
    start = date.today() - timedelta(days=40)
    settings = dict(kind="service", filter="PMT", flexible=True)
    payload = dict(
        mode="person",
        membership=settings,
        areas=[3],
        frequency="monthly",
        start=start.isoformat(),
        count=4,
        timezone="UTC",
    )
    choices = call(owner, "plan", form=f, membership="areas", mode="person")
    assert choices["areas"] == [3] and choices["choices"]["3"][0]["service"] == "PMT"
    pending = call(owner, "plan", form=f, **payload)
    assert pending["people"] == 1 and pending["unlinkedCount"] == 1
    assert "Second PMT" in pending["unlinked"][0] and pending["missing"]
    call(owner, "assign", 409, form=f, **payload, proof=pending["proof"])
    call(owner, "plan", 403, form=f, **dict(payload, areas=[4]))
    payload["membership"] = dict(settings, omit=True)
    assert issue(owner, f, payload)["added"] == 4
    first = clients()
    first.headers["x-forms-portal"] = "1"
    call(first, "portal", login="first", password="personal-fiction-test")
    jobs = call(first, "library")["jobs"]
    for job, action in zip(jobs, ("submit", "save")):
        context = dict(form=f, assignment=job["id"])
        session = call(first, "start", **context)
        call(first, action, **context, id=session["id"], revision=0, requestId=action, data=ANS)
    plan_id = details(owner, f)[0]["id"]
    assert details(owner, f)[0]["version"] == 1
    call(owner, "grant", form=f, people=[2], rights=["assign"])
    assert details(other, f) == []
    refresh = dict(membership=dict(id=plan_id))
    call(other, "plan", 404, form=f, **refresh)
    # Change employee service and assign a different active employee.
    add_person(admin, 2, "second")
    with api_environment.begin() as db:
        db.execute(text("update fp_member.employees set role='BET' where id=1"))
    preview = call(owner, "plan", form=f, **refresh)
    assert preview["added"] == preview["removed"] == 2
    assert preview["departures"][0]["person"] == "first"
    assert preview["additions"][0]["person"] == "second"
    with api_environment.begin() as db:
        db.execute(text("update fp_member.employees set role='PMT' where id=1"))
    call(owner, "assign", 409, form=f, **refresh, proof=preview["proof"])
    with api_environment.begin() as db:
        db.execute(text("update fp_member.employees set active=false where id=1"))
    assert issue(owner, f, refresh)["added"] == 2
    again = call(owner, "plan", form=f, **refresh)
    assert not again["added"] and not again["removed"]
    with api_environment.connect() as db:
        assert list(db.scalars(text("select respondent from public.fa_assignments order by starts"))) == [
            "first",
            "first",
            "second",
            "second",
        ]
        assert db.scalar(text("select count(*) from public.fa_membership_history")) == 2
        records = db.execute(
            text("""select j.respondent, r.status, r.data from public.fa_responses r
              join public.fa_assignments j on j.id=r.assignment_id order by j.starts""")
        ).all()
        assert [(person, status, data["answers"]) for person, status, data in records] == [
            ("first", "submitted", ANS["answers"]),
            ("first", "draft", ANS["answers"]),
        ]


def test_future_transfers_stay_pinned_with_fixed_sibling(clients, api_environment):
    c, admin = clients("member"), clients("admin")
    f = create(c)
    add_person(admin, 1, "first")
    start = date.today() + timedelta(days=9)
    plan = dict(
        mode="person",
        membership=dict(kind="employees", flexible=True, omit=True),
        areas=[3],
        frequency="monthly",
        count=3,
        start=start.isoformat(),
    )
    issue(c, f, plan)
    fixed = dict(
        plan, membership=dict(kind="employees", omit=True), start=(start + timedelta(days=7)).isoformat()
    )
    issue(c, f, fixed)
    assert len(details(c, f)) == 1
    with api_environment.connect() as db:
        task = db.scalar(text("select id from public.fa_assignments order by starts limit 1"))
    call(c, "transfer", form=f, id=task, user_id=3)
    call(admin, "disable", member=-1)
    add_person(admin, 2, "second")
    with api_environment.begin() as db:
        db.execute(text("update fp_member.employees set active=false where id=1"))
    refresh = dict(membership=dict(id=details(c, f)[0]["id"]))
    changed = issue(c, f, refresh)
    assert changed["added"] == 3 and changed["removed"] == 2
    with api_environment.connect() as db:
        assert db.scalar(text("select user_id from public.fa_assignments where id=:id"), dict(id=task)) == 3
        assert db.scalar(text("select count(*) from public.fa_assignments where user_id=-1")) == 3


def test_store_refresh_keeps_published_version_and_scope(clients, api_environment):
    c = clients("manager")
    f = create(c)
    start = date.today() + timedelta(days=2)
    settings = dict(
        mode="store",
        membership=dict(kind="owners", flexible=True),
        areas=[3],
        frequency="weekly",
        count=2,
        start=start.isoformat(),
    )
    assert call(c, "plan", form=f, membership="areas", mode="store")["areas"] == [3]
    assert issue(c, f, settings)["added"] == 2
    plan_id = details(c, f)[0]["id"]
    second = dict(
        title="Revised",
        sections=[dict(id="s", title="Store", questions=[dict(id="q", type="text", text="Store")])],
    )
    call(c, "draft", form=f, revision=2, doc=second)
    call(c, "publish", form=f, revision=3)
    with api_environment.begin() as db:
        db.execute(text("update fp_member.stores set store_number='00999' where active"))
    updated = issue(c, f, dict(membership=dict(id=plan_id)))
    assert updated["added"] == updated["removed"] == 2
    with api_environment.begin() as db:
        assert (
            db.scalar(text("select count(*) from public.fa_assignments where version=1 and store='00999'"))
            == 2
        )
        db.execute(text("update public.app_users set manager_user_id=null where id=3"))
    assert details(c, f) == []
    call(c, "plan", 403, form=f, membership=dict(id=plan_id))


def test_transfer_cannot_duplicate_responsibility(clients):
    manager = clients("manager")
    f = create(manager)
    issue(manager, f, dict(mode="person", people=[2, 3]))
    jobs = call(manager, "responsibilities", form=f)["rows"]
    task = next(row for row in jobs if "member" in row["respondent"])
    call(manager, "transfer", 409, form=f, id=task["id"], user_id=2)
    assert call(manager, "responsibilities", form=f)["total"] == 2


def test_private_technician_team_survey(clients):
    owner, admin, peer, manager = (clients(u) for u in ("member", "admin", "outside", "manager"))
    add_person(admin, 1, "first")
    add_person(admin, 2, "second")
    f = create(owner)
    plan = issue(owner, f, dict(mode="person", people=[-1, -2]))
    assert plan["expected"] == plan["added"] == 2
    for label in ("first", "second"):
        c = clients()
        c.headers["x-forms-portal"] = "1"
        call(c, "portal", login=label, password="personal-fiction-test")
        (task,) = call(c, "library")["jobs"]
        session = call(c, "start", form=f, assignment=task["id"])
        assert len(session["doc"]["sections"][0]["questions"]) == 5
        receipt = call(
            c,
            "submit",
            form=f,
            assignment=task["id"],
            id=session["id"],
            revision=0,
            requestId="done",
            data=ANS,
        )
        call(c, "results", 403, form=f)
        assert not call(c, "library")["jobs"]
        assert call(c, "library", completed=True)["jobs"][0]["id"] == task["id"]
    assert call(owner, "results", form=f)["totals"]["completed"] == 2
    for viewer in (manager, peer, admin):
        call(viewer, "results", 403, form=f)
    call(owner, "grant", form=f, people=[2], rights=["review"])
    assert call(manager, "results", form=f, id=receipt["id"])["id"] == receipt["id"]
    call(manager, "results", 403, form=f, export="xlsx")
    call(peer, "results", 403, form=f, id=receipt["id"])
