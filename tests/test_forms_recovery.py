"""Recover fictional Forms records on two databases in one socket-only cluster."""

from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from urllib.parse import quote
from uuid import uuid4

from PIL import Image
import pytest
from sqlalchemy import create_engine, inspect, text
from starlette.testclient import TestClient

from src.react_api import create_app
from test_asm_ownership import login
from test_forms_api import (
    ANS,
    DOC,
    GUEST,
    ORIGIN,
    P,
    api_environment,
    call,
    clients,
    create,
    private_postgres,
    react_test_url,
)


def snapshot(db):
    """Include bytea, JSON, timestamp and relationship columns in every Forms table."""
    tables = inspect(db).get_table_names(schema="public")
    return {
        name: db.execute(text(f'select to_jsonb(t)::text as record from public."{name}" t order by record'))
        .scalars()
        .all()
        for name in tables
        if name.startswith("fa_") and name.isidentifier()
    }


@pytest.mark.skipif(
    os.getenv("FIELD_PLANNER_DISPOSABLE_POSTGRES") != "1",
    reason="Recovery uses only a pytest-created Unix socket cluster.",
)
def test_forms_backup_restore_and_replay(private_postgres, api_environment, clients, tmp_path, monkeypatch):
    url = api_environment.url
    assert private_postgres and not url.host and url.query["host"] == private_postgres
    assert url.database.startswith("fixture_")
    owner, admin, member, guest = clients("manager"), clients("admin"), clients("member"), clients()
    doc = deepcopy(DOC)
    doc["sections"][0]["questions"].append(dict(id="pic", type="photo", text="Unit photograph"))
    form = create(owner, doc)

    call(admin, "external", enabled=True)
    unused = call(owner, "link", form=form, audience="anyone")
    call(owner, "revoke", form=form, id=unused["id"])
    invite = call(owner, "link", form=form, audience="anyone", recipient="Fictional guest", edit=True)
    ctx = dict(GUEST, token=invite["token"])
    response = call(guest, "start", **ctx)
    image = BytesIO()
    Image.new("RGB", (64, 64), "blue").save(image, "PNG")
    header = quote(json.dumps(dict(ctx, id=response["id"], name="unit.png")))
    upload = guest.post(P + "upload", content=image.getvalue(), headers={"X-Form-Data": header})
    assert upload.status_code == 200
    photo = upload.json()
    data = dict(answers=dict(ANS["answers"], pic=[photo]), notes={"pic": "Unit four"})
    args = dict(ctx, id=response["id"], data=data, requestId="send", revision=0)
    receipt = call(guest, "submit", **args)
    path = P + "file/" + photo["id"]
    evidence = owner.get(path)
    assert evidence.status_code == 200 and evidence.content.startswith(b"\xff\xd8")

    plan = dict(form=form, mode="person", people=[3])
    call(owner, "assign", proof=call(owner, "plan", **plan)["proof"], **plan)
    job = dict(form=form, assignment=call(member, "library")["jobs"][0]["id"])
    draft = call(member, "start", **job)
    call(
        member,
        "save",
        **job,
        id=draft["id"],
        requestId="save",
        revision=0,
        data={"answers": {"q0": "Unfinished"}},
    )
    call(owner, "draft", form=form, revision=2, doc=dict(doc, title="Revised"))
    call(owner, "publish", form=form, revision=3)
    with api_environment.connect() as source:
        expected = snapshot(source)
    for table, count in (
        ("fa_responses", 2),
        ("fa_links", 2),
        ("fa_files", 1),
        ("fa_assignments", 1),
        ("fa_versions", 2),
    ):
        assert len(expected[table]) == count

    database = "restore_" + uuid4().hex
    socket = ["-h", private_postgres, "-p", "5432"]
    archive = tmp_path / "fictional-forms.dump"
    restored_url = url.set(database=database)
    restored = create_engine(restored_url)
    subprocess.run(["pg_dump", *socket, "-Fc", "-f", archive, url.database], check=True)
    subprocess.run(["createdb", *socket, database], check=True)
    try:
        subprocess.run(
            ["pg_restore", *socket, "--exit-on-error", "--single-transaction", "-d", database, archive],
            check=True,
        )
        with restored.begin() as copy:
            assert snapshot(copy) == expected
            copy.execute(text(Path("database_migrations/react_forms_v1.sql").read_text()))
            assert snapshot(copy) == expected

        # Exercise the restored records through a new application instance.
        monkeypatch.setenv("FIELD_PLANNER_API_DATABASE_URL", str(restored_url))

        def reopen():
            return TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN})

        with reopen() as reviewer, reopen() as respondent, reopen() as visitor:
            login(reviewer, "manager")
            login(respondent, "member")
            assert reviewer.get(path).content == evidence.content
            assert visitor.get(path).status_code == 401
            assert respondent.get(path).status_code == 403
            call(visitor, "start", 404, token=unused["token"], **GUEST)
            assert call(visitor, "submit", **args) == receipt
            edited = call(visitor, "start", edit=True, **ctx)
            assert edited["data"]["notes"]["pic"] == "Unit four"
            assert edited["doc"]["title"] == doc["title"]
            resumed = call(respondent, "start", **job)
            assert resumed["id"] == draft["id"] and resumed["doc"]["title"] == doc["title"]
            assert resumed["data"]["answers"] == {"q0": "Unfinished"}
            call(respondent, "submit", **job, id=draft["id"], revision=1, requestId="finish", data=ANS)
            assert not call(respondent, "library")["jobs"]
        with restored.connect() as copy:
            assert copy.scalar(text("select count(*) from public.fa_responses where status='submitted'")) == 2
        with api_environment.connect() as source:
            assert snapshot(source) == expected
    finally:
        restored.dispose()
        subprocess.run(["dropdb", *socket, database], check=True)
