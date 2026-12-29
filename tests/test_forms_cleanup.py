"""Fictional admin cleanup, access boundaries and rollback on disposable PostgreSQL."""
from sqlalchemy import text
from test_forms_api import clients, api_environment, private_postgres, react_test_url, call, create, ANS, DOC
from test_turnover_api import AREA, MANAGED, complete
from test_forms_catalog import listing, propose


def submit(c, form):
    draft = call(c, "start", form=form)
    return call(c, "submit", form=form, id=draft["id"], data=ANS, revision=0, requestId="save")


def seed(db, response):
    db.execute(text("""insert into public.fa_files(id,response_id,name,mime,content,attached)
        values(:r,:r,'unit.jpg','image/jpeg',decode('abcdef','hex'),true)"""), dict(r=response))
    db.execute(text("""insert into public.fa_edits(response_id,revision,snapshot)
        values(:r,0,'{}')"""), dict(r=response))
    db.execute(text("insert into public.fa_followups values(:r,3,15)"), dict(r=response))


def test_archived_cleanup(clients, api_environment, monkeypatch):
    admin, member, manager = (clients(n) for n in ("admin", "member", "manager"))
    f, keep = create(admin), create(admin)
    call(admin, "purge-preview", 409, form=f)
    listing(admin, f, "share")
    copy_id = call(member, "reuse", form=f, version=1)["id"]
    r, other = submit(admin, f), submit(admin, keep)
    call(admin, "link", form=f, audience="authenticated")
    plan = dict(form=f, mode="person", people=[3])
    call(admin, "assign", proof=call(admin, "plan", **plan)["proof"], **plan)
    call(admin, "grant", form=f, people=[2,3], rights=["review","retire"])
    call(admin, "state", form=f, state="archive")
    for outsider in (manager, member):
        call(outsider, "purge-preview", 403, form=f)
        call(outsider, "purge-form", 403, form=f, confirm="DELETE", target=f)
    stale = call(admin, "purge-preview", form=f)
    with api_environment.begin() as db:
        for rid in (r["id"], other["id"]):
            seed(db, rid)
        db.execute(text("""insert into public.fa_membership(id,form_id,issuer,version,settings)
                      values('plan',:f,1,1,'{}')"""), dict(f=f))
        db.execute(text("insert into public.fa_membership_history(assignment_id,membership,snapshot) values('old','plan','{}')"))
        db.execute(text("insert into public.fa_favorites(form_id,actor) values(:f,2)"), dict(f=f))
    args = dict(form=f, target=f, confirm="DELETE")
    call(admin,"purge-form",409,preview=stale,**args)
    info = call(admin, "purge-preview", form=f)
    assert info["bytes"] == 3 and info["files"] == info["submitted"] == info["assignments"] == info["links"] == 1
    call(admin, "purge-form", 409, preview=info, **dict(args, target=keep))
    call(admin, "purge-form", 409, preview=info, **dict(args, confirm=""))
    from src import forms_cleanup
    with monkeypatch.context() as patch:
        def interrupted(*args):
            raise ValueError("interrupted")
        patch.setattr(forms_cleanup, "remove_responses", interrupted)
        call(admin, "purge-form", 422, preview=info, **args)
    with api_environment.begin() as db:
        assert not db.scalar(text("select count(*) from public.app_metadata where metadata_key like 'forms.purge.%'"))
    call(admin, "purge-form", preview=info, **args)
    call(admin, "purge-form", 404, preview=info, **args)
    call(admin, "open", 404, form=f)
    assert call(member, "open", form=copy_id)["doc"]["sections"] == DOC["sections"]
    assert call(admin,"results",form=keep)["totals"]["submissions"] == 1
    with api_environment.connect() as db:
        for table in ("fa_files","fa_followups","fa_edits"):
            assert db.scalars(text(f"select response_id from public.{table}")).all() == [other["id"]]
        assert not db.scalar(text("select count(*) from public.fa_membership_history"))
        assert db.scalar(text("select count(*) from public.app_metadata where metadata_key like 'forms.purge.%'")) == 1


def test_authorized_admin_only(clients, api_environment):
    with api_environment.begin() as db:
        db.execute(text("update public.app_users set manager_user_id=1 where id=2"))
    admin, owner = clients("admin"), clients("member")
    f = create(owner)
    call(owner,"state",form=f,state="archive")
    call(admin,"purge-preview",403,form=f)
    call(owner,"grant",form=f,people=[1],rights=["review"])
    call(admin,"purge-preview",403,form=f)
    call(owner,"grant",form=f,people=[1],rights=["retire","review"])
    info = call(admin,"purge-preview",form=f)
    call(owner,"state",form=f,state="restore")
    call(admin,"purge-form",409,form=f,confirm="DELETE",target=f,preview=info)
    call(owner,"state",form=f,state="archive")
    call(admin,"purge-form",409,form=f,confirm="DELETE",target=f,preview=info)
    pending = create(admin)
    propose(admin, pending)
    call(admin, "state", form=pending, state="archive")
    call(admin, "purge-preview", 409, form=pending)
    locked = create(admin)
    call(admin, "state", form=locked, state="archive")
    call(admin, "edit-policy", form=locked, policyRevision=0, locked=True, editors=[], rules={"retire": [1]})
    call(admin, "purge-preview", 409, form=locked)
    official = create(admin)
    call(admin,"template",form=official,approved=True,template=True)
    call(admin,"state",form=official,state="archive")
    call(admin,"purge-preview",409,form=official)


def test_individual_cleanup(clients, api_environment):
    admin, manager = clients("admin"), clients("manager")
    f = create(admin)
    call(admin,"grant", form=f,people=[2],rights=["review"])
    r = submit(admin,f)
    args = dict(form=f,id=r["id"],revision=r["revision"])
    with api_environment.begin() as db:
        seed(db,r["id"])
    purge = dict(args, target=r["id"], confirm="DELETE")
    call(admin,"purge-response",409,**purge)
    call(admin,"delete-response",**args)
    call(admin,"purge-response",409,**purge)
    purge["revision"]+=1
    call(manager,"purge-response",403,**purge)
    call(admin,"purge-response",409,**dict(purge,confirm=""))
    call(admin,"purge-response",**purge)
    assert not call(admin,"deleted",form=f)["items"]
    assert call(admin,"open",form=f)["status"]=="published"
    with api_environment.connect() as db:
        for table in ("fa_files","fa_followups","fa_edits","fa_responses"):
            assert db.scalar(text(f"select count(*) from public.{table}"))==0


def test_turnover_cleanup(clients):
    admin, owner, manager = (clients(n) for n in ("admin", "member", "manager"))
    r = owner.post(AREA,json=complete()).json()
    args = dict(id=r["id"],version=r["version"],target=r["id"],confirm="DELETE",action="purge")
    assert admin.post(AREA,json=args).status_code==409
    assert manager.post(AREA,json=dict(args,action="delete")).is_success
    args["version"]+=1
    assert manager.post(AREA,json=args).status_code==403
    assert admin.post(AREA,json=dict(args,confirm="")).status_code==409
    assert admin.post(AREA,json=args).is_success
    assert admin.post(AREA,json=args).status_code==404
    assert not admin.get(MANAGED,params=dict(deleted=1)).json()["rows"]
    assert owner.get(AREA,params=dict(template=1)).json()["template"]["version"]==1


def test_turnover_revision_keeps_source(clients):
    from test_turnover_api import uid

    admin, owner = clients("admin"), clients("member")
    r = owner.post(AREA, json=complete()).json()
    draft = owner.post(AREA, json=dict(action="revise", version=0, source_id=r["id"],
                                      request_id=uid(), id=uid()))
    assert draft.is_success
    assert admin.post(AREA, json=dict(action="delete", id=r["id"], version=r["version"])).is_success
    result = admin.post(AREA, json=dict(action="purge", id=r["id"], version=r["version"]+1,
                                       target=r["id"], confirm="DELETE"))
    assert result.status_code == 409 and "revision" in result.text
    assert owner.get(AREA, params=dict(id=draft.json()["id"])).json()["source_id"] == r["id"]


def test_admin_cleanup_browser(clients, monkeypatch):
    from test_react_api_postgres import run_browser_workflow

    admin, owner = clients("admin"), clients("member")
    survey = owner.post(AREA, json=complete()).json()
    assert admin.post(AREA, json=dict(action="delete", id=survey["id"], version=survey["version"])).is_success
    f = create(admin)
    r = submit(admin, f)
    call(admin, "delete-response", form=f, id=r["id"], revision=r["revision"])
    archive = create(admin, dict(DOC, title="Training exercise"))
    submit(admin, archive)
    call(admin, "state", form=archive, state="archive")
    run_browser_workflow(monkeypatch, "forms_cleanup.cjs")
    call(admin, "open", 404, form=archive)
    assert not call(admin, "deleted", form=f)["items"]
    assert not admin.get(MANAGED, params=dict(deleted=1)).json()["rows"]
