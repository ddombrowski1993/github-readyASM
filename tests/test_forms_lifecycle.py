"""Quiz, equipment, oversight and revision workflows sharing one isolated organization."""

from datetime import date
from io import BytesIO
from urllib.parse import quote
import json

from openpyxl import load_workbook
from PIL import Image
from sqlalchemy import text

from src.forms_access import periods
from test_forms_api import P, api_environment, call, clients, create, private_postgres, react_test_url
from test_role_lifecycle import account


def test_calendar_edges():
    def starts(start, frequency, count=3, **kw):
        return [str(day) for day, _, _ in periods(dict(start=start, frequency=frequency, count=count, **kw))]

    assert starts("2027-12-31", "daily") == ["2027-12-31", "2028-01-01", "2028-01-02"]
    assert starts("2028-02-29", "annual") == ["2028-02-29", "2029-02-28", "2030-02-28"]
    assert starts("2028-01-31", "monthly") == ["2028-01-31", "2028-02-29", "2028-03-31"]
    assert starts("2027-11-30", "quarterly") == ["2027-11-30", "2028-02-29", "2028-05-30"]
    assert starts("2028-08-31", "half") == ["2028-08-31", "2029-02-28", "2029-08-31"]
    assert starts("2028-02-28", "custom", days=2) == ["2028-02-28", "2028-03-01", "2028-03-03"]
    assert list(
        periods(dict(start="2027-12-31", due="2028-01-03", close="2028-01-06", frequency="weekly", count=2))
    )[-1] == (date(2028, 1, 7), date(2028, 1, 10), date(2028, 1, 13))


def assigned(owner, client, fid, ids, **extras):
    payload = dict(mode="person", people=ids, form=fid, **extras)
    plan = call(owner, "plan", **payload)
    assert not plan["missing"] and plan["expected"] == len(ids) * extras.get("count", 1)
    if "due" in extras:
        call(owner, "assign", 409, **dict(payload, due="2028-01-31"), proof=plan["proof"])
    call(owner, "assign", **payload, proof=plan["proof"])
    assert call(owner, "plan", **payload)["duplicates"] == plan["expected"]
    return [j for j in call(client, "library")["jobs"] if j["form_id"] == fid]


def pdf_text(client, form, rid):
    content = call(client, "results", form=form, id=rid, export="pdf")
    assert content.startswith(b"%PDF")
    try:
        from pypdf import PdfReader
    except ImportError:
        return None
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)


def quiz_and_history(owner, member, other):
    choices = [dict(id="yes", label="Yes"), dict(id="no", label="No")]
    prompts = [
        dict(
            id=f"q{i}",
            type="yesno",
            text=f"Original item {i}",
            required=True,
            correct=["yes"],
            points=1,
            options=choices,
        )
        for i in range(19)
    ]
    prompts.append(
        dict(id="written", type="text", text="Describe the next step", required=True, manual=True, points=1)
    )
    doc = dict(
        title="Technician review",
        category="Quiz",
        maxAttempts=2,
        release=True,
        passing=80,
        sections=[dict(id="s", title="Equipment", questions=prompts)],
    )
    f = create(owner, doc)
    (job,) = assigned(owner, member, f, [3, 4])
    ctx = dict(form=f, assignment=job["id"])
    history = []
    for attempt, manual, expected in ((1, 0, 75), (2, 1, 80)):
        r = call(member, "start", **ctx)
        assert r["attempt"] == attempt and "correct" not in json.dumps(r["doc"])
        answers = {f"q{i}": "yes" if i < 15 else "no" for i in range(19)}
        answers["written"] = "Check the service record."
        request = dict(
            **ctx,
            id=r["id"],
            revision=0,
            requestId=f"a{attempt}",
            data=dict(answers=answers, score=dict(percent=100)),
        )
        receipt = call(member, "submit", **request)
        assert receipt["score"]["pending"] == ["written"] and receipt["score"]["percent"] is None
        review = dict(form=f, id=r["id"])
        detail = call(owner, "results", **review)
        assert detail["pending"] and detail["available"] == 20 and detail["earned"] == 15
        assert detail["score"] is None and not detail["failed"]
        grade = dict(**review, grades={"written": manual}, revision=detail["revision"])
        call(member, "grade", 403, **grade)
        call(owner, "grade", 422, **dict(grade, grades={"written": 2}))
        call(owner, "grade", **grade)
        call(owner, "grade", 409, **grade)
        result = call(owner, "results", **review)
        assert not result["pending"] and result["failed"] == (expected < 80)
        assert result["score"] == expected and result["earned"] == 15 + manual
        history.append(result)
    call(member, "start", 409, **ctx)
    t = call(owner, "results", form=f)["totals"]
    assert (t["submissions"], t["assigned"], t["completed"], t["failed"], t["average"]) == (2, 2, 1, 1, 77.5)
    (old_job,) = [j for j in call(other, "library")["jobs"] if j["form_id"] == f]
    old = dict(form=f, assignment=old_job["id"])
    draft = call(other, "start", **old)
    call(
        other,
        "save",
        **old,
        id=draft["id"],
        revision=0,
        requestId="pause",
        data=dict(answers={"q0": "yes"}, notes={"q0": "Keep this note"}),
    )
    revision = dict(
        doc,
        title="Second edition",
        sections=[
            dict(
                id="s",
                title="Updates",
                questions=[
                    dict(prompts[0], text="Changed wording", correct=["no"], points=4),
                    dict(id="new", text="New item", type="quantity", required=True),
                ],
            )
        ],
    )
    call(owner, "draft", form=f, revision=2, doc=revision)
    call(owner, "publish", form=f, revision=3, summary="Replace written answer")
    resumed = call(other, "start", **old)
    assert resumed["id"] == draft["id"] and resumed["doc"]["title"] == doc["title"]
    assert resumed["data"]["notes"] == {"q0": "Keep this note"}
    for before in history:
        assert call(owner, "results", form=f, id=before["id"]) == before
    assert call(owner, "history", form=f, version=1) == doc
    assert call(owner, "history", form=f, version=2) == revision
    now = call(owner, "start", form=f)
    assert now["doc"]["title"] == revision["title"]
    submitted = call(
        owner,
        "submit",
        form=f,
        id=now["id"],
        revision=0,
        requestId="later",
        data=dict(answers={"q0": "yes", "new": 0}),
    )
    assert submitted["score"]["percent"] == 0 and submitted["score"]["available"] == 4
    wb = load_workbook(BytesIO(call(owner, "results", form=f, export="xlsx")))
    heads = lambda sheet: {c.value for c in wb[sheet][1]}
    assert {"Original item 0", "Describe the next step"} <= heads("Version 1")
    assert "Changed wording" not in heads("Version 1")
    assert {"Changed wording", "New item"} <= heads("Version 2")
    assert "Original item 0" not in heads("Version 2")
    old_text = pdf_text(owner, f, history[1]["id"])
    if old_text is not None:
        assert "Original item 0" in old_text and "Changed wording" not in old_text and "80" in old_text


def hvac_and_access(admin, member, manager, outside):
    fields = [
        dict(id="serial", text="Serial", type="text", required=True),
        dict(id="photo", text="Photograph", type="photo", required=True),
    ]
    doc = dict(
        title="Air conditioning",
        sections=[
            dict(
                id="s",
                title="Units",
                questions=[
                    dict(id="count", type="quantity", text="How many units?", required=True),
                    dict(id="units", type="repeat", text="Equipment", countFrom="count", fields=fields),
                ],
            )
        ],
    )
    f = create(admin, doc)
    grant = dict(form=f, people=[2], regional=True)
    call(admin, "grant", **grant, rights=["aggregate"])
    jobs = assigned(
        admin, member, f, [3, 4], start="2024-01-31", due="2024-02-01", frequency="monthly", count=3
    )
    assert {j["period"] for j in jobs} == {"2024-01-31", "2024-02-29", "2024-03-31"}
    assert call(admin, "results", form=f)["totals"]["assigned"] == 6
    assert call(manager, "results", form=f)["totals"]["assigned"] == 3
    ctx = dict(form=f, assignment=jobs[0]["id"])
    ctx["id"] = call(member, "start", **ctx)["id"]
    units = []
    photos = []
    for i in range(4):
        image = BytesIO()
        Image.new("RGB", (16, 16), (50 * i, 0, 0)).save(image, "JPEG")
        header = {"X-Form-Data": quote(json.dumps(dict(ctx, name=f"unit{i}.jpg")))}
        response = member.post(P + "upload", content=image.getvalue(), headers=header)
        assert response.status_code == 200
        file = dict(response.json(), note=f"Roof {i}")
        photos.append(file["id"])
        units.append(dict(id=f"equipment{i}", answers=dict(serial=f"Serial-{i}", photo=[file]), notes={}))
    data = dict(answers=dict(count=4, units=units))
    call(member, "save", **ctx, revision=0, requestId="draft", data=data)
    assert call(member, "start", **ctx)["data"]["answers"] == data["answers"]
    call(
        member,
        "submit",
        422,
        **ctx,
        revision=1,
        requestId="wrong",
        data=dict(answers=dict(count=3, units=units)),
    )
    call(member, "submit", **ctx, revision=1, requestId="complete", data=data)
    review = dict(form=f, id=ctx["id"])
    assert len(set(photos)) == 4
    files = [P + "file/" + i for i in photos]
    assert manager.get(files[0]).status_code == 403
    call(manager, "results", 403, **review)
    call(admin, "grant", **grant, rights=["review", "export"])
    assert outside.get(files[0]).status_code == 403
    assert len({manager.get(path).content for path in files}) == 4
    detail = call(manager, "results", **review)
    assert [i["id"] for i in detail["fields"][1]["items"]] == [u["id"] for u in units]
    for params in (review, dict(form=f)):
        book = load_workbook(BytesIO(call(manager, "results", **params, export="xlsx")))
        rows = list(book["Repeated items"].values)[1:]
        assert len(rows) == 8
        for i in range(4):
            item = [r[4] for r in rows if r[2] == f"equipment{i}"]
            assert item[0] == f"Serial-{i}" and photos[i] in item[1] and f"Roof {i}" in item[1]
    contents = pdf_text(manager, f, ctx["id"])
    if contents is not None:
        assert all(f"Serial-{i}" in contents and f"unit{i}.jpg" in contents for i in range(4))
    account(admin, 3, action="remove_manager", expected_manager=2)
    assert call(manager, "results", form=f)["totals"]["assigned"] == 0
    call(manager, "results", 404, **review)
    assert manager.get(files[0]).status_code == 403
    account(admin, 2, action="access", role="User", manager_id=None)
    call(manager, "results", 403, form=f)
    call(manager, "results", 403, form=f, export="xlsx")
    assert call(admin, "results", **review) == detail


def test_lifecycle(clients, api_environment):
    with api_environment.begin() as db:
        db.execute(text("alter table public.app_users add column if not exists updated_at timestamp"))
    admin, manager, member, outside = map(clients, ("admin", "manager", "member", "outside"))
    quiz_and_history(admin, member, outside)
    hvac_and_access(admin, member, manager, outside)
