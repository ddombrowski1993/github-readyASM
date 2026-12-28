"""Per-form capabilities and protected editing. Mutations hold the form row lock."""

from copy import deepcopy
import json

from sqlalchemy import text

from src import forms_access as access
from src.forms_access import require
from src.forms_catalog import administrator, event
from src.forms_engine import key


EDIT = {"questions", "logic", "scoring", "settings"}
CONTROL = EDIT | {"share", "manage", "visibility", "publish", "retire"}
RIGHTS = CONTROL | {"edit", "assign", "view", "respond", "review", "aggregate", "export", "copy"}
RULES = CONTROL | {"assign", "approve"}
RESPONDENT = {"respond", "review", "aggregate", "export"}


def permissions(form, actor, grants):
    """Resolve direct grants and administrative exceptions, never approval or discovery."""
    ident = actor["id"]
    owned = form.get("owner") == ident or form.get("owned", False)
    rights = RIGHTS.copy() if owned else RIGHTS.intersection(grants or ())
    if not actor.get("creator", True):
        return rights & RESPONDENT
    rules = form.get("rules") or {}
    if form.get("locked"):
        rights.difference_update(CONTROL | {"edit"})
        if not form.get("allow_copy", True):
            rights.discard("copy")
        # An editing freeze does not cancel existing assignment authority by default.
        if "assign" in rules:
            rights.discard("assign")
    if ident in (form.get("admin_editors") or ()):
        rights.add("edit")
    for capability in RULES - {"approve"}:
        if ident in rules.get(capability, ()):
            rights.add(capability)
    if "edit" in rights:
        rights.update(EDIT)
    return rights


def _active(db, owner):
    statement = (
        "select coalesce(active,1)=1 from public.app_users where id=:i for share"
        if owner > 0
        else "select active from public.fa_members where id=:i for share"
    )
    return db.scalar(text(statement), dict(i=owner))


def policy(db, form, actor, enabled, request, action):
    """Change policy without rewriting pinned versions, jobs, links or responses."""
    require(administrator(actor, enabled))
    owner = form["owner"]
    proposal = form.get("proposal") or {}
    listed = form["shared_version"] or form["approved_version"]
    pending = proposal.get("status") == "pending" or form.get("nominated")
    require(
        listed
        or pending
        or owner == actor["id"]
        or form["policy_revision"]
        or form["locked"]
        or form["admin_editors"]
        or not _active(db, owner)
    )
    people = {
        i: dict(id=i, name=p["name"], role=p["role"], owner=i == owner)
        for i, p in access.people(db, actor, enabled).items()
        if i > 0 or p.get("creator")
    }
    revision = form["policy_revision"]
    if action == "policy":
        return dict(
            owner=owner,
            creator=form["creator_name"],
            locked=form["locked"],
            editors=form["admin_editors"],
            rules=form["rules"],
            allowCopy=form["allow_copy"],
            policyRevision=revision,
            people=list(people.values()),
        )
    require(
        type(request.get("policyRevision")) is int and request["policyRevision"] == revision,
        "Editing access changed. Reopen it to review the latest permissions.",
        409,
    )
    version = listed or (proposal.get("version") if pending else None)
    if not version and revision:
        version = db.scalar(
            text("""select version from public.fa_catalog_events where form_id=:f
                and operation in ('edit-policy','ownership') order by id desc limit 1"""),
            dict(f=form["id"]),
        )
    if action == "ownership":
        new = request.get("owner")
        require(
            type(request.get("previous")) is int and request["previous"] == owner,
            "The owner changed. Review the current owner first.",
            409,
        )
        require(
            type(new) is int and new != owner and new in people and _active(db, new),
            "Choose a different active form creator.",
            422,
        )
        # Never change the recorded creator or turn the previous owner into a reviewer.
        db.execute(
            text("""update public.fa_forms set owner=:owner,policy_revision=policy_revision+1
                where id=:f"""),
            dict(f=form["id"], owner=new),
        )
        # The role changes atomically. A superseded grant must not hide a new
        # owner or silently reactivate after a subsequent handover.
        db.execute(
            text("delete from public.fa_grants where form_id=:f and user_id=:new"),
            dict(f=form["id"], new=new),
        )
        event(db, form, actor, action, version, previous=owner, owner=new)
    else:
        require(action == "edit-policy")
        locked = request.get("locked")
        # A lock must not silently turn a live collection into a template.
        live = any(
            x.get("mode") == "live" for x in (form["sharing"], form["official"], proposal if pending else {})
        )
        default_copy = form["allow_copy"] if form["locked"] else not live
        allow = request.get("allowCopy", default_copy)
        raw = request.get("rules", form["rules"])
        require(type(locked) is bool and type(allow) is bool, "Check the locking and copying choices.", 422)
        allow = allow or not locked
        require(type(raw) is dict and set(raw) <= RULES, "Choose a supported permission.", 422)

        def members(values):
            require(
                type(values) is list and all(type(i) is int and i in people for i in values),
                "Choose active form creators.",
                422,
            )
            return sorted(set(values))

        editors = members(request.get("editors"))
        rules = {right: members(values) for right, values in raw.items()}
        require(
            all(people[i]["role"] == "Manager" for i in rules.get("approve", ())),
            "Only a manager can receive delegated approval.",
            422,
        )
        db.execute(
            text("""update public.fa_forms set locked=:locked,admin_editors=:editors,
                rules=cast(:rules as jsonb),allow_copy=:allow,policy_revision=policy_revision+1
                where id=:f"""),
            dict(f=form["id"], locked=locked, editors=editors, rules=json.dumps(rules), allow=allow),
        )
        event(db, form, actor, action, version, locked=locked, editors=editors, rules=rules, allowCopy=allow)
    return dict(ok=True, policyRevision=revision + 1)


# Documents have four independently governed parts. Question IDs are global, choice
# IDs and repeat fields are local to their question. Never merge by array position.
SCORING = {
    "passing",
    "release",
    "weight",
    "correct",
    "manual",
    "partial",
    "points",
    "feedback",
    "recommendation",
    "flag",
    "exclude",
}
LOGIC = {
    "when",
    "hideWhen",
    "requireWhen",
    "noteWhen",
    "flagWhen",
    "jump",
    "endWhen",
    "operation",
    "operands",
    "countFrom",
}


def readable(doc, rights):
    """A reader without scoring access never receives keys, points or grading feedback."""
    if "edit" in rights or "scoring" in rights:
        return deepcopy(doc)

    def redact(value):
        if isinstance(value, dict):
            return {k: redact(v) for k, v in value.items() if k not in SCORING}
        if isinstance(value, list):
            return [redact(v) for v in value]
        return value

    return redact(doc)


def _nodes(doc):
    """Index server-owned values in the actual document, including repeated fields."""
    nodes = {(): doc}

    def add(path, node):
        require(isinstance(node, dict) and key(node.get("id")), "Check the question identifiers.", 422)
        path = path + (node["id"],)
        require(path not in nodes, "Use a distinct identifier for every item.", 422)
        nodes[path] = node
        return path

    def question(path, item):
        here = add(path, item)
        for option in item.get("options", []):
            add(here + ("option",), option)
        for child in item.get("fields", []):
            question(here + ("field",), child)

    for section in doc["sections"]:
        add(("section",), section)
        for q in section["questions"]:
            question(("question",), q)
    return nodes


def _subset(node, keys):
    return {k: node[k] for k in keys.intersection(node)}


def _same(a, b):
    # JSON distinguishes booleans and numbers, while Python True == 1.
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _check_dependencies(before, after):
    """Question edits must leave existing branch sources and destinations intact."""
    message = "Changing questions or choices used in a rule needs branching access."

    def source(identifier, values=()):
        path = ("question", identifier)
        old = before.get(path)
        if old is not None:
            require(path in after and after[path].get("type") == old.get("type"), message)
            for value in values:
                option = path + ("option", value)
                require(option not in before or option in after, message)

    def condition(rule):
        if "rules" in rule:
            for child in rule["rules"]:
                condition(child)
        else:
            value = rule.get("value")
            source(rule["id"], value if type(value) is list else [value])

    for node in before.values():
        for k, v in _subset(node, LOGIC).items():
            if not v or k == "operation":
                continue
            if k == "jump":
                dest = ("section", v["to"])
                require(dest not in before or dest in after, message)
                condition(v["when"])
            elif k == "countFrom":
                source(v)
            elif k == "operands":
                for item in v:
                    source(item)
            else:
                condition(v)


def check_draft(old, new, rights):
    """Authorize changes and restore private grading settings omitted by a limited editor."""
    rights = set(rights)
    require(rights & (EDIT | {"edit"}), "You cannot edit this form.")
    if "edit" in rights or EDIT <= rights:
        return new
    draft = deepcopy(new)
    before, after = _nodes(old), _nodes(draft)
    if "settings" not in rights:

        def settings(doc):
            return {k: v for k, v in doc.items() if k not in SCORING | {"sections"}}

        require(_same(settings(old), settings(new)), "Changing form settings needs additional access.")

    if "questions" not in rights:

        def structure(doc):
            # Remove only the fields governed separately, leaving the ordered tree intact.
            sections = deepcopy(doc["sections"])
            for node in _nodes({"sections": sections}).values():
                for k in LOGIC | SCORING:
                    node.pop(k, None)
            return sections

        require(_same(structure(old), structure(new)), "Changing questions needs additional access.")

    if "logic" not in rights:
        for path in before.keys() | after.keys():
            prior = _subset(before.get(path, {}), LOGIC)
            current = _subset(after.get(path, {}), LOGIC)
            if prior or current:
                require(_same(prior, current), "Changing conditions or calculations needs additional access.")
        if "questions" in rights:
            _check_dependencies(before, after)

    if "scoring" not in rights:
        # Reject submissions of hidden keys regardless of their values. Comparing a
        # guessed correct answer against the stored key would disclose it on success.
        message = "Changing grading or removing scored questions needs additional access."
        for path, item in after.items():
            incoming = _subset(item, SCORING)
            if incoming:
                # The builder includes this default until the first reload. On
                # subsequent saves ignore the client default and keep the stored value.
                parent = after.get(path[:-2], {})
                require(
                    "questions" in rights
                    and path[-2:-1] == ("option",)
                    and parent.get("type") == "yesna"
                    and parent["options"].index(item) == 2
                    and set(incoming) == {"exclude"}
                    and incoming["exclude"] is True,
                    message,
                )
                if path in before:
                    item.pop("exclude")
        weighted = any(section.get("weight") for section in old["sections"])
        if weighted:

            def sections(doc):
                return {q["id"]: s["id"] for s in doc["sections"] for q in s["questions"]}

            old_sections, new_sections = sections(old), sections(new)
        for path, item in before.items():
            protected = _subset(item, SCORING)
            if not protected:
                continue
            current = after.get(path)
            parent = before.get(path[:-2], {})
            if (
                current is None
                and protected == {"exclude": True}
                and path[-2:-1] == ("option",)
                and parent.get("type") == "yesna"
                and parent["options"].index(item) == 2
                and not _subset(parent, SCORING)
            ):
                continue
            require(current is not None and current.get("type") == item.get("type"), message)
            if weighted and item.get("points") and path[:1] == ("question",):
                require(old_sections[path[1]] == new_sections[path[1]], message)
            if item.get("options"):
                require(
                    {o["id"] for o in item["options"]} == {o["id"] for o in current.get("options", [])},
                    message,
                )
            current.update(deepcopy(protected))
    return draft
