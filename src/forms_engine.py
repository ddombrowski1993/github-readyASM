"""One-pass evaluation. Only applicable answers can drive later rules."""

from datetime import date, time, datetime
import math
import re

CHOICE = set("choice multi dropdown yesno yesna passfail truefalse satisfaction ack".split())
SCALE = {"scale", "rating", "stars"}
NUMBER = SCALE | {"number", "quantity", "percent", "calculated"}
INFO = {"heading", "instruction", "image", "divider", "notice"}
DIRECTORY = set(
    "store storeNumber address technician employee team asm service equipment area vendor".split()
)
FILES = {"photo", "file"}
TYPES = (
    CHOICE
    | NUMBER
    | INFO
    | DIRECTORY
    | FILES
    | set("text long date time datetime measurement ranking matrix repeat".split())
)
OPS = set("eq ne contains notContains gt gte lt lte between answered blank includes any all".split())
DATES = dict(date=date, time=time, datetime=datetime)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def key(s):
    return (
        isinstance(s, str)
        and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", s)
        and s not in {"__proto__", "constructor", "toString", "prototype", "valueOf"}
    )


def text(s, length):
    return (
        isinstance(s, str)
        and len(s) <= length
        and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]", s)
    )


def sequence(v, lo, hi):
    return type(v) is list and lo <= len(v) <= hi


def number(v):
    return type(v) in (float, int) and -1e12 <= v <= 1e12


def image(v):
    return not v or (text(v, 310000) and re.fullmatch("data:image/(?:jpeg|png);base64,[A-Za-z0-9+/]+=*", v))


def rule(r, prior, label, depth=0):
    error = f"{label} — choose a valid condition on an earlier question."
    check(type(r) is dict and depth <= 12, error)
    if "rules" in r:
        check(r.get("mode") in ("and", "or") and sequence(r["rules"], 1, 50), error)
        for child in r["rules"]:
            rule(child, prior, label, depth + 1)
        return
    i, op, v = r.get("id"), r.get("op"), r.get("value")
    check(key(i) and i in prior and op in OPS, error)
    q = prior[i]
    if op in ("answered", "blank"):
        return
    if q["type"] in FILES | {"ranking", "repeat", "matrix", "measurement"}:
        raise ValueError(f"{label} — use “is answered” or “is blank” for this response type.")
    if op in ("gt", "gte", "lt", "lte", "between") or q["type"] in NUMBER:
        try:
            check(
                q["type"] in NUMBER
                and op in ("gt", "gte", "lt", "lte", "between", "eq", "ne")
                and not isinstance(v, bool)
                and number(float(v)),
                error,
            )
            if op == "between":
                check(number(float(r["value2"])) and float(v) <= float(r["value2"]), error)
        except ValueError as e:
            raise ValueError(error) from e
    elif q["type"] in CHOICE:
        check(op in (("includes", "any", "all", "eq", "ne") if q["type"] == "multi" else ("eq", "ne")), error)
        values = v if op in ("any", "all") else [v]
        check(
            sequence(values, 1, 100) and all(x in [o["id"] for o in q["options"]] for x in values),
            f"{label} — reconnect the rule to an existing choice.",
        )
    else:
        check(op in ("eq", "ne", "contains", "notContains") and (number(v) or (text(v, 1000) and v)), error)


def bounds(q):
    return (
        q.get(
            "min",
            0
            if q["type"] in ("quantity", "percent", "repeat", "file", "photo")
            else 1
            if q["type"] in SCALE
            else -1e12,
        ),
        q.get(
            "max",
            {"stars": 5, "rating": 5, "scale": 10, "percent": 100, "repeat": 10, "file": 1, "photo": 1}.get(
                q["type"], 1e12
            ),
        ),
    )


def validate_question(q, ids, prior, nested=False):
    i, t = q["id"], q["type"]
    check(key(i) and i not in ids, "Each question needs its own ID.")
    ids.add(i)
    label = q.get("text", "")
    check(
        t in TYPES and text(label, 2000) and (label.strip() or t in ("divider", "image")),
        f"Add a prompt or choose a type for question {len(ids)}.",
    )
    label = label[:80]
    check(
        text(q.get("description", ""), 5000) and image(q.get("image")) and (t != "image" or q.get("image")),
        f"{label} — shorten the description or check the supporting image.",
    )
    check(
        type(q.get("required", False)) is bool and text(q.get("feedback", ""), 2000),
        f"{label} — check required and feedback settings.",
    )
    check(text(q.get("recommendation", ""), 2000), f"{label} — shorten the suggested action.")
    for setting in ("partial", "manual"):
        check(type(q.get(setting, False)) is bool, f"{label} — check grading settings.")
    lo, hi = bounds(q)
    if t == "quantity":
        check(
            type(lo) is int and lo >= 0 and (hi == 1e12 or type(hi) is int),
            f"{label} — quantities need non-negative whole numbers.",
        )
    if t == "percent":
        check(lo >= 0 and hi <= 100, f"{label} — percentages range from zero to 100.")
    check(number(lo) and number(hi) and hi >= lo, f"{label} — check the minimum and maximum.")
    if t in SCALE | FILES | {"repeat"}:
        check(
            type(lo) is int
            and type(hi) is int
            and 1 <= hi <= (10 if t in FILES else 50)
            and (t in FILES or lo >= 0),
            f"{label} — choose a smaller whole-number limit.",
        )
    if t in DIRECTORY and q.get("options"):
        check(
            sequence(q["options"], 1, 100)
            and all(key(o["id"]) and text(o["label"], 500) for o in q["options"]),
            f"{label} — check suggestions.",
        )
    if t in CHOICE | {"ranking", "matrix"}:
        opts = q["options"]
        check(sequence(opts, 1 if t == "ack" else 2, 100), f"{label} — check the number of choices.")
        keys = set()
        labels = set()
        for o in opts:
            check(
                key(o["id"])
                and o["id"] not in keys
                and text(o["label"], 500)
                and o["label"].strip()
                and o["label"].casefold() not in labels,
                f"{label} — use distinct choices.",
            )
            check(
                type(o.get("exclude", False)) is bool
                and type(o.get("flag", False)) is bool
                and number(o.get("points", 0))
                and 0 <= o.get("points", 0) <= 10000,
                f"{label} — check choice points.",
            )
            keys.add(o["id"])
            labels.add(o["label"].casefold())
        if q.get("correct"):
            check(
                sequence(q["correct"], 1, len(keys))
                and set(q["correct"]) <= keys
                and (t == "multi" or len(q["correct"]) == 1),
                f"{label} — select a valid answer key.",
            )
    if t in ("matrix", "measurement"):
        values = q["rows" if t == "matrix" else "units"]
        check(
            sequence(values, 1, 50)
            and len(values) == len(set(values))
            and all(text(x, 160) and x.strip() and x not in ("__proto__", "constructor") for x in values),
            f"{label} — enter distinct rows or units.",
        )
    pts = q.get("points", 0)
    check(
        number(pts)
        and 0 <= pts <= 10000
        and (
            not pts
            or q.get("manual")
            or t in SCALE
            or (t in CHOICE and (q.get("correct") or any(o.get("points") for o in q["options"])))
        ),
        f"{label} — choose a correct answer or turn on manual grading.",
    )
    if t in CHOICE and pts and not q.get("manual") and not q.get("correct"):
        check(
            all(o.get("points", 0) <= pts for o in q["options"]),
            f"{label} — a choice cannot award more points than the question is worth.",
        )
    if nested:
        check(
            t not in INFO | {"repeat", "calculated"}
            and not pts
            and not any(
                q.get(k)
                for k in ("when", "hideWhen", "requireWhen", "jump", "endWhen", "flagWhen", "noteWhen")
            ),
            f"{label} — use a simple ungraded field inside this group.",
        )
    if q.get("countFrom"):
        check(t == "repeat", f"{label} — only repeating groups can have a count source.")
    if t == "repeat":
        check(sequence(q["fields"], 1, 30), f"{label} — add between 1 and 30 fields.")
        if q.get("countFrom"):
            check(
                prior.get(q["countFrom"], {}).get("type") == "quantity",
                f"{label} — select an earlier quantity for the number of items.",
            )
            source_min, source_max = bounds(prior[q["countFrom"]])
            check(
                max(lo, source_min) <= min(hi, source_max),
                f"{label} — match the limits to the earlier quantity.",
            )
        fields = set()
        for child in q["fields"]:
            validate_question(child, fields, {}, True)
    elif t == "calculated":
        check(
            q.get("operation") in ("sum", "average", "difference", "product")
            and sequence(q.get("operands"), 1, 50)
            and all(prior.get(x, {}).get("type") in NUMBER for x in q["operands"]),
            f"{label} — choose an operation and earlier numeric questions.",
        )
    for k in ("when", "hideWhen", "requireWhen"):
        if q.get(k):
            rule(q[k], prior, label)
    if t not in INFO:
        prior[i] = q
    for k in ("endWhen", "flagWhen", "noteWhen"):
        if q.get(k):
            rule(q[k], prior, label)
    if q.get("when"):
        check(q["when"] != q.get("hideWhen"), f"{label} — show and hide conditions cannot be identical.")
    if q.get("jump"):
        check(not q.get("endWhen"), f"{label} — choose either a jump or an early finish.")
        rule(q["jump"]["when"], prior, label)


def _mandatory_tests(r):
    """An OR group has alternatives, so no single alternative is mandatory."""
    if not r:
        return
    if "rules" not in r:
        yield r
    elif r["mode"] == "and" or len(r["rules"]) == 1:
        for test in r["rules"]:
            yield from _mandatory_tests(test)


def _check_paths(sections, questions):
    """Reject provably unreachable branches without enumerating possible responses."""

    def redirects(condition, source, answer):
        return (
            condition.get("id") == source and condition.get("op") == "eq" and condition.get("value") == answer
        )

    paths = {}
    destinations = {s["id"]: index for index, s in enumerate(sections)}
    for index, section in enumerate(sections):
        for q in section["questions"]:
            forced = {}
            label = q.get("text", "")[:80] or section["title"][:80]
            error = f"{label} — these conditions cannot all hold. Check the parent answers."
            for condition in (section.get("when"), q.get("when")):
                for test in _mandatory_tests(condition):
                    i = test["id"]
                    # Any successful test, even “blank”, requires an applicable source.
                    for name, choice in paths[i].items():
                        check(forced.setdefault(name, choice) == choice, error)
                    if test["op"] == "eq" and questions[i]["type"] in CHOICE - {"multi"}:
                        check(forced.setdefault(i, test["value"]) == test["value"], error)
            for condition in (section.get("hideWhen"), q.get("hideWhen")):
                if condition and condition.get("op") == "eq":
                    check(forced.get(condition["id"]) != condition["value"], error)
            for source, answer in forced.items():
                parent = questions[source]
                finish = parent.get("endWhen") or {}
                jump = parent.get("jump") or {}
                if not (finish or jump):
                    continue
                check(
                    not redirects(finish, source, answer)
                    and not (
                        jump and destinations[jump["to"]] > index and redirects(jump["when"], source, answer)
                    ),
                    f"{label} — an earlier answer skips this branch. Check navigation.",
                )
            paths[q["id"]] = forced


def validate(doc):
    """Validation runs before publication. Invalid drafts can still be edited."""
    try:
        check(text(doc["title"], 250) and doc["title"].strip(), "Give the form a title.")
        check(
            text(doc.get("description", ""), 5000)
            and text(doc.get("instructions", ""), 5000)
            and image(doc.get("cover")),
            "Check the introductory text and image.",
        )
        check(
            number(doc.get("passing", 80)) and 0 <= doc.get("passing", 80) <= 100,
            "Passing percentage must be between 0 and 100.",
        )
        check(text(doc.get("category", ""), 100), "Check the category.")
        for k in ("theme", "layout", "density", "progress"):
            check(text(doc.get(k, ""), 50), "Check appearance settings.")
        for k in ("release", "shuffleQuestions", "shuffleAnswers"):
            check(type(doc.get(k, False)) is bool, "Check quiz settings.")
        for k in ("maxAttempts", "timeLimit", "minutes"):
            check(
                type(doc.get(k, 0)) is int and 0 <= doc.get(k, 0) <= 100000, "Check time and attempt limits."
            )
        sections = doc["sections"]
        check(sequence(sections, 1, 100), "Use between one and 100 sections.")
        ids, prior, weights, seen = set(), {}, [], set()
        for idx, s in enumerate(sections):
            check(
                key(s["id"])
                and s["id"] not in seen
                and text(s["title"], 250)
                and text(s.get("instructions", ""), 5000),
                "Check section titles and instructions.",
            )
            seen.add(s["id"])
            for k in ("when", "hideWhen"):
                if s.get(k):
                    rule(s[k], prior, s["title"][:80])
            w = s.get("weight", 0)
            check(number(w) and 0 <= w <= 100, "Section weights must be percentages.")
            weights.append(w)
            check(sequence(s["questions"], 0, 500), "Use up to 500 questions.")
            for q in s["questions"]:
                validate_question(q, ids, prior)
                if q.get("jump"):
                    check(
                        q["jump"]["to"] in [x["id"] for x in sections[idx + 1 :]],
                        f"{q['text'][:80]} — jumps must lead to a later section.",
                    )
        check(len(ids) <= 500 and prior, "Include an answerable question and use up to 500 questions.")
        _check_paths(sections, prior)
        check(not any(weights) or math.isclose(sum(weights), 100), "Section weights must total 100%.")
        if any(weights):
            for section, weight in zip(sections, weights):
                check(
                    bool(weight) == any(q.get("points") for q in section["questions"]),
                    f"{section['title'][:80]} — assign weights to every scored section and leave unscored sections unweighted.",
                )
    except (TypeError, KeyError, AttributeError, OverflowError, RecursionError) as e:
        raise ValueError("Check question settings, choices and destinations.") from e


def public_doc(doc, directory=False):
    """Allowlisted presentation only. No scoring keys or review flags."""

    def pick(obj, names):
        return {k: obj[k] for k in names.split() if k in obj}

    def question(q):
        out = pick(
            q,
            "id type text description required image min max units rows countFrom operation operands "
            "when hideWhen requireWhen noteWhen jump endWhen",
        )
        if q["type"] in CHOICE | {"ranking", "matrix"} or (
            directory and q["type"] in DIRECTORY and q.get("options")
        ):
            out["options"] = [pick(o, "id label") for o in q["options"]]
        if q["type"] == "repeat":
            out["fields"] = [question(f) for f in q["fields"]]
        return out

    result = pick(
        doc,
        "title description instructions category minutes theme cover layout density progress "
        "timeLimit shuffleQuestions shuffleAnswers",
    )
    result["sections"] = [
        dict(pick(s, "id title instructions when hideWhen"), questions=[question(q) for q in s["questions"]])
        for s in doc["sections"]
    ]
    return result


def filled(v):
    return v is not None and v != [] and v != {} and (not isinstance(v, str) or bool(v.strip()))


def matches(r, answers, active):
    if "rules" in r:
        return (all if r["mode"] == "and" else any)(matches(x, answers, active) for x in r["rules"])
    i, op, v = r["id"], r["op"], r.get("value")
    if i not in active:
        return False
    a = answers.get(i)
    if not filled(a):
        return op == "blank"
    opts = a if isinstance(a, list) else [a]
    if op in ("any", "all"):
        return (all if op == "all" else any)(x in opts for x in v)
    if op in ("eq", "ne", "includes"):
        try:
            match = v in opts or (number(a) and a == float(v))
        except (ValueError, TypeError):
            match = False
        return (not match) if op == "ne" else match
    if op in ("contains", "notContains"):
        match = v in opts if isinstance(a, list) else str(v).lower() in str(a).lower()
        return (not match) if op == "notContains" else match
    if op in ("blank", "answered"):
        return op == "answered"
    x = float(v)
    return {"gt": a > x, "gte": a >= x, "lt": a < x, "lte": a <= x, "between": a >= x}[op] and (
        op != "between" or a <= float(r["value2"])
    )


def calculation(q, answers):
    vals = [answers.get(i) for i in q["operands"]]
    if not all(number(v) for v in vals):
        return None
    op = q["operation"]
    result = (
        math.prod(vals)
        if op == "product"
        else vals[0] - sum(vals[1:])
        if op == "difference"
        else sum(vals) / len(vals)
        if op == "average"
        else sum(vals)
    )
    check(number(result), f"{q['text'][:80]} — calculation exceeds the allowed range.")
    return round(result, 6)


def entry(q, value, complete, attachments, parent):
    t = q["type"]
    error = f"{q['text'][:80]} — check your response."
    lo, hi = bounds(q)
    if t == "calculated":
        return calculation(q, parent)
    if t == "repeat":
        value = [] if value is None else value
        target = parent.get(q.get("countFrom"), 0) if q.get("countFrom") else None
        check(
            sequence(value, 0, hi)
            and (not complete or (len(value) >= lo and (target is None or len(value) == target))),
            f"{q['text'][:80]} — check the number of items.",
        )
        rows, ids = [], set()
        for item in value:
            check(key(item["id"]) and item["id"] not in ids, error)
            ids.add(item["id"])
            row = dict(id=item["id"], answers={}, notes={})
            for field in q["fields"]:
                receive(field, item, row, complete, attachments, field.get("required"))
            rows.append(row)
        return rows
    if not filled(value):
        return None
    if t in CHOICE | {"matrix", "ranking"}:
        keys = [o["id"] for o in q["options"]]
        if t == "matrix":
            check(
                type(value) is dict
                and (not complete or len(value) == len(q["rows"]))
                and all(k in q["rows"] and v in keys for k, v in value.items()),
                error,
            )
        elif t in ("multi", "ranking"):
            check(
                sequence(value, 1, len(keys))
                and len(set(value)) == len(value)
                and all(v in keys for v in value)
                and (not complete or t != "ranking" or len(value) == len(keys)),
                error,
            )
        else:
            check(value in keys, error)
    elif t in NUMBER | {"measurement"}:
        n = value
        if t == "measurement":
            check(value["unit"] in q["units"], error)
            n = value["value"]
            value = dict(value=n, unit=value["unit"])
        check(number(n) and (not complete or lo <= n <= hi), f"{q['text'][:80]} — check the allowed range.")
        if t in SCALE | {"quantity"}:
            check(type(n) is int and n >= 0, error)
    elif t in FILES:
        check(sequence(value, 1, hi), error)
        clean = []
        for f in value:
            check(
                key(f["id"])
                and f["id"] not in attachments
                and text(f["name"], 255)
                and f["type"] in ("image/jpeg", "image/png", "application/pdf")
                and (t != "photo" or f["type"].startswith("image/"))
                and text(f.get("note", ""), 2000),
                error,
            )
            attachments.append(f["id"])
            clean.append(dict(id=f["id"], name=f["name"], type=f["type"], note=f.get("note", "")))
        return clean
    elif t in DATES:
        check(text(value, 30) and (t != "datetime" or "T" in value), error)
        try:
            DATES[t].fromisoformat(value)
        except ValueError as e:
            raise ValueError(error) from e
    else:
        check(text(value, 10000 if t == "long" else 500), error)
    return value


def receive(q, raw, out, complete, attachments, required):
    i = q["id"]
    v = entry(q, raw.get("answers", {}).get(i), complete, attachments, out["answers"])
    if filled(v):
        out["answers"][i] = v
    else:
        check(
            not required or not complete or (q.get("countFrom") and out["answers"].get(q["countFrom"]) == 0),
            f"{q['text'][:80]} — a response is required.",
        )
    note = raw.get("notes", {}).get(i, "")
    check(text(note, 2000), "Use up to 2,000 characters for notes.")
    if note.strip():
        out["notes"][i] = note
    return v


def points(q, v, grades, score, flags):
    i = q["id"]
    selected = []
    if q["type"] in CHOICE:
        selected = [o for o in q["options"] if o["id"] in (v if type(v) is list else [v])]
    if any(o.get("flag") for o in selected):
        flags.append(i)
    if selected and all(o.get("exclude") for o in selected):
        return 0, 0
    cap = q.get("points", 0)
    if not cap:
        return 0, 0
    earned = 0
    if q.get("manual"):
        if i not in grades:
            score["pending"].append(i)
            return 0, cap
        earned = grades[i]
        check(number(earned) and 0 <= earned <= cap, "Check awarded points against available points.")
    elif q.get("correct"):
        goal, got = set(q["correct"]), {o["id"] for o in selected}
        if q.get("partial"):
            earned = cap * max(0, len(goal & got) - len(got - goal)) / len(goal)
        elif goal == got:
            earned = cap
    elif q["type"] in SCALE:
        earned = cap * (v or 0) / bounds(q)[1]
    else:
        earned = min(cap, sum(o.get("points", 0) for o in selected))
    if earned < cap and q.get("feedback"):
        score["feedback"][i] = q["feedback"]
    return earned, cap


def evaluate(doc, data, complete=False, grades=None):
    """Build an authoritative result from a validated version. Ignore client flags, scores and stale branches."""
    answers, active, flags = {}, set(), []
    score = dict(earned=0, available=0, percent=None, passed=None, pending=[], feedback={})
    result = dict(answers=answers, notes={}, applicable=[], flags=flags, score=score, attachments=[])
    weighted, weights, jump = 0, 0, None

    def hit(r):
        return bool(r) and matches(r, answers, active)

    try:
        check(
            type(data) is dict
            and type(data.get("answers", {})) is dict
            and type(data.get("notes", {})) is dict,
            "Check your answers.",
        )
        for section in doc["sections"]:
            if jump and jump != section["id"]:
                continue
            jump = None
            earned, total = 0, 0
            if section.get("when") and not hit(section["when"]) or hit(section.get("hideWhen")):
                continue
            for q in section["questions"]:
                if q["type"] in INFO or q.get("when") and not hit(q["when"]) or hit(q.get("hideWhen")):
                    continue
                # A dependent group cannot be answered if the earlier quantity is
                # absent. Never leave inaccessible fields blocking completion.
                if q["type"] == "repeat" and q.get("countFrom") and q["countFrom"] not in answers:
                    continue
                if q["type"] == "calculated" and any(x not in active for x in q["operands"]):
                    continue
                i = q["id"]
                required = q.get("required") or hit(q.get("requireWhen"))
                v = receive(q, data, result, complete, result["attachments"], required)
                active.add(i)
                result["applicable"].append(i)
                if complete and hit(q.get("noteWhen")):
                    check(i in result["notes"], f"{q['text'][:80]} — add a note explaining your answer.")
                pts, cap = points(q, v, grades or {}, score, flags)
                earned += pts
                total += cap
                if i not in flags and hit(q.get("flagWhen")):
                    flags.append(i)
                if i in flags and q.get("recommendation", "").strip():
                    result.setdefault("recommendations", {})[i] = q["recommendation"].strip()
                if hit(q.get("endWhen")):
                    jump = True
                    break
                if q.get("jump") and hit(q["jump"]["when"]):
                    jump = q["jump"]["to"]
                    break
            score["earned"] += earned
            score["available"] += total
            if total and section.get("weight"):
                weights += section["weight"]
                weighted += section["weight"] * earned / total
        if score["available"] and not score["pending"]:
            ratio = weighted / weights if weights else score["earned"] / score["available"]
            score.update(
                percent=round(ratio * 100, 2), passed=round(ratio * 100, 9) >= doc.get("passing", 80)
            )
        return result
    except (TypeError, KeyError, AttributeError, OverflowError, RecursionError) as e:
        raise ValueError("Check the response format.") from e
