"""New site inspection behavior in disposable, socket-only PostgreSQL workspaces."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from sqlalchemy import text
from starlette.testclient import TestClient

from src.react_api import create_app
from test_asm_ownership import confirm, enroll, login, ORIGIN
from test_react_api_postgres import api_environment, private_postgres, react_test_url

MIGRATION = Path("database_migrations/react_turnover_v1.sql").read_text()
AREA = "/api/workspaces/3/turnover"
OTHER = "/api/workspaces/4/turnover"
MANAGED = "/api/managed-turnover"
# The source form is intentionally sparse and does not follow the walkthrough order.
ORDER = [*range(1, 11), 46, 11, 45, *range(12, 40), 41, 43, 47, 48, 49, 50]
COUNTS = {12, 13, 29, 39, 41, 43}
HIDDEN = {4, 5, 6, 8, 9, 16, 18, 21, 23, 33, 35, 37, 46}


def uid():
    return str(uuid4())


def complete(number="00101"):
    answers = {str(i): 0 if i in COUNTS else "Yes" for i in ORDER}
    overrides = {1: number, 2: "23 Fiction Road", 3: "Franchise", 8: "External", 9: "Large",
                 10: "Outside", 11: "NuCO2", 16: "Front", 18: "Right", 19: "Rock", 21: "Started",
                 23: "Quick Serve", 30: "Roof", 33: "Inspection", 35: "Permits", 37: "Pumping"}
    answers.update({str(k): v for k, v in overrides.items()})
    return dict(id=uid(), request_id=uid(), version=0, action="complete", store_id=None, section=6,
                survey_date="2028-02-29", survey_type="Changeover", city="Mentor", state="OH",
                answers=answers, notes={str(i): f"Inspection note {i}" for i in ORDER})


def corporate(number="00007"):
    data = complete(number)
    data["survey_type"] = "New to Industry"
    data["answers"].update({str(k): "No" for k in [7, 15, 17, 20, 22, 32, 34, 36]})
    data["answers"].update({"10": "Inside", "3": "Corporate"})
    return data


@pytest.fixture
def clients(api_environment):
    with api_environment.begin() as db:
        for _ in range(2):
            db.execute(text(MIGRATION))
        db.execute(text("update fp_member.stores set address='23 Fiction Road', city='Mentor', state='OH'"))
    with ExitStack() as stack:
        def make(user):
            client = stack.enter_context(TestClient(create_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}))
            login(client, user)
            return client
        yield make


def posted(client, data, path=AREA):
    response = client.post(path, json=data)
    assert response.is_success, response.text
    return response.json()


def test_turnover_store_match_changes_before_first_save(api_environment, clients):
    c = clients("member")
    store = c.get(AREA, params=dict(lookup="00101")).json()["store"]
    draft = dict(complete(), action="save", store_id=store["id"])
    with api_environment.begin() as db:
        db.execute(text("update fp_member.stores set active=false where id=1"))
    stale = c.post(AREA, json=draft)
    assert stale.status_code == 422 and "Keep the entered address" in stale.json()["error"]
    with api_environment.begin() as db:
        db.execute(text("update fp_member.stores set active=true where id=1"))
        db.execute(text("""insert into fp_member.stores(store_number,active,created_at,updated_at)
                           values ('0101',true,now(),now())"""))
    assert c.get(AREA, params=dict(lookup="00101")).status_code == 409
    assert c.post(AREA, json=draft).status_code == 422
    assert c.get(AREA).json()["total"] == 0
    saved = posted(c, dict(draft, store_id=None, request_id=uid()))
    assert saved["store_id"] is None and saved["address"] == store["address"]
    assert saved["answers"] == draft["answers"] and saved["notes"] == draft["notes"]
    assert c.get(AREA).json()["total"] == 1


def test_turnover_manual_creation_revision_link_and_snapshot(api_environment, clients):
    c = clients("member")
    assert c.get(AREA, params=dict(lookup="00007")).json() == {"store": None}
    data = corporate()
    row = posted(c, data)
    assert posted(c, data) == row  # Lost acknowledgement, no duplicate creation.
    assert row["answered"] == row["applicable"] == 34
    assert row["completed_at"] and row["surveyed_by"] == row["workspace_id"] == 3
    assert row["answers"]["24"] == "Yes" and row["answers"]["26"] == "Yes"
    assert all(str(i) not in row["answers"] and str(i) not in row["notes"] for i in HIDDEN)
    assert all(row["answers"][str(i)] == 0 for i in COUNTS)
    assert c.post(AREA, json=dict(data, version=1, request_id=uid())).status_code == 409
    assert c.get(AREA, params=dict(number="00007")).json()["total"] == 1
    with api_environment.begin() as db:
        assert db.scalar(text("select count(*) from fp_member.stores")) == 1
        assert db.scalar(text("select count(*) from fp_outside.turnover_surveys")) == 0
        db.execute(text("""insert into fp_member.stores(store_number,address,active,created_at,updated_at)
                            values ('7','Changed address',true,now(),now())"""))
    store = c.get(AREA, params=dict(lookup="00007")).json()["store"]
    assert store["address"] == "Changed address"
    link = dict(action="link", id=row["id"], request_id=uid(), version=1, store_id=store["id"])
    linked = posted(c, link)
    assert linked["store_id"] == store["id"] and linked["version"] == 2
    assert linked["address"] == "23 Fiction Road" and linked["completed_at"] == row["completed_at"]
    assert c.post(AREA, json=dict(link, request_id=uid(), version=2)).status_code == 409
    revision = posted(c, dict(action="revise", id=uid(), source_id=row["id"], request_id=uid(), version=0))
    assert revision["answers"] == row["answers"] and revision["status"] == "draft"
    data["answers"]["12"] = 12
    updated = posted(c, dict(data, id=revision["id"], store_id=store["id"], version=1, request_id=uid()))
    assert updated["source_id"] == row["id"] and updated["answers"]["12"] == 12
    posted(c, corporate())
    assert c.get(AREA, params=dict(id=row["id"])).json() == linked
    page = c.get(AREA, params=dict(number="00007", limit=2, offset=2)).json()
    assert page["total"] == 3 and len(page["rows"]) == 1 and "answers" not in page["rows"][0]
    with api_environment.begin() as db:
        db.execute(text(MIGRATION))
        assert db.scalar(text("select count(*) from fp_member.turnover_surveys")) == 3


def test_turnover_all_questions_and_filtered_exports(clients, api_environment):
    c = clients("member")
    store = c.get(AREA, params=dict(lookup="00101")).json()["store"]
    assert store == dict(id=1, address="23 Fiction Road", city="Mentor", state="OH")
    with api_environment.begin() as db:
        db.execute(text("update fp_member.stores set store_number='Store #00101' where id=1"))
    assert c.get(AREA, params=dict(lookup="00101")).json()["store"] == store
    data = dict(complete(), store_id=1)
    row = posted(c, data)
    assert row["answered"] == row["applicable"] == 47
    assert row["answers"] == data["answers"] and row["notes"] == data["notes"]
    with api_environment.connect() as db:
        stored = db.execute(text("select * from fp_member.turnover_surveys")).mappings().one()
    assert stored["answers"] == row["answers"] and stored["notes"] == row["notes"]
    file = c.get(AREA, params={"id": row["id"], "export": "xlsx"})
    assert 'Store_00101_Changeover_Survey_2028-02-29.xlsx' in file.headers["content-disposition"]
    sheet = load_workbook(BytesIO(file.content)).active
    assert sheet["B1"].value.date() == stored["survey_date"] and sheet["B2"].value == stored["survey_type"]
    assert [r[0] for r in sheet.iter_rows(min_row=4, values_only=True)] == ORDER
    for i, key in enumerate(ORDER, 4):
        assert sheet[f"C{i}"].value == stored["answers"][str(key)]
        assert sheet[f"D{i}"].value == stored["notes"][str(key)]
    pdf = c.get(AREA, params={"id": row["id"], "export": "pdf"})
    assert pdf.content.startswith(b"%PDF")
    posted(c, dict(corporate(), survey_date="2027-10-01"))
    params = dict(q="mentor", type="Changeover", to="2028-02-29", limit=1, offset=1)
    assert c.get(AREA, params=params).json()["total"] == 1
    # Exports cover filtered records independent of on-screen pagination.
    merged = c.get(AREA, params={**params, "export": "xlsx"})
    report = load_workbook(BytesIO(merged.content))
    assert report["Surveys"].max_row == 2 and report["Notes"].max_row == 48
    assert report["Surveys"]["A2"].value == "00101"
    assert report["Surveys"][2][-1].value == 1
    assert [v.value for v in report["Surveys"][2][10:-1]] == [stored["answers"][str(i)] for i in ORDER]
    assert [r[5] for r in report["Notes"].iter_rows(min_row=2, values_only=True)] == [
        stored["notes"][str(i)] for i in ORDER]


def test_turnover_draft_resume_validation_and_stale_answers(clients):
    c = clients("member")
    data = dict(complete(), action="save", section=3, survey_date="", survey_type="")
    data["answers"]["1"] = "00"
    row = posted(c, data)
    assert row["answered"] == 46 and row["section"] == 3 and row["survey_date"] is None
    assert c.get(AREA, params={"export": "xlsx"}).is_success
    assert c.get(AREA, params={"export": "pdf", "id": row["id"]}).status_code == 400
    assert c.post(AREA, json=dict(data, version=1, action="complete", request_id=uid())).status_code == 400
    fresh = clients("member")
    assert fresh.get(AREA, params=dict(id=row["id"])).json() == row
    changed = dict(corporate(), id=row["id"], version=1, action="save")
    for key, value in [("1", 101), ("1", "12x45"), ("1", "000001"), ("12", -1), ("29", 2.7),
                       ("13", False), ("50", "Maybe"), ("40", "No")]:
        invalid = dict(changed, answers={**changed["answers"], key: value})
        assert fresh.post(AREA, json=invalid).status_code == 400
    changed["answers"].pop("12")
    revised = posted(fresh, changed)
    assert revised["answered"] == 33 and revised["applicable"] == 34
    assert "46" not in revised["answers"] and "46" not in revised["notes"]
    assert c.post(AREA, json=dict(changed, request_id=uid())).status_code == 409
    assert c.post(AREA, json=dict(changed, version=2, action="complete", request_id=uid())).status_code == 400
    assert c.get(AREA, params=dict(id=row["id"])).json() == revised


def test_turnover_scope_live_promotion_and_preferences(clients, api_environment):
    with api_environment.begin() as db:
        db.execute(text("alter table public.app_users add column updated_at timestamp"))
    c, m, a, other = [clients(user) for user in ("member", "manager", "admin", "outside")]
    done = posted(c, corporate())
    draft = posted(c, dict(complete(), action="save"))
    posted(other, complete("00999"), OTHER)
    assert c.get(MANAGED).status_code == 403
    assert c.get(OTHER, params=dict(id=done["id"])).status_code == 403
    assert m.get(OTHER).status_code == 403
    assert m.get(MANAGED, params=dict(asm=4)).status_code == 403
    assert m.post(AREA, json=corporate()).status_code == 403
    for base in (MANAGED, AREA):
        page = m.get(base).json()
        assert not page["editable"] and page["total"] == 1
        assert page["counts"] == dict(draft=1, completed=1, nti=1, changeover=0)
        assert m.get(base, params=dict(number="12345")).json()["counts"]["draft"] == 1
        for extra in ({}, {"export": "pdf"}, {"export": "xlsx"}):
            assert m.get(base, params=dict(id=draft["id"], **extra)).status_code == 404
            assert m.get(base, params=dict(id=done["id"], **extra)).is_success
        assert m.get(base, params=dict(status="draft")).json()["total"] == 0
    assert a.get(MANAGED, params=dict(region=2)).json()["total"] == 1
    assert a.get(MANAGED, params=dict(manager=2)).json()["total"] == 1
    for member, role, parent in ((4, "Manager", None), (3, "User", 4)):
        assert a.post(f"/api/admin/accounts/{member}",
                      json=dict(action="access", role=role, manager_id=parent)).is_success
    assert m.get(MANAGED).json()["total"] == 0
    assert m.get(MANAGED, params=dict(id=done["id"], export="xlsx")).status_code == 404
    assert m.get(AREA).status_code == 403
    assert other.get(MANAGED).json()["rows"][0]["id"] == done["id"]
    assert a.get(MANAGED, params=dict(manager=4, asm=3)).json()["total"] == 1
    assert other.get(MANAGED, params=dict(id=draft["id"])).status_code == 404
    assert c.get(AREA, params=dict(id=draft["id"])).json()["id"] == draft["id"]
    assert c.post("/api/my-modules", json={"module": "New Site Turnover Survey",
                                           "enabled": False, "previous": []}).is_success
    assert c.get(AREA).status_code == 403
    assert c.post(AREA, json=corporate()).status_code == 403
    assert other.get(MANAGED).json()["total"] == 1


def test_turnover_transfer_preserves_original(clients, api_environment):
    enroll(api_environment)
    with api_environment.begin() as db:
        db.execute(text(MIGRATION))
    c = clients("member")
    other = clients("outside")
    row = posted(c, dict(complete("04201"), store_id=2))
    batch = confirm(c, "/api/workspaces/3", "transfer", ids=[2], recipient=4)["batch"]
    confirm(other, "/api/workspaces/4", "accept", batch=batch)
    assert other.get(OTHER, params=dict(lookup="04201")).json()["store"] is not None
    assert c.get(AREA, params=dict(lookup="04201")).json()["store"] is None
    assert c.get(AREA, params=dict(id=row["id"])).json() == row
    assert other.get(OTHER, params=dict(id=row["id"])).status_code == 404
    assert other.get(OTHER).json()["total"] == 0


def test_turnover_simultaneous_retries_and_stale_writes(clients):
    one, two, outside = clients("member"), clients("member"), clients("outside")
    data = dict(complete(), action="save")
    barrier = Barrier(3)

    def submit(entry):
        client, payload, path = entry
        barrier.wait(timeout=10)
        return client.post(path, json=payload)

    with ThreadPoolExecutor(max_workers=3) as pool:
        first = list(pool.map(submit, [(one, data, AREA), (two, data, AREA),
                                       (outside, complete(), OTHER)]))
        assert all(r.is_success for r in first)
        assert first[0].json() == first[1].json() and first[2].json()["workspace_id"] == 4
        payload = dict(data, action="complete", version=1, request_id=uid())
        attempts = list(pool.map(submit, [(one, payload, AREA), (two, payload, AREA),
                                          (outside, corporate(), OTHER)]))
        assert all(r.is_success for r in attempts)
        assert attempts[0].json() == attempts[1].json()
        assert one.get(AREA).json()["total"] == 1
        assert outside.get(OTHER).json()["total"] == 2
        draft = posted(one, dict(complete(), action="save"))
        assert one.post(AREA, json=dict(draft, action="save", request_id=payload["request_id"])).status_code == 409
        edits = dict(data, id=draft["id"], version=1)
        mutations = list(pool.map(submit, [(one, dict(edits, notes={"1": "A"}, request_id=uid()), AREA),
                                           (two, dict(edits, notes={"1": "B"}, request_id=uid()), AREA),
                                           (outside, corporate(), OTHER)]))
        assert sorted(r.status_code for r in mutations) == [200, 200, 409]
        winner = next(r for r in mutations[:2] if r.is_success)
        assert one.get(AREA, params=dict(id=draft["id"])).json() == winner.json()


def test_turnover_admin_template_versions_and_restore(clients, api_environment, private_postgres, tmp_path):
    """Publish a form and restore a separate disposable database with both versions."""
    import subprocess
    from copy import deepcopy
    from sqlalchemy import create_engine

    path = "/api/turnover-template"
    c, admin, manager = clients("member"), clients("admin"), clients("manager")
    for uid_, who in ((1, admin), (2, manager)):
        landing = who.get(f"/api/workspaces/{uid_}/turnover?template=1").json()
        assert landing["rows"] == [] and landing["template"]["version"] == 1 and not landing["editable"]
    with api_environment.begin() as db:
        db.execute(text("alter table fp_outside.turnover_surveys rename to temporarily_unavailable"))
    assert admin.get(MANAGED).status_code == 503
    with api_environment.begin() as db:
        db.execute(text("alter table fp_outside.temporarily_unavailable rename to turnover_surveys"))
    for who in (c, manager):
        assert who.get(path).status_code == who.post(path, json={}).status_code == 403
    form = admin.get(path).json()
    old = complete()
    draft = posted(c, dict(old, action="save"))
    assert draft["template"] == form and form["version"] == 1
    edited = deepcopy(form)
    edited["sections"][0]["questions"][2]["text"] = "Which operating model applies?"
    edited["sections"][1]["questions"].append(dict(id="51", type="choice", text="Fence?",
                                                   options=["Yes", "No"]))
    edited["order"].append("51")
    edited["sections"][2]["questions"] = [q for q in edited["sections"][2]["questions"] if q["id"] != "50"]
    edited["order"].remove("50")
    for key in ("1", "2", "3", "7"):
        invalid = deepcopy(edited)
        for section in invalid["sections"]:
            section["questions"] = [q for q in section["questions"] if q["id"] != key]
        invalid["order"].remove(key)
        assert admin.post(path, json=invalid).status_code == 400
    published = admin.post(path, json=edited).json()
    assert published["version"] == 2 and published["next_id"] == 52
    assert admin.post(path, json=edited).status_code == 409
    reuse = deepcopy(published)
    reuse["sections"][2]["questions"].append(dict(id="50", text="Changed", type="quantity"))
    reuse["order"].append("50")
    assert admin.post(path, json=reuse).status_code == 400
    assert c.get(AREA, params=dict(template=1)).json()["template"] == published
    assert c.post(AREA, json=dict(complete(), template_version=3)).status_code == 409
    assert c.get(AREA, params=dict(id=old["id"])).json() == draft
    v1 = posted(c, dict(old, version=1, request_id=uid()))
    assert v1["template"] == form
    revision = posted(c, dict(action="revise", version=0, id=uid(), request_id=uid(), source_id=v1["id"]))
    assert revision["template"] == form
    later = dict(complete(), template_version=2)
    assert c.post(AREA, json=later).status_code == 400
    del later["answers"]["50"], later["notes"]["50"]
    later["answers"]["51"] = "No"
    v2 = posted(c, later)
    assert v2["template"] == published and v2["answers"]["51"] == "No"
    assert manager.get(MANAGED, params=dict(id=v1["id"])).json()["template"] == form
    assert manager.get(MANAGED, params=dict(id=v2["id"])).json()["template"] == published

    if private_postgres is None:
        return  # External database fixtures must never be used for restoration exercises.
    dbname = "restore_" + uuid4().hex
    socket = ["-h", str(private_postgres), "-p", "5432"]
    archive = tmp_path / "survey.dump"
    subprocess.run(["pg_dump", *socket, "-Fc", "-f", archive, api_environment.url.database], check=True)
    subprocess.run(["createdb", *socket, dbname], check=True)
    restored = create_engine(api_environment.url.set(database=dbname))
    try:
        subprocess.run(["pg_restore", *socket, "-e", "-d", dbname, archive], check=True)
        with api_environment.connect() as source, restored.begin() as copy:
            copy.execute(text(MIGRATION))
            for table, key in (("fp_member.turnover_surveys", "id"), ("public.react_turnover_templates", "version")):
                query = text(f"select * from {table} order by {key}")
                assert source.execute(query).all() == copy.execute(query).all()
    finally:
        restored.dispose()
        subprocess.run(["dropdb", *socket, dbname], check=True)


def test_turnover_template_preview_reorder_types_optional_and_historical_files(clients, api_environment):
    from copy import deepcopy

    from pypdf import PdfReader

    c, admin, manager = clients("member"), clients("admin"), clients("manager")
    path = "/api/turnover-template"
    preview = path + "?preview=1"
    form = admin.get(path).json()
    form["sections"][1]["questions"][0]["text"] = "Tree count at turnover"
    v2 = posted(admin, form, path)
    old = posted(c, dict(complete(), template_version=2))
    existing_draft = posted(c, dict(complete(), template_version=2, action="save"))

    def exported(identifier):
        xlsx = manager.get(MANAGED, params=dict(id=identifier, export="xlsx"))
        pdf = manager.get(MANAGED, params=dict(id=identifier, export="pdf"))
        assert xlsx.is_success and pdf.is_success
        sheet = load_workbook(BytesIO(xlsx.content)).active
        return list(sheet.values), [page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages]

    original = exported(old["id"])
    assert original[0][16][1:3] == ("Tree count at turnover", 0)
    assert "Tree count at turnover" in " ".join(original[1])

    def question(form, key):
        return next(q for section in form["sections"] for q in section["questions"] if q["id"] == key)

    # Check cross-section moves, a within-section reorder, two response format
    # changes, edited options, a changed trigger and an explicitly cleared trigger.
    next_form = deepcopy(v2)
    grounds, exterior = (next_form["sections"][i]["questions"] for i in (1, 2))
    exterior.append(grounds.pop(0))
    grounds[0], grounds[1] = grounds[1], grounds[0]
    next_form["order"].remove("12")
    next_form["order"].append("12")
    question(next_form, "12").update(type="text", text="Describe the trees")
    question(next_form, "13").update(type="choice", options=["Mature", "Young"], required=False)
    question(next_form, "50").update(type="quantity", text="Backflow count", required=False)
    question(next_form, "10")["options"] = ["Inside", "Exterior"]
    question(next_form, "46")["when"] = ["10", "Exterior"]
    question(next_form, "16")["when"] = None
    exterior.append(dict(id="51", type="text", text="Access instructions", when=["3", "Franchise"]))
    next_form["order"].append("51")
    assert c.post(preview, json=next_form).status_code == manager.post(preview, json=next_form).status_code == 403
    assert admin.post(path + "?preview=0", json=next_form).status_code == 400
    for key, change in (
        ("1", {"type": "text"}), ("2", {"required": False}), ("4", {"required": 0}),
        ("10", {"type": "quantity"}), ("10", {"options": ["Inside", "Outside"]}),
        ("3", {"options": ["Corporate", "Other"]}), ("3", {"when": ["4", "Yes"]}),
        ("46", {"when": ["4", "Yes"]}), ("46", {"when": ["10"]}),
        ("46", {"when": ["10", "Gone"]}), ("51", {"when": ["51", "Yes"]}),
    ):
        invalid = deepcopy(next_form)
        question(invalid, key).update(change)
        for action in (preview, path):
            assert admin.post(action, json=invalid).status_code == 400
    invalid = deepcopy(next_form)
    invalid["sections"][1]["questions"].insert(0, invalid["sections"][0]["questions"].pop(1))
    assert admin.post(path, json=invalid).status_code == 400
    candidate = posted(admin, next_form, preview)
    assert candidate["version"] == 3 and candidate["order"][-2:] == ["12", "51"]
    assert [q["id"] for q in candidate["sections"][1]["questions"][:2]] == ["14", "13"]
    assert "when" not in question(candidate, "16") and "options" not in question(candidate, "50")
    assert admin.get(path).json() == v2 and c.get(AREA, params={"template": 1}).json()["template"] == v2
    with api_environment.connect() as db:
        assert db.scalar(text("select count(*) from public.react_turnover_templates")) == 1
        assert db.scalar(text("select count(*) from fp_member.turnover_surveys")) == 2
    assert posted(admin, next_form, path) == candidate
    assert admin.post(preview, json=next_form).status_code == 409

    fresh = dict(complete(), template_version=3)
    fresh["answers"].update({"12": "Young elms", "10": "Exterior", "51": "Use the east gate"})
    del fresh["answers"]["13"], fresh["answers"]["50"]
    for key, invalid_value in [("12", 0), ("12", "a"*501), ("13", "Wrong"), ("46", ""),
                               ("50", -1), ("51", "   ")]:
        invalid = dict(fresh, answers={**fresh["answers"], key: invalid_value})
        assert c.post(AREA, json=invalid).status_code == 400
    row = posted(c, fresh)
    assert row["answered"] == row["applicable"] == 46 and "13" not in row["answers"]
    assert row["notes"]["13"] == "Inspection note 13"
    edit = dict(fresh, id=uid(), request_id=uid())
    edit["answers"].update({"13": "Mature", "50": 0, "10": "Inside", "51": "A"*500})
    changed = posted(c, edit)
    assert changed["answered"] == changed["applicable"] == 45
    assert "46" not in changed["answers"] and "46" not in changed["notes"]
    assert changed["answers"]["50"] == 0 and changed["answers"]["13"] == "Mature"
    assert len(changed["answers"]["51"]) == 500
    new_sheet, new_pdf = exported(row["id"])
    assert new_sheet[-2][0:3] == (12, "Describe the trees", "Young elms")
    assert new_sheet[-1][0:3] == (51, "Access instructions", "Use the east gate")
    assert "Young elms" in " ".join(new_pdf)
    assert exported(old["id"]) == original
    assert c.get(AREA, params=dict(id=existing_draft["id"])).json() == existing_draft
