"""Exercise form discovery, release pinning and editor policy with fictional accounts."""

from copy import deepcopy
import json

from test_forms_api import DOC, P, api_environment, call, clients, create, private_postgres, react_test_url


def entries(client, action="library"):
    return {entry["id"]: entry for entry in call(client, action)["items"]}


def propose(client, form, version=1, scope="organization", mode="template", region=2):
    proposal = dict(
        purpose="Fixture",
        audience="Field teams",
        benefit="Time saved",
        category="Maintenance",
        visibility="Named reviewers",
        mode=mode,
        scope=scope,
        region=region,
    )
    call(client, "listing", form=form, version=version, operation="nominate", proposal=proposal)
    return call(client, "open", form=form)["proposal"]["request"]


def listing(client, form, operation, status=200, version=1, **extra):
    if operation == "share":
        extra.setdefault("sharing", dict(mode="template", audience="all", category="Maintenance"))
    return call(client, "listing", status, form=form, version=version, operation=operation, **extra)


def no_copy(client, form, version=1):
    res = client.post(P + "catalog-copy", json=dict(form=form, version=version))
    assert res.status_code in (403, 404, 409)
    assert "doc" not in res.json()


def assessment():
    doc = deepcopy(DOC)
    doc["sections"][0]["questions"].extend(
        [
            dict(
                id="quiz",
                type="choice",
                text="Check first",
                correct=["a"],
                points=1,
                feedback="Private grading note",
                recommendation="Private reviewer note",
                options=[dict(id="a", label="Yes"), dict(id="b", label="No", flag=True)],
            ),
            dict(
                id="staff",
                type="employee",
                text="Reviewer",
                options=[dict(id="example", label="Private directory entry")],
            ),
        ]
    )
    return doc


def sanitized(data):
    serialized = json.dumps(data)
    for private in (
        '"correct"',
        '"points"',
        '"flag"',
        "Private grading note",
        "Private reviewer note",
        "Private directory entry",
        "Unpublished title",
        "Private response",
        "Later release",
    ):
        assert private not in serialized
    for key in ("history", "people", "grants", "links"):
        assert key not in data


def test_shared_folder_is_opt_in_and_independent_of_live_collaboration(clients):
    owner, manager, peer, admin = (clients(n) for n in ("member", "manager", "outside", "admin"))
    guest = clients()
    source = assessment()
    f = call(owner, "create", doc=source)["id"]
    assert entries(owner)[f]["status"] == "draft"
    assert f not in entries(manager, "catalog")
    call(owner, "publish", form=f, revision=1)
    for other in (manager, peer, admin):
        assert f not in entries(other)
        assert f not in entries(other, "catalog")
        no_copy(other, f)
    call(guest, "catalog", 401)
    call(guest, "catalog-copy", 401, form=f, version=1)
    listing(peer, f, "share", 403)
    listing(owner, f, "share")
    assert f not in entries(peer)
    shared = entries(peer, "catalog")[f]
    assert shared["title"] == source["title"] and shared["version"] == 1
    assert not shared["canApprove"] and not shared["nominated"]
    assert not entries(manager, "catalog")[f]["canApprove"]
    assert not entries(admin, "catalog")[f]["canApprove"]
    assert "doc" not in shared and shared.get("responses") is None
    sanitized(shared)
    for action in ("open", "results", "start", "history"):
        call(peer, action, 403, form=f, version=1)
    call(peer, "draft", 403, form=f, revision=2, doc=DOC)
    call(peer, "results", 403, form=f, export="xlsx")
    listing(peer, f, "unshare", 403)
    listing(peer, f, "nominate", 403)
    copy = call(peer, "catalog-copy", form=f, version=1)
    sanitized(copy)
    assert copy["doc"]["sections"][0]["questions"][-2]["options"] == [
        dict(id="a", label="Yes"),
        dict(id="b", label="No"),
    ]
    copy["doc"]["sections"][0]["questions"][0]["text"] = "Independent wording"
    own = create(peer, dict(copy["doc"], title="Personal copy"))
    assert own != f and own not in entries(owner, "catalog") and own not in entries(owner)
    assert call(owner, "open", form=f)["doc"] == source
    call(owner, "grant", form=f, people=[2], rights=["respond"])
    assert entries(manager)[f]["rights"] == ["respond"]
    assert "doc" not in call(manager, "open", form=f)
    listing(owner, f, "unshare")
    assert f not in entries(peer, "catalog") and f not in entries(peer)
    no_copy(peer, f)
    assert call(peer, "open", form=own)["doc"]["sections"][0]["questions"][0]["text"] == "Independent wording"
    assert entries(manager)[f]["rights"] == ["respond"]


def test_review_authority_nominations_and_version_pinning(clients):
    owner, manager, peer, admin = (clients(n) for n in ("member", "manager", "outside", "admin"))
    source = assessment()
    f = create(owner, source)
    listing(owner, f, "share")
    request = propose(owner, f, scope="regional")
    assert entries(manager, "catalog")[f]["nominated"]
    listing(peer, f, "decline", 403, request=request)
    listing(manager, f, "decline", 422, request=request)
    listing(manager, f, "decline", request=request, feedback="Choose a clearer title")
    assert not entries(manager, "catalog")[f]["nominated"] and f not in entries(peer)
    replacement = propose(owner, f, scope="regional")
    for unauthorized in (peer, owner):
        listing(unauthorized, f, "approve", 403, request=replacement)
    listing(manager, f, "approve", 409, request=request)
    listing(manager, f, "approve", request=replacement)
    assert entries(manager)[f]["approved"] and f not in entries(peer)
    assert not call(peer, "catalog", section="main")["items"]
    for unauthorized in (peer, owner, manager):
        listing(unauthorized, f, "demote", 403)
    listing(admin, f, "demote")
    assert f not in entries(peer) and f not in entries(peer, "catalog")
    request = propose(owner, f)
    listing(manager, f, "approve", 403, request=request)
    listing(admin, f, "approve", request=request)

    session = call(owner, "start", form=f)
    answers = {f"q{i}": "Private response" for i in range(5)}
    call(owner, "submit", form=f, id=session["id"], revision=0, requestId="one", data=dict(answers=answers))
    revision = call(owner, "open", form=f)["revision"]
    for title in ("Unpublished title", "Later release"):
        revision = call(owner, "draft", form=f, doc=dict(source, title=title), revision=revision)["revision"]
        if title == "Later release":
            call(owner, "publish", form=f, revision=revision)
        tile = entries(peer)[f]
        assert tile["approved"] and tile["version"] == 1 and tile["title"] == source["title"]
        assert tile.get("responses") is None and tile.get("flagged") is None
        sanitized(tile)
        opened = call(peer, "open", form=f)
        sanitized(opened)
        assert opened["doc"]["title"] == source["title"] and opened["version"] == 1
        call(peer, "results", 403, form=f)
        no_copy(peer, f, version=2)
    assert call(owner, "open", form=f)["version"] == 2
    listing(admin, f, "demote")
    assert f not in entries(peer, "catalog") and f not in entries(peer)
    no_copy(peer, f)
    assert call(owner, "results", form=f)["totals"]["submissions"] == 1

    other = create(peer)
    request = propose(peer, other)
    assert not call(manager, "catalog", section="pending")["items"]
    listing(manager, other, "approve", 403, request=request)
    listing(admin, other, "approve", request=request)
    listing(manager, other, "demote", 403)


def test_admin_editor_policy_overrides_ownership_and_direct_grants(clients):
    owner, manager, peer, admin = (clients(n) for n in ("member", "manager", "outside", "admin"))
    f = create(owner)
    policy = dict(form=f, locked=True, editors=[4], policyRevision=0)
    call(owner, "grant", form=f, people=[2], rights=["edit", "review"])
    assert "edit" in call(manager, "open", form=f)["rights"]
    listing(owner, f, "share")
    for unauthorized in (owner, peer, manager):
        call(unauthorized, "edit-policy", 403, **policy)
    call(admin, "edit-policy", **policy)
    call(admin, "edit-policy", 409, **dict(policy, editors=[3]))
    attempted = owner.post(P + "grant", json=dict(form=f, people=[2], rights=["review", "edit"]))
    assert attempted.status_code in (200, 403, 409)
    for blocked in (manager, owner):
        info = call(blocked, "open", form=f)
        assert "edit" not in info["rights"] and "review" in info["rights"]
        assert "edit" not in entries(blocked)[f]["rights"]
        call(blocked, "draft", 403, form=f, revision=info["revision"], doc=DOC)
        call(blocked, "publish", 403, form=f, revision=info["revision"])
    editor = call(peer, "open", form=f)
    assert "edit" in editor["rights"] and "review" not in editor["rights"]
    assert "edit" in entries(peer)[f]["rights"]
    call(peer, "results", 403, form=f)
    call(peer, "draft", form=f, revision=editor["revision"], doc=dict(DOC, title="Policy edit"))
    assert call(peer, "open", form=f)["doc"]["title"] == "Policy edit"
    call(admin, "edit-policy", form=f, locked=False, editors=[], policyRevision=1)
    assert "edit" in call(owner, "open", form=f)["rights"]
    assert call(owner, "open", form=f)["doc"]["title"] == "Policy edit"
    call(peer, "draft", 403, form=f, revision=3, doc=DOC)


def test_live_membership_promotion_favorites_and_revocation(clients):
    from test_forms_api import ANS

    owner, manager, peer, admin = (clients(n) for n in ("member", "manager", "outside", "admin"))
    f = create(owner)
    share = dict(mode="live", category="Safety", audience="selected", people=[2])
    listing(owner, f, "share", 403, sharing=dict(share, people=[4]))
    listing(owner, f, "share", 422, sharing=dict(share, people=[]))
    listing(owner, f, "share", sharing=share)
    ctx = dict(form=f, version=1, listing="shared")
    call(peer, "start", 403, **ctx)
    call(manager, "start", 403, form=f)
    call(manager, "reuse", 403, form=f, version=1)
    call(manager, "favorite", form=f, version=1, favorite=True)
    assert call(manager, "catalog", sort="favorites", category="Safety")["total"] == 1
    assert call(owner, "catalog", sort="favorites")["total"] == 0
    assert call(manager, "catalog", category="Maintenance")["total"] == 0
    r = call(manager, "start", **ctx)
    call(manager, "save", **ctx, id=r["id"], revision=0, data=ANS, requestId="draft")
    assert call(manager, "library")["drafts"][0]["listing"] == "shared"
    req = propose(owner, f, mode="live")
    call(owner, "draft", form=f, revision=2, doc=dict(DOC, title="Later release"))
    call(owner, "publish", form=f, revision=3)
    assert call(admin, "catalog-copy", section="pending", form=f, version=1)["doc"]["title"] == DOC["title"]
    listing(admin, f, "approve", request=req)
    assert call(manager, "start", **ctx)["data"]["answers"] == ANS["answers"]
    saved = dict(**ctx, id=r["id"], revision=1, data=ANS, requestId="submit")
    receipt = call(manager, "submit", **saved)
    assert call(manager, "submit", **saved) == receipt
    assert call(owner, "results", form=f)["totals"]["submissions"] == 1
    for c in (manager, peer, admin):
        call(c, "results", 403, form=f)
    tile = call(peer, "catalog", section="main")["items"][0]
    assert tile["uses"] == 1 and tile["version"] == 1 and "responses" not in tile
    assert call(peer, "start", form=f, listing="main", version=1)["doc"]["title"] == DOC["title"]
    call(peer, "start", 403, form=f, listing="main", version=2)
    listing(admin, f, "demote")
    call(peer, "start", 403, form=f, listing="main", version=1)
    call(manager, "start", 403, **ctx)


def test_popularity_never_confers_approval_or_keys(clients):
    owner, manager, peer, admin = (clients(n) for n in ("member", "manager", "outside", "admin"))
    f = create(owner, assessment())
    listing(owner, f, "share")
    for c in [peer, peer, manager]:
        copy = call(c, "reuse", form=f, version=1)["id"]
        own = call(c, "open", form=copy)
        assert own["owned"] and not own["version"] and not own["approved"] and not own["grants"]
        sanitized(own["doc"])
        assert copy not in entries(owner)
    tile = call(peer, "catalog", sort="popular", search="Team check")["items"][0]
    assert tile["uses"] == 2 and tile["copies"] == 3 and tile["approval"] == "none"
    assert not call(peer, "catalog", section="main")["items"]
    request = propose(owner, f)
    call(manager, "catalog-copy", 403, section="pending", form=f, version=1)
    call(owner, "grant", 403, form=f, people=[2], rights=["approve"])
    call(admin, "edit-policy", form=f, editors=[], locked=False, policyRevision=0, rules=dict(approve=[2]))
    sanitized(call(manager, "catalog-copy", form=f, version=1, section="pending")["doc"])
    listing(manager, f, "approve", request=request)
    call(admin, "edit-policy", form=f, editors=[], locked=True, policyRevision=1, allowCopy=False)
    call(peer, "reuse", 403, form=f, section="main", version=1)
    call(peer, "open", 403, form=f)
    call(owner, "template", 403, form=f, template=True, approved=True)


def test_collaboration_roles_and_immediate_revocation(clients):
    owner, manager, peer, admin = (clients(n) for n in ("member", "manager", "outside", "admin"))
    f = create(owner, assessment())
    grant = dict(form=f, people=[2])
    call(owner, "grant", rights=["view"], **grant)
    doc = call(manager, "open", form=f)["doc"]
    assert "correct" not in json.dumps(doc)
    call(manager, "draft", 403, form=f, revision=2, doc=doc)
    call(manager, "publish", 403, form=f, revision=2)
    call(manager, "grant", 403, form=f, people=[4], rights=["review"])
    call(owner, "grant", rights=["manage", "view"], **grant)
    call(manager, "grant", 403, form=f, people=[2], rights=["review"])
    call(manager, "grant", 403, form=f, people=[3], rights=["view"])
    call(manager, "grant", 403, form=f, people=[1], rights=["aggregate"])
    call(manager, "grant", 403, form=f, people=[1], rights=["edit"])
    call(owner, "grant", rights=["share"], **grant)
    call(manager, "link", form=f, audience="authenticated")
    assert "completed" not in call(manager, "open", form=f)["links"][0]
    call(manager, "results", 403, form=f)
    listing(manager, f, "share")
    call(owner, "grant", rights=[], **grant)
    call(manager, "open", 403, form=f)
    call(manager, "link", 403, form=f, audience="authenticated")
    listing(manager, f, "unshare", 403)
    call(admin, "ownership", 403, form=create(peer), previous=4, owner=3, policyRevision=0)


def test_restricted_and_creator_portals_do_not_gain_workspace_membership(clients):
    owner, admin = clients("member"), clients("admin")
    f = create(owner)
    listing(owner, f, "share")
    for login, creator in [("recipient", False), ("coordinator", True)]:
        call(admin, "member", login=login, password="fictional-password", name=login, area=3, creator=creator)
        p = clients()
        p.headers["x-forms-portal"] = "1"
        call(p, "portal", login=login, password="fictional-password")
        assert p.get("/api/session").status_code == 401
        if not creator:
            call(p, "create", 403, doc=DOC)
            call(p, "catalog", 403)
            call(p, "reuse", 403, form=f, version=1)
            call(owner, "grant", 403, form=f, people=[-1], rights=["edit"])
        else:
            private = create(p)
            assert private not in entries(admin) and private not in entries(owner)
            assert f in entries(p, "catalog")
            assert len(call(p, "people")["people"]) == 1
            call(p, "catalog", 403, section="policies")
            call(p, "results", 403, form=f)


def test_scoped_reporting_and_implicit_copies_cannot_be_delegated(clients, api_environment):
    from sqlalchemy import text

    owner, manager, member = (clients(n) for n in ("admin", "manager", "member"))
    f = create(owner, assessment())
    call(owner, "template", form=f, template=True, approved=True)
    call(owner, "grant", form=f, people=[2], rights=["manage"])
    assert not call(manager, "open", form=f)["canDelegateCopy"]
    call(manager, "grant", 403, form=f, people=[3], rights=["copy"])
    sanitized(call(member, "open", form=f)["doc"])
    call(owner, "grant", form=f, people=[2], rights=["review"], regional=True)
    call(owner, "link", form=f, audience="authenticated")
    call(
        owner,
        "edit-policy",
        form=f,
        policyRevision=0,
        editors=[2],
        locked=True,
        rules={"visibility": [2], "share": [2]},
    )
    limited = call(manager, "open", form=f)
    assert limited["regional"] and "responses" not in limited["history"][0]
    assert "completed" not in limited["links"][0]
    call(manager, "grant", 403, form=f, people=[3], rights=["review"])
    call(owner, "ownership", form=f, policyRevision=1, previous=1, owner=2)
    assert entries(manager)[f]["owned"] and entries(manager)[f]["responses"] == 0
    with api_environment.connect() as db:
        assert (
            db.scalar(text("select count(*) from fa_grants where form_id=:f and user_id=2"), dict(f=f)) == 0
        )
        assert (
            db.scalar(
                text("select count(*) from fa_catalog_events where form_id=:f and operation='ownership'"),
                dict(f=f),
            )
            == 1
        )


def test_governance_upgrade_preserves_existing_version_owner_and_records(api_environment):
    from pathlib import Path
    from sqlalchemy import text

    migration = Path("database_migrations/react_forms_v1.sql").read_text()
    baseline, separator, delta = migration.partition("-- A published form is still private")
    assert separator and delta
    with api_environment.begin() as db:
        db.execute(text(baseline))
        db.execute(
            text("""insert into public.fa_forms(id,owner,draft,version,dirty,template,approved,status)
            values('historic',3,:doc,1,false,true,true,'published'),('mine',3,:doc,0,true,false,false,'draft');
            insert into public.fa_versions(form_id,version,doc,author) values('historic',1,:doc,'Original');
            insert into public.fa_grants values('historic',2,'{review}',true);
            insert into public.fa_assignments(id,form_id,version,user_id,respondent,period,store,area_id,info,responsibility)
               values('frozen','historic',1,3,'Member','January','101',3,'{}','store101');
            insert into public.fa_responses(id,form_id,version,user_id,respondent,assignment_id,status,attempt,participant,data)
               values('incomplete','historic',1,3,'Member','frozen','draft',1,'u3',:answers),
               ('complete','historic',1,2,'Manager',null,'submitted',1,'u2',:answers)"""),
            dict(doc=json.dumps(DOC), answers=json.dumps({"answers": {"q0": "saved"}})),
        )

        def snapshot():
            return {
                k: db.execute(text(f"select {fields} from public.fa_{k} order by 1,2")).all()
                for k, fields in dict(
                    forms="id,owner,draft,version,dirty,template,approved,status",
                    versions="*",
                    grants="*",
                    assignments="*",
                    responses="*",
                ).items()
            }

        old = snapshot()
        for _ in range(2):
            db.execute(text(migration))
            assert snapshot() == old
        assert db.execute(
            text("select id,owner,creator_id,approved_version,shared_version from fa_forms order by id")
        ).all() == [("historic", 3, 3, 1, None), ("mine", 3, 3, None, None)]
        assert db.scalar(text("select official->>'mode' from fa_forms where id='historic'")) == "template"


def test_catalog_audit_and_regional_membership_recheck(clients, api_environment):
    from sqlalchemy import text

    member, manager, peer, admin = (clients(n) for n in ("member", "manager", "outside", "admin"))
    f = create(member)
    req = propose(member, f, scope="regional", mode="live")
    listing(manager, f, "approve", request=req)
    with api_environment.begin() as db:
        events = db.scalars(
            text("select description from fp_member.audit_log where table_name='fa_catalog_events'")
        ).all()
        assert len(events) >= 2 and all(DOC["title"] not in x for x in events)
        db.execute(text("update app_users set manager_user_id=2 where id=4"))
    ctx = dict(form=f, listing="main", version=1)
    started = call(peer, "start", **ctx)
    with api_environment.begin() as db:
        db.execute(text("update app_users set manager_user_id=null where id=4"))
    call(peer, "save", 403, **ctx, id=started["id"], revision=0, data={"answers": {}})
    assert not call(peer, "catalog", section="main")["items"]
    assert f not in entries(admin)


def test_turnover_older_handoff_remains_revocable(clients, api_environment):
    from sqlalchemy import text
    from test_turnover_api import complete, AREA

    owner, admin = clients("member"), clients("admin")
    call(admin, "member", login="former", password="fictional-password", name="Former", creator=False, area=3)
    record = owner.post(AREA, json=complete()).json()
    original = dict(member=-1, survey=record["id"])
    call(owner, "turnover-grant", **original)
    with api_environment.begin() as db:
        db.execute(
            text("""insert into fp_member.turnover_surveys select (jsonb_populate_record(null::fp_member.turnover_surveys,
           to_jsonb(t)||jsonb_build_object('id',gen_random_uuid(),'request_id',gen_random_uuid(),
           'completed_at',t.completed_at+interval '1 day'))).* from fp_member.turnover_surveys t cross join generate_series(1,101)
           where t.id=cast(:i as uuid)"""),
            dict(i=record["id"]),
        )
    call(admin, "disable", member=-1)
    listing = call(owner, "turnover-list")
    assert len(listing["items"]) == 101 and listing["items"][-1]["id"] == record["id"]
    call(owner, "turnover-grant", 403, **original)
    call(owner, "turnover-grant", revoke=True, **original)
    assert not call(owner, "turnover-list")["grants"]


def test_released_live_revision_resumes_only_a_preexisting_eligible_draft(clients):
    from test_forms_api import ANS

    c, member, admin = (clients(n) for n in ("member", "outside", "admin"))
    f = create(c)
    sharing = dict(mode="live", audience="all", category="Equipment")
    listing(c, f, "share", sharing=sharing)
    ctx = dict(form=f, version=1, listing="shared")
    r = call(member, "start", **ctx)
    call(member, "save", id=r["id"], revision=0, requestId="first", data=ANS, **ctx)
    call(c, "draft", form=f, revision=2, doc=dict(DOC, title="Second version"))
    call(c, "publish", form=f, revision=3)
    listing(c, f, "share", version=2, sharing=sharing)
    call(member, "start", 403, **ctx)
    call(admin, "start", 403, id=r["id"], **ctx)
    assert call(member, "start", id=r["id"], **ctx)["data"]["answers"] == ANS["answers"]
    call(member, "submit", id=r["id"], revision=1, requestId="submit", data=ANS, **ctx)
    call(member, "submit", id=r["id"], revision=1, requestId="submit", data=ANS, **ctx)
    assert call(c, "results", form=f)["totals"]["submissions"] == 1


def test_locking_a_live_form_never_implicitly_allows_a_copy_or_reopens_it(clients):
    c, manager, peer, admin = (clients(n) for n in ("member", "manager", "outside", "admin"))
    f = create(c)
    share = dict(mode="live", audience="all", category="Safety")
    listing(c, f, "share", sharing=share)
    call(c, "draft", form=f, revision=2, doc=dict(DOC, title="Soon"))
    call(c, "state", form=f, state="close")
    call(admin, "edit-policy", form=f, policyRevision=0, locked=True, editors=[], rules={"publish": [2]})
    assert not call(admin, "policy", form=f)["allowCopy"]
    call(manager, "publish", form=f, revision=4)
    assert call(manager, "open", form=f)["status"] == "closed"
    call(manager, "state", 403, form=f, state="reopen")
    call(admin, "edit-policy", form=f, policyRevision=1, locked=True, editors=[], rules={"share": [3]})
    call(c, "state", form=f, state="reopen")
    call(peer, "reuse", 403, form=f, version=1)
    assert call(peer, "start", listing="shared", form=f, version=1)["doc"]["title"] == DOC["title"]


def test_creator_promotion_and_transfer_do_not_expand_review_authority(clients, api_environment):
    from sqlalchemy import text

    owner, manager, peer, admin = (clients(n) for n in ("member", "manager", "outside", "admin"))
    f = create(owner)
    listing(owner, f, "share")
    copy = call(peer, "reuse", form=f, version=1)["id"]
    request = propose(owner, f, scope="regional")
    with api_environment.begin() as db:
        db.execute(text("update app_users set account_role='Manager', manager_user_id=null where id=3"))
    promoted = clients("member")
    assert call(promoted, "open", form=f)["owned"]
    assert f not in {x["id"] for x in call(manager, "catalog", section="pending")["items"]}
    listing(manager, f, "approve", 403, request=request)
    listing(promoted, f, "approve", 403, request=request)
    listing(admin, f, "approve", 403, request=request)
    listing(promoted, f, "cancel", request=request)
    req = propose(promoted, f)
    listing(admin, f, "approve", request=req)
    assert call(peer, "open", form=copy)["owned"]
    call(peer, "results", 403, form=f)
