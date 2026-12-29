"""Only individual reviewers with management authority may remove submissions."""
from test_forms_api import clients, api_environment, private_postgres, react_test_url, call, create, ANS
from test_turnover_api import AREA, MANAGED, complete


def test_turnover_remove_and_restore(clients):
    member, manager, admin, outside = [clients(k) for k in ("member","manager","admin","outside")]
    record = member.post(AREA, json=complete()).json()
    args = dict(action="delete", id=record["id"], version=record["version"])
    assert member.post(AREA, json=args).status_code == 403
    assert member.get(AREA, params={"deleted":1}).status_code == 403
    assert outside.post(AREA, json=args).status_code == 403
    assert manager.post(AREA, json=args).status_code == 200
    assert manager.post(AREA, json=args).status_code == 409
    assert member.get(AREA).json()["total"] == 0
    assert admin.get(MANAGED).json()["counts"]["completed"] == 0
    assert admin.get(MANAGED, params=dict(id=args["id"], export="pdf")).status_code == 404
    assert admin.get(MANAGED, params=dict(deleted=1, export="xlsx")).status_code == 400
    item = admin.get(MANAGED, params=dict(deleted=1)).json()["rows"][0]
    assert "answers" not in item
    assert admin.post(AREA, json=dict(args, action="restore", version=item["version"])).is_success
    restored = member.get(AREA, params=dict(id=args["id"])).json()
    for k in ("notes","answers","template_version","completed_at"):
        assert restored[k] == record[k]


def test_response_removal_scope_and_assignment(clients):
    c, admin, manager = [clients(k) for k in ("member","admin","manager")]
    f = create(admin)
    plan = dict(form=f, mode="person", people=[3])
    call(admin, "assign", proof=call(admin,"plan",**plan)["proof"], **plan)
    job = call(c,"library")["jobs"][0]["id"]
    args = dict(form=f, assignment=job)
    draft = call(c, "start", **args)
    r = call(c,"submit",**args,id=draft["id"],requestId="submit",revision=0,data=ANS)
    action = dict(form=f,id=r["id"],revision=r["revision"])
    call(c,"delete-response",403,**action)
    call(manager,"delete-response",403,**action)
    call(admin,"grant", form=f,people=[2],rights=["aggregate"],regional=True)
    call(manager,"deleted",403,form=f)
    call(manager,"delete-response",403,**action)
    call(admin,"grant", form=f,people=[2],rights=["review"],regional=True)
    call(manager,"delete-response",**action)
    call(admin,"delete-response",409,**action)
    call(admin,"results",404,form=f,id=r["id"],export="xlsx")
    call(c,"mine",404,assignment=job)
    assert call(c,"library")["jobs"][0]["id"] == job
    t=call(admin,"results",form=f)["totals"]
    assert t["submissions"] == 0 and t["outstanding"] == 1
    item=call(admin,"deleted",form=f)["items"][0]
    assert "data" not in item
    call(admin,"restore-response",form=f,id=item["id"],revision=item["revision"])
    assert not call(c,"library")["jobs"]
    assert call(admin,"results",form=f)["totals"]["completed"] == 1
    assert call(admin,"results",form=f,id=item["id"],export="xlsx").startswith(b"PK")
    call(admin,"delete-response",form=f,id=item["id"],revision=item["revision"]+1)
    call(c,"start",**args)
    call(admin,"restore-response",409,form=f,id=item["id"],revision=item["revision"]+2)


def test_manage_submissions_browser(clients, monkeypatch):
    from test_react_api_postgres import run_browser_workflow
    c, manager = clients("member"), clients("manager")
    assert c.post(AREA, json=complete()).is_success
    f = create(manager)
    draft = call(manager, "start", form=f)
    call(manager, "submit", form=f, id=draft["id"], revision=0, requestId="ok", data=ANS)
    run_browser_workflow(monkeypatch, "manage_submissions.cjs")


def test_deleted_guest_photo_and_invitation(clients):
    from io import BytesIO
    import json
    from urllib.parse import quote
    from PIL import Image
    from test_forms_api import GUEST, P

    admin, guest = clients("admin"), clients()
    call(admin, "external", enabled=True)
    form = create(admin, dict(title="Inspection", sections=[dict(id="s",title="Evidence",questions=[
        dict(id="pic", type="photo", text="Photograph", required=True)
    ])]))
    link = call(admin, "link", form=form, audience="anyone", recipient="Fiction")
    ctx = dict(GUEST, token=link["token"])
    ctx["id"] = call(guest,"start",**ctx)["id"]
    blob = BytesIO()
    Image.new("RGB", (40,40), "green").save(blob,"JPEG")
    upload = guest.post(P+"upload", content=blob.getvalue(),
                        headers={"X-Form-Data":quote(json.dumps(dict(ctx,name="photo.jpg")))})
    assert upload.is_success
    file = upload.json()
    path = P+"file/"+file["id"]
    r = call(guest,"submit",**ctx,data=dict(answers=dict(pic=[file])),revision=0,requestId="photo")
    assert admin.get(path).is_success
    args = dict(form=form,id=r["id"])
    call(admin,"delete-response",**args,revision=r["revision"])
    assert admin.get(path).status_code == 404
    assert call(admin,"open",form=form)["links"][0]["completed"] == 0
    call(admin,"restore-response",**args,revision=r["revision"]+1)
    assert admin.get(path).is_success
    assert call(admin,"open",form=form)["links"][0]["completed"] == 1
