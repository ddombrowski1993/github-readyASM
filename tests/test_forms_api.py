"""Integration checks on isolated socket-only PostgreSQL with fictional accounts."""

from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4
from itertools import count
from io import BytesIO

from PIL import Image
import pytest
from sqlalchemy import text
from starlette.testclient import TestClient

from src.react_api import create_app
from test_asm_ownership import login, ORIGIN
from test_react_api_postgres import api_environment, private_postgres, react_test_url

P = "/api/forms/"
DOC = dict(
    title="Team check",
    category="Survey",
    sections=[
        dict(
            id="s",
            title="Feedback",
            questions=[dict(id=f"q{i}", type="text", required=True, text=f"Item {i}") for i in range(5)],
        )
    ],
)
ANS = dict(answers={f"q{i}": "fiction" for i in range(5)})
GUEST = dict(secret="U" * 40, browser="X" * 40)


@pytest.fixture
def clients(api_environment):
    with api_environment.begin() as db:
        for m in ("turnover", "forms", "forms"):
            db.execute(text(Path(f"database_migrations/react_{m}_v1.sql").read_text()))
    with ExitStack() as stack:

        def make(person=None):
            c = stack.enter_context(TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}))
            if person:
                login(c, person)
            return c

        yield make


def call(c, action, status=200, **params):
    r = c.post(P + action, json=params)
    assert r.status_code == status, (action, r.status_code, r.text[:350])
    if r.headers["content-type"] == "application/json":
        return r.json()
    return r.content


def create(c, doc=DOC):
    f = call(c, "create", doc=doc)["id"]
    call(c, "publish", form=f, revision=1)
    return f


def test_account_free_invites_and_revoke(clients):
    c, admin, g = clients("member"), clients("admin"), clients()
    f = create(c)
    assert call(c, "library")["items"]
    call(c, "link", 403, form=f, audience="anyone")
    call(admin, "external", enabled=True)
    invite = call(c, "link", form=f, audience="anyone", recipient="Guest A", email=True, edit=True)
    ctx = dict(**GUEST, token=invite["token"])
    assert call(c, "qr", form=f, **ctx).startswith(b"\x89PNG")
    r = call(g, "start", **ctx)
    call(g, "start", 403, **dict(ctx, secret="a" * 40))
    call(g, "results", 401, **ctx, form=f)
    args = dict(**ctx, id=r["id"], data=ANS, requestId="save", revision=0)
    call(g, "save", **args)
    call(g, "save", **args)
    call(g, "submit", 409, **args)
    args.update(requestId="go", revision=1, identity={"email": "person@example.test"})
    saved = call(g, "submit", **args)
    assert call(g, "submit", **args) == saved
    assert call(c, "open", form=f)["links"][0]["completed"] == 1
    call(g, "start", 409, **dict(ctx, browser="A" * 40))
    call(g, "start", 403, **dict(ctx, secret="A" * 40), edit=True)
    assert call(g, "start", **ctx, edit=True)["data"]["answers"] == ANS["answers"]
    call(g, "submit", **dict(args, edit=True, revision=2, requestId="revise"))
    call(c, "revoke", form=f, id=invite["id"])
    call(g, "start", 404, **ctx)
    call(c, "link", 422, form=f, audience="anyone", expires="2020-01-01T00:00:00Z")
    assert call(c, "results", form=f)
    assert call(c, "results", form=f, export="pdf").startswith(b"%PDF")


def test_private_assignments_quiz_history_and_turnover(clients):
    from test_turnover_api import complete, AREA

    c, admin, g, other = clients("member"), clients("admin"), clients(), clients("outside")
    call(
        admin,
        "member",
        login="inspector",
        password="fictional-access",
        name="QA Reviewer",
        creator=False,
        area=3,
    )
    g.headers["x-forms-portal"] = "1"
    call(g, "portal", login="inspector", password="fictional-access")
    assert g.get("/api/session").status_code == 401
    assert g.get("/api/workspaces/3/dashboard").status_code == 401
    assert call(g, "library")["user"]["id"] == -1
    call(g, "create", 403, doc=DOC)
    record = c.post(AREA, json=complete()).json()
    call(c, "turnover-grant", member=-1, survey=record["id"], download=True)
    assert call(g, "turnover-view", area=3, survey=record["id"], export="xlsx").startswith(b"PK")
    call(c, "turnover-grant", member=-1, survey=record["id"], revoke=True)
    call(g, "turnover-view", 404, area=3, survey=record["id"])
    assert len(call(c, "turnover-copy")["sections"]) > 2
    f = create(c)
    call(other, "results", 403, form=f)
    call(other, "start", 403, form=f)
    options = dict(form=f, mode="person", people=[-1])
    plan = call(c, "plan", **options)
    call(c, "assign", proof=plan["proof"], **options)
    assert call(c, "plan", **options)["duplicates"] == 1
    job = call(g, "library")["jobs"][0]
    args = dict(form=f, assignment=job["id"])
    r = call(g, "start", **args)
    call(g, "save", **args, id=r["id"], requestId="save", revision=0, data=ANS)
    call(c, "draft", form=f, revision=2, doc=dict(DOC, title="Changed"))
    call(c, "publish", form=f, revision=3)
    assert call(g, "start", **args)["doc"]["title"] == "Team check"
    result = call(g, "submit", **args, id=r["id"], requestId="submit", revision=1, data=ANS)
    assert result["submitted"]
    assert not call(g, "library")["jobs"]
    assert len(call(c, "open", form=f)["history"]) == 2
    call(g, "results", 403, form=f)
    call(c, "grant", form=f, people=[-1], rights=["aggregate"])
    call(g, "results", form=f)
    call(g, "results", 403, form=f, id=result["id"])
    call(g, "results", 403, form=f, export="xlsx")
    call(c, "grant", form=f, people=[-1], rights=["review", "export"])
    assert call(g, "results", form=f, id=result["id"], export="xlsx").startswith(b"PK")
