"""Governance lifecycle with signed-in synthetic accounts on disposable PostgreSQL only."""

from collections import Counter
from copy import deepcopy
from io import BytesIO
import json
import os
from statistics import median
from time import perf_counter

from openpyxl import load_workbook
import pytest
from sqlalchemy import event, text

from scripts.enterprise.load import guard, resources
from src import hybrid_modules as modules
from src.forms_reports import report
from src.react_forms import library
import test_forms_api as api
from test_forms_api import P, call, create
from test_forms_scale import deep, measure
from test_management_hierarchy import login
from test_turnover_scale import AREAS, HIERARCHY, organization


# Reuse the socket-only fixture stack for the whole lifecycle.
api_environment = api.api_environment
clients = api.clients
private_postgres = api.private_postgres
react_test_url = api.react_test_url

pytestmark = pytest.mark.skipif(
    os.getenv("FIELD_PLANNER_DISPOSABLE_POSTGRES") != "1"
    or os.getenv("FIELD_PLANNER_GOVERNANCE_SCALE") != "1",
    reason="Opt in to the governance study on a disposable socket-only cluster.",
)


def sample(c, label, action, *, runs=1, code=200, **payload):
    """Measure separate authenticated ASGI requests, with per-request SQL counts."""
    engine = c.app.state.engine
    guard(engine)
    calls = 0

    def observe(*_):
        nonlocal calls
        calls += 1

    times, counts = [], []
    event.listen(engine, "before_cursor_execute", observe)
    _, _, start, idle = resources()
    try:
        for _ in range(runs):
            calls = 0
            begin = perf_counter()
            result = call(c, action, code, **payload)
            times.append((perf_counter() - begin) * 1000)
            counts.append(calls)
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    _, rss, end, rest = resources()
    print(
        label,
        "n",
        runs,
        "median/max ms",
        round(median(times), 2),
        round(max(times), 2),
        "SQL min/max",
        min(counts),
        max(counts),
        "RSS MiB",
        rss,
        "machine busy %",
        round(100 * (1 - (rest - idle) / max(end - start, 1)), 1),
        flush=True,
    )
    return result


def reject(c, action, *, codes=(403, 404), **payload):
    response = c.post(P + action, json=payload)
    assert response.status_code in codes, (action, response.status_code)
    assert not {"doc", "data", "fields", "rows", "proposal", "permissions"}.intersection(response.json())
    assert "confidential team answer" not in response.text


def share(c, f, version, mode="template", selected=()):
    rules = dict(
        mode=mode, category="Survey", audience="selected" if selected else "all", people=list(selected)
    )
    call(c, "listing", form=f, version=version, operation="share", sharing=rules)


def nominate(c, f, version, region=None):
    proposal = dict(
        purpose="Review fictional worksite access",
        audience="Field managers",
        benefit="Identify obstructed entrances",
        category="Survey",
        visibility="The creator reviews results",
        mode="template",
        scope="regional" if region else "organization",
    )
    if region:
        proposal["region"] = region
    call(c, "listing", form=f, version=version, operation="nominate", proposal=proposal)
    submission = call(c, "open", form=f)["proposal"]
    assert submission["version"] == version and submission["request"]
    return dict(form=f, version=version, request=submission["request"])


def publish_revision(c, f, doc):
    old = call(c, "open", form=f)
    new = call(c, "draft", form=f, revision=old["revision"], doc=doc)
    call(c, "publish", form=f, revision=new["revision"])


def by_title(c, section, title):
    result = call(c, "catalog", section=section, search=title)
    assert result["total"] == len(result["items"])
    return {item["id"]: item for item in result["items"]}


def portal(clients, admin, label, employee=None):
    password = "fixture-portal-test"
    call(
        admin,
        "member",
        name=label,
        login=label,
        password=password,
        area=101,
        employee=employee,
        creator=employee is None,
    )
    c = clients()
    c.headers["x-forms-portal"] = "1"
    call(c, "portal", login=label, password=password)
    return c, call(c, "library")["user"]["id"]


def seed_catalog(engine, actors, admin):
    """Ten forms per ASM using normal creation, publication, sharing and review."""
    body = dict(deep(5)[0], category="Survey")
    numbers = Counter()
    for area in AREAS:
        guard(engine)
        c = actors[area]
        for kind in ("Draft", "Private", "Archive", "Live", "Pending", "Official", "A", "B", "C", "D"):
            doc = dict(body, title=f"Portfolio {area} {kind}")
            numbers[kind] += 1
            if kind == "Draft":
                call(c, "create", doc=doc)
                continue
            f = create(c, doc)
            if kind == "Private":
                continue
            if kind == "Archive":
                call(c, "state", form=f, state="archive")
                continue
            share(c, f, 1, "live" if kind == "Live" else "template")
            if kind in ("Pending", "Official"):
                request = nominate(c, f, 1)
                if kind == "Official":
                    call(admin, "listing", operation="approve", **request)
    assert sum(numbers.values()) == 300
    print("Background population", dict(numbers), flush=True)


def national(engine, actors):
    """Use the same answer distribution, geography and aggregate denominator as the original study."""
    executive = actors[10]
    doc, _, data = deep(5)
    f = create(executive, doc)
    request = dict(form=f, people=list(AREAS), mode="store", start="2027-01-01", due="2027-01-31")
    plan = sample(executive, "Store preview", "plan", **request)
    assert (plan["stores"], plan["people"], plan["expected"], plan["duplicates"], plan["missing"]) == (
        15000,
        30,
        15000,
        0,
        [],
    )
    sample(executive, "Store issue", "assign", proof=plan["proof"], **request)
    assert call(executive, "plan", **request)["duplicates"] == 15000
    call(executive, "grant", form=f, people=[11, 12, 13, 21, 22, 23, 24], rights=["aggregate"], regional=True)
    publish_revision(executive, f, dict(doc, title="Optional visits"))
    with measure(engine, "Synthetic read population"), engine.begin() as db:
        assert db.execute(
            text("""
            select count(distinct store), count(distinct area_id),
            count(*) filter(where area_id<>user_id or (store::int-10001)/500+101<>area_id)
            from fa_assignments where form_id=:f"""),
            {"f": f},
        ).one() == (15000, 30, 0)
        db.execute(
            text("""
            update fa_assignments set status='completed'
             where form_id=:f and mod(cast(store as int),3)<>0;
            insert into fa_responses(id,form_id,version,user_id,respondent,assignment_id,status,attempt,
                                     participant,submitted_at,data)
            select id,:f,1,user_id,respondent,id,'submitted',1,'u'||user_id,date '2027-01-20',:data
            from fa_assignments where form_id=:f and status='completed';
            insert into fa_responses(id,form_id,version,respondent,status,attempt,participant,submitted_at,data)
            select 'optional'||i,:f,2,'Anonymous','submitted',1,'guest'||i,date '2028-01-01'+mod(i,366),:data
            from generate_series(1,90000) i;
            analyze fa_forms; analyze fa_versions; analyze fa_catalog_events;
            analyze fa_assignments; analyze fa_responses"""),
            dict(f=f, data=json.dumps(data)),
        )
    return f


def compare(engine, actors, admin, f):
    c = actors[109]
    for section in ("shared", "main"):
        first = sample(c, section + " library", "catalog", runs=7, section=section, search="Portfolio")
        assert first["total"] > first["pageSize"] and first["pageSize"] == len(first["items"])
        keys = set()
        for page in range(1, (first["total"] - 1) // first["pageSize"] + 2):
            result = call(c, "catalog", section=section, page=page, search="Portfolio")
            for tile in result["items"]:
                assert tile["id"] not in keys and "doc" not in tile and not tile.get("responses")
                assert not tile["title"].endswith(("Draft", "Archive", "Private"))
                keys.add(tile["id"])
        assert len(keys) == first["total"] == (180 if section == "shared" else 30)
        print(section, len(keys), "distinct matches across all pages", flush=True)
    hit = sample(c, "Shared search", "catalog", runs=7, section="shared", search="Portfolio 104 Live")
    assert hit["total"] == 1 and hit["items"][0]["mode"] == "live"
    queue = sample(admin, "Approvals queue", "catalog", runs=7, section="pending", search="Portfolio")
    assert queue["total"] == 30
    approved = sample(c, "Popular", "catalog", runs=7, section="shared", sort="popular")
    assert approved["total"] == 180

    # Direct calls match the previous harness. Repeat report reads through the
    # authenticated endpoint to include scope evaluation and serialization.
    with engine.connect() as db:
        enabled = modules.read(db)
        for uid, role in ((101, "User"), (10, "Manager")):
            who = dict(id=uid, role=role, creator=True, area_id=uid, name="Fixture")
            with measure(engine, f"Service library {uid}"):
                listing = library(db, who, enabled, {}, False)
            if uid == 10:
                assert next(item for item in listing["items"] if item["id"] == f)["responses"] == 100000
            else:
                assert len(listing["jobs"]) == 25
        with measure(engine, "Service summary"):
            t = report(db, f, dict(panel="Summary"), True)["totals"]
        assert (t["submissions"], t["completed"], t["assigned"], t["completion"]) == (
            100000,
            10000,
            15000,
            66.7,
        )
        with measure(engine, "Service report"):
            assert report(db, f, {}, True)["totals"] == t
        with measure(engine, "Service records page 100"):
            assert report(db, f, dict(panel="Records", page=99), True)["totals"]["records"] == 105000
        for scope in (21, 11, 10):
            areas = [a for a in AREAS if scope in (HIERARCHY[a], HIERARCHY[HIERARCHY[a]], 10)]
            with measure(engine, f"Service area {scope}"):
                assert report(db, f, {}, False, areas)["totals"]["assigned"] == len(areas) * 500

    assert sample(actors[10], "National summary", "results", runs=3, form=f, panel="Summary")["totals"] == t
    # The mixed landing page includes personal forms and organization templates.
    for uid in (101, 10):
        entries = sample(actors[uid], f"Account library {uid}", "library", runs=5)["items"]
        if uid == 101:
            assert sum(i["owned"] for i in entries) == 10
            assert all(
                i.get("responses") is None and i.get("flagged") is None for i in entries if not i["owned"]
            )
        else:
            own = next(i for i in entries if i["id"] == f)
            assert own["responses"] == 100000 and own["flagged"] == 0

    # Independent expected counts from the fixed hierarchy, including differently sized regions.
    for uid in (11, 12, 13, 21, 22, 23, 24):
        r = sample(actors[uid], f"Manager {uid}", "results", runs=3 if uid in (21, 11) else 1, form=f)
        areas = [a for a in AREAS if uid in (HIERARCHY[a], HIERARCHY[HIERARCHY[a]])]
        completed = sum(
            s % 3 != 0 for a in areas for s in range(10001 + (a - 101) * 500, 10001 + (a - 100) * 500)
        )
        assert (r["totals"]["assigned"], r["totals"]["completed"], r["totals"]["submissions"]) == (
            len(areas) * 500,
            completed,
            completed,
        )
        assert not r["rows"] and not r["groups"]
        tile = next(i for i in call(actors[uid], "library")["items"] if i["id"] == f)
        assert tile.get("responses") is None and tile.get("flagged") is None
    reject(actors[21], "results", form=f, export="xlsx")
    reject(actors[21], "results", form=f, id="optional1")
    reject(c, "results", form=f)
    reject(admin, "results", form=f)


def private_form():
    doc = dict(
        title="Access review",
        category="Survey",
        sections=[
            dict(
                id="site",
                title="Visit",
                questions=[
                    dict(
                        id="visit",
                        text="Was the entrance clear?",
                        type="choice",
                        required=True,
                        correct=["yes"],
                        points=1,
                        feedback="Private grading note",
                        options=[dict(id="yes", label="Yes"), dict(id="no", label="No", flag=True)],
                    ),
                    dict(
                        id="reason",
                        text="Describe the obstruction",
                        type="text",
                        required=True,
                        when=dict(id="visit", op="eq", value="no"),
                    ),
                    dict(
                        id="worker",
                        text="Lead",
                        type="employee",
                        options=[dict(id="s", label="Private directory entry")],
                    ),
                ],
            )
        ],
    )
    return doc


def no_private_data(value):
    serialized = json.dumps(value)
    for item in (
        '"correct"',
        '"points"',
        "Private grading note",
        "Private directory entry",
        "confidential team answer",
        "Private team note",
    ):
        assert item not in serialized


def team(c, f, workers):
    plan = dict(form=f, mode="person", people=[i for _, i in workers])
    preview = call(c, "plan", **plan)
    assert preview["expected"] == 2 and not preview["missing"]
    call(c, "assign", proof=preview["proof"], **plan)
    history = []
    for index, (worker, _) in enumerate(workers):
        (job,) = call(worker, "library")["jobs"]
        ctx = dict(form=f, assignment=job["id"])
        session = call(worker, "start", **ctx)
        no_private_data(session)
        answer = dict(visit="yes") if index else dict(visit="no", reason="confidential team answer")
        receipt = call(
            worker,
            "submit",
            **ctx,
            id=session["id"],
            revision=0,
            requestId="finish",
            data=dict(answers=answer, notes=dict(visit="Private team note")),
        )
        record = call(c, "results", form=f, id=receipt["id"])
        assert record["score"] == index * 100
        history.append(record)
        reject(worker, "results", form=f)
        reject(worker, "catalog", section="shared")
    assert call(c, "results", form=f)["totals"]["completed"] == 2
    own = next(i for i in call(c, "library")["items"] if i["id"] == f)
    assert own["responses"] == 2 and own["flagged"] == 1
    return history


def lifecycle(engine, actors, admin, workers, coordinators):
    owner, reviewer, elsewhere = actors[101], actors[21], actors[109]
    editor, successor = actors[102], actors[103]
    collaborator, viewer = coordinators
    original = private_form()
    f = create(owner, original)
    history = team(owner, f, workers)
    for other in (reviewer, elsewhere, admin, collaborator[0]):
        assert not by_title(other, "shared", "Access review")
        reject(other, "open", form=f)
        reject(other, "results", form=f, id=history[0]["id"])
        reject(other, "catalog-copy", form=f, version=1, section="shared")
    reject(admin, "policy", form=f)
    reject(workers[0][0], "results", form=f, id=history[1]["id"])
    reject(owner, "grant", form=f, people=[workers[0][1]], rights=["edit"])
    sample(elsewhere, "Unauthorized record", "results", runs=7, code=403, form=f, id=history[0]["id"])
    call(owner, "grant", form=f, people=[collaborator[1]], rights=["edit"])
    call(owner, "grant", form=f, people=[viewer[1]], rights=["view"])
    sample(collaborator[0], "Authorized editor", "open", runs=7, form=f)
    assert call(collaborator[0], "open", form=f)["doc"] == original
    limited = call(viewer[0], "open", form=f)
    assert "correct" not in json.dumps(limited["doc"])
    reject(viewer[0], "draft", form=f, revision=limited["revision"], doc=limited["doc"])
    for other, _ in coordinators:
        reject(other, "results", form=f)
        reject(other, "results", form=f, export="xlsx")
        reject(other, "publish", form=f, revision=limited["revision"])
        tile = next(i for i in call(other, "library")["items"] if i["id"] == f)
        assert tile["direct"] and tile.get("responses") is None and tile.get("flagged") is None

    # Four adopters and one repeat copy. No adoption transfers private records.
    share(owner, f, 1)
    source = dict(form=f, version=1, section="shared")
    assert f not in {i["id"] for i in call(elsewhere, "library")["items"] if i["direct"]}
    copies = []
    for uid in (102, 103, 104, 109, 109):
        c = actors[uid]
        new = call(c, "reuse", **source)["id"]
        assert new != f and new not in copies
        copies.append(new)
        duplicate = call(c, "open", form=new)
        assert duplicate["owner"] == uid and duplicate["status"] == "draft" and not duplicate["grants"]
        no_private_data(duplicate["doc"])
        call(
            c,
            "draft",
            form=new,
            revision=duplicate["revision"],
            doc=dict(duplicate["doc"], title="Independent wording"),
        )
        reject(owner, "open", form=new)
        reject(c, "results", form=f)
    assert call(owner, "open", form=f)["doc"] == original
    first = sample(elsewhere, "Popular after reuse", "catalog", runs=7, section="shared", sort="popular")[
        "items"
    ][0]
    assert first["id"] == f and (first["uses"], first["copies"]) == (4, 5)
    assert first["approval"] != "approved" and not by_title(elsewhere, "main", "Access review")
    call(editor, "favorite", **source, favorite=True)
    assert [i["id"] for i in call(editor, "catalog", section="shared", sort="favorites")["items"]] == [f]
    assert not call(elsewhere, "catalog", section="shared", sort="favorites")["items"]

    pending = nominate(owner, f, 1, 21)
    for other in (owner, actors[22], elsewhere, collaborator[0]):
        reject(other, "catalog-copy", form=f, version=1, section="pending")
        reject(other, "listing", operation="approve", **pending)
    assert not by_title(actors[22], "pending", "Access review")
    assert by_title(reviewer, "pending", "Access review")[f]["canApprove"]
    preview = sample(reviewer, "Manager review", "catalog-copy", runs=7, form=f, version=1, section="pending")
    assert preview["proposal"]["request"] == pending["request"] and preview["permissions"]
    no_private_data(preview)
    reject(reviewer, "results", form=f)
    sample(
        reviewer,
        "Request changes",
        "listing",
        operation="changes",
        feedback="Specify the public entrance.",
        **pending,
    )
    assert call(owner, "open", form=f)["proposal"]["feedback"] == "Specify the public entrance."
    revised = deepcopy(original)
    revised["sections"][0]["questions"][0]["text"] = "Was the public entrance clear?"
    publish_revision(owner, f, revised)
    assert (
        call(editor, "catalog-copy", **source)["doc"]["sections"][0]["questions"][0]["text"]
        == "Was the entrance clear?"
    )
    share(owner, f, 2)
    second = nominate(owner, f, 2, 21)
    reject(reviewer, "listing", codes=(409,), operation="approve", **pending)
    reject(editor, "catalog-copy", **source)
    sample(reviewer, "Approve v2", "listing", operation="approve", **second)
    assert not by_title(editor, "shared", "Access review")
    main = dict(form=f, version=2, section="main")
    for i in range(101, 109):
        assert by_title(actors[i], "main", "Access review")[f]["version"] == 2
    for i in (109, 116, 117, 130):
        assert not by_title(actors[i], "main", "Access review")
        reject(actors[i], "catalog-copy", **main)
        reject(actors[i], "reuse", **main)
    no_private_data(call(successor, "catalog-copy", **main))

    policy = call(admin, "policy", form=f)
    lock = dict(
        form=f,
        locked=True,
        editors=[102],
        rules=dict(publish=[102], share=[102]),
        allowCopy=False,
        policyRevision=policy["policyRevision"],
    )
    reject(reviewer, "edit-policy", **lock)
    sample(admin, "Set editor policy", "edit-policy", **lock)
    reject(admin, "edit-policy", codes=(409,), **lock)
    reject(successor, "reuse", **main)
    no_private_data(call(successor, "catalog-copy", **main))
    revision = call(editor, "open", form=f)["revision"]
    for blocked in (owner, collaborator[0], successor):
        reject(blocked, "draft", form=f, doc=original, revision=revision)
        reject(blocked, "publish", form=f, revision=revision)
    reject(editor, "results", form=f)
    next_doc = deepcopy(revised)
    next_doc["sections"][0]["questions"][0].update(text="Is the main entrance clear?", correct=["no"])
    publish_revision(editor, f, next_doc)
    request = nominate(editor, f, 3, 21)
    assert by_title(successor, "main", "Access review")[f]["version"] == 2
    reject(successor, "catalog-copy", form=f, version=3, section="main")
    reject(editor, "listing", operation="approve", **request)
    sample(reviewer, "Approve v3", "listing", operation="approve", **request)
    assert by_title(successor, "main", "Access review")[f]["version"] == 3
    reject(successor, "catalog-copy", **main)
    assert all(call(owner, "results", form=f, id=row["id"]) == row for row in history)

    # Disable the creator in the disposable fixture. Existing cookies must fail.
    with engine.begin() as db:
        db.execute(text("update public.app_users set active=0 where id=101"))
    reject(owner, "results", codes=(401,), form=f)
    policy = call(admin, "policy", form=f)
    change = dict(form=f, previous=101, owner=103, policyRevision=policy["policyRevision"])
    for blocked in (editor, reviewer, successor):
        reject(blocked, "ownership", **change)
    sample(admin, "Transfer", "ownership", **change)
    reject(admin, "ownership", codes=(409,), **change)
    opened = call(successor, "open", form=f)
    assert opened["owned"] and opened["locked"] and opened["creator"] == policy["creator"]
    public = by_title(actors[104], "main", "Access review")[f]
    assert public["version"] == 3 and public["author"] == policy["creator"]
    no_private_data(public)
    assert "edit" not in opened["rights"] and "edit" in call(editor, "open", form=f)["rights"]
    assert all(call(successor, "results", form=f, id=row["id"]) == row for row in history)
    report_bytes = call(successor, "results", form=f, export="xlsx")
    book = load_workbook(BytesIO(report_bytes))
    assert "Was the entrance clear?" in next(book["Version 1"].values)
    assert any("confidential team answer" in row for row in book["Version 1"].values)
    session = call(successor, "start", form=f)
    assert session["doc"]["sections"][0]["questions"][0]["text"] == "Is the main entrance clear?"
    receipt = call(
        successor,
        "submit",
        form=f,
        id=session["id"],
        revision=0,
        requestId="new-response",
        data=dict(answers=dict(visit="yes")),
    )
    detail = call(successor, "results", form=f, id=receipt["id"])
    assert detail["version"] == 3 and detail["score"] == 0
    for other in (admin, reviewer, editor, elsewhere):
        reject(other, "results", form=f)
    with engine.connect() as db:
        audit = db.execute(
            text("""select operation,actor,version from fa_catalog_events
            where form_id=:f order by id"""),
            dict(f=f),
        ).all()
        assert [(actor, v) for op, actor, v in audit if op == "approve"] == [(21, 2), (21, 3)]
        assert (101, 103, 3) == db.execute(
            text("""select creator_id,owner,approved_version
            from fa_forms where id=:f"""),
            dict(f=f),
        ).one()
        assert ("ownership", 1, 3) in audit
    print("Verified three releases, two approvals, historical scores and reassignment", flush=True)


def selected_live(owner, participant, outside):
    f = create(owner, private_form())
    share(owner, f, 1, mode="live", selected=[21])
    assert by_title(participant, "shared", "Access review")[f]["mode"] == "live"
    assert f not in by_title(outside, "shared", "Access review")
    ctx = dict(form=f, listing="shared", version=1)
    reject(outside, "start", **ctx)
    reject(participant, "reuse", form=f, section="shared", version=1)
    session = call(participant, "start", **ctx)
    no_private_data(session)
    call(
        participant,
        "submit",
        **ctx,
        id=session["id"],
        requestId="visit",
        revision=0,
        data=dict(answers=dict(visit="yes")),
    )
    assert call(owner, "results", form=f)["totals"]["submissions"] == 1
    reject(participant, "results", form=f)
    call(owner, "listing", form=f, version=1, operation="unshare")
    reject(participant, "start", **ctx)


def test_governance_national(clients, api_environment, private_postgres):
    engine = api_environment
    assert private_postgres and not engine.url.host and engine.url.query["host"] == private_postgres
    assert engine.url.database.startswith("fixture_")
    organization(engine)
    admin = clients("admin")
    actors = {}
    for i in HIERARCHY:
        guard(engine)
        actors[i] = clients()
        login(actors[i], i)
    workers = [portal(clients, admin, f"worker{i}", i) for i in (1, 2)]
    coordinators = [portal(clients, admin, f"coordinator{i}") for i in (1, 2)]
    print("Guard before", guard(engine), flush=True)
    seed_catalog(engine, actors, admin)
    f = national(engine, actors)
    compare(engine, actors, admin, f)
    selected_live(actors[101], actors[21], actors[109])
    lifecycle(engine, actors, admin, workers, coordinators)
    print("Guard after", guard(engine), flush=True)
