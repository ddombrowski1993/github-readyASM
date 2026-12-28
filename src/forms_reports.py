"""Analyze a form within the caller's explicit grant. Read frozen versions, never live directories."""

from collections import defaultdict
from datetime import date
from io import BytesIO
import math
import re

from sqlalchemy import text
from starlette.responses import Response

from src.react_api import ApiError
from src.forms_engine import CHOICE as CHOICES, NUMBER as NUMERIC, text as valid_text

PAGE = 25
ORG = ("director", "rsm", "asm", "team", "service", "state")
STATUS = {
    "submitted": "submitted",
    "assigned": "assignment_id is not null",
    "completed": "done",
    "outstanding": "assignment_id is not null and not done",
    "overdue": "assignment_id is not null and not done and due < local_day",
    "draft": "draft",
    "review": "submitted and flagged",
    "failed": "submitted and failed",
    "graded": "submitted and score is not null",
    "pending": "submitted and pending",
}


def _questions(doc):
    return {q["id"]: q for s in doc["sections"] for q in s["questions"]}


def _number(raw, limit=100):
    try:
        n = int(raw)
        if 0 <= n <= limit:
            return n
    except (ValueError, TypeError):
        pass
    raise ApiError(400, "Choose a valid report range.")


def _source(form_id, params, individual, areas, versions):
    args = dict(fid=form_id)
    criteria = ["true"]
    if areas is not None:
        criteria.append("area_id = any(cast(:areas as integer[]))")
        args["areas"] = list(areas)
    if params.get("version"):
        criteria.append("version=:ver")
        args["ver"] = _number(params["version"], 10**8)
        if args["ver"] not in versions:
            raise ApiError(400, "Choose a published version.")
    if individual:
        for key in (
            *ORG,
            "period",
            "respondent",
            "store",
            "id",
            "status",
            "within",
            "question",
            "choice",
            "group",
        ):
            if key in params and not valid_text(params[key], 500):
                raise ApiError(400, "Check the report filters.")
        # Drilling into one metric must retain the previous status restriction.
        statuses = [params.get("status", ""), *params.get("within", "").split(",")]
        for status in set(filter(None, statuses)):
            if status not in STATUS:
                raise ApiError(400, "Choose a valid status.")
            criteria.append(STATUS[status])
        for key in (*ORG, "period", "respondent", "store", "id"):
            if params.get(key):
                expr = f"info->>'{key}'" if key in ORG else key
                criteria.append(f"{expr} = :{key}")
                args[key] = params[key]
        for key, op in (("from", ">="), ("to", "<=")):
            if params.get(key):
                try:
                    args["d" + key] = date.fromisoformat(params[key])
                except (ValueError, TypeError):
                    raise ApiError(400, "Choose a valid submission date.")
                criteria.append(f"cast(submitted_at at time zone 'UTC' as date){op}:d{key}")
        for key, op in (("min", ">="), ("max", "<=")):
            if params.get(key) not in (None, ""):
                raw = str(params[key])
                if not re.fullmatch(r"[0-9]{1,3}(?:[.][0-9]{1,2})?", raw) or float(raw) > 100:
                    raise ApiError(400, "Choose a score between zero and 100.")
                args[key] = float(raw)
                criteria.append(f"score {op} :{key}")
        if params.get("question"):
            q = _questions(versions.get(args.get("ver"), {"sections": []})).get(params["question"])
            if (
                not q
                or q["type"] not in CHOICES
                or params.get("choice") not in {o["id"] for o in q["options"]}
            ):
                raise ApiError(400, "Choose a published question and answer.")
            criteria.append("submitted and data->'answers'->:qid @> to_jsonb(cast(:choice as text))")
            args.update(qid=q["id"], choice=params.get("choice", ""))
    # A responsibility may have several attempts. Never count its ID more than once.
    source = f"""
       with records as (
       select r.id, a.id assignment_id, coalesce(r.version,a.version) as version,
         a.area_id, a.info, a.store, a.period, a.due,
         cast(now() at time zone coalesce(a.info->>'timezone','UTC') as date) as local_day, a.user_id assigned_to, r.user_id,
         case when r.status='submitted' then r.respondent else a.respondent end respondent,
         r.attempt, r.revision, case when r.status='submitted' then r.identity end as identity_json, r.submitted_at, coalesce(r.status='submitted',false) submitted,
         coalesce(a.status='completed',false) done, coalesce(r.status='draft',false) draft,
         case when r.status='submitted' then r.data end as data,
         case when r.status='submitted' and coalesce(r.data#>>'{{score,pending}}','[]')='[]'
          then cast(r.data#>>'{{score,percent}}' as numeric) end score,
         coalesce(r.data#>>'{{score,passed}}'='false',false) and coalesce(r.data#>>'{{score,pending}}','[]')='[]' failed,
         coalesce(r.data#>>'{{score,pending}}','[]') <> '[]' pending,
         (coalesce(r.data->>'flags','[]') <> '[]' or coalesce(r.data#>>'{{score,pending}}','[]') <> '[]') flagged
       from (select * from public.fa_assignments where form_id=:fid) a
       full join (select * from public.fa_responses where form_id=:fid and not superseded) r on r.assignment_id=a.id
       ), matched as (select * from records where {" and ".join(criteria)})
    """
    return source, args


TOTALS = f"""
count(distinct assigned_to) people,
count(distinct nullif(store,'')) filter(where assignment_id is not null) locations,
count(distinct user_id) filter(where submitted) respondents,
count(distinct nullif(store,'')) filter(where submitted) submitted_stores,
count(distinct assignment_id) assigned,
count(distinct assignment_id) filter(where done) completed,
count(distinct assignment_id) filter(where {STATUS["overdue"]}) overdue,
count(*) filter(where draft) drafts,
count(*) filter(where submitted) submissions,
count(*) filter(where submitted and flagged) review,
count(*) filter(where submitted and pending) pending,
count(*) filter(where submitted and failed) failed,
cast(round(avg(score),1) as float) average,
count(*) records
"""


def _totals(row):
    row = dict(row)
    row["outstanding"] = row["assigned"] - row["completed"]
    row["completion"] = round(100 * row["completed"] / row["assigned"], 1) if row["assigned"] else None
    return row


def _charts(query, versions, individual):
    # Only aggregate the types that can be plotted. No free text in aggregate-only reports.
    choice, numeric = set(), set()
    for doc in versions.values():
        for key, q in _questions(doc).items():
            if q["type"] in CHOICES:
                choice.add(key)
            if q["type"] in NUMERIC:
                numeric.add(key)
    applicable = {
        (r.version, r.qid): r.n
        for r in query("""
       select version,qid,count(*) n from matched,
       lateral jsonb_array_elements_text(data->'applicable') qid
       where submitted group by version,qid""")
    }
    answered = {}
    if numeric or choice:
        answered = {
            (r.version, r.key): r
            for r in query(
                """
           select version,key,count(*) n, cast(sum(case when jsonb_typeof(value)='number'
             then cast(value as numeric) end) as float) total
           from matched, lateral jsonb_each(data->'answers')
           where submitted and key=any(cast(:keys as text[])) group by version,key""",
                keys=list(numeric | choice),
            )
        }
    counts = defaultdict(dict)
    if choice:
        for r in query(
            """
            select version,key,option_id,count(*) n from matched, lateral jsonb_each(data->'answers') a,
            lateral jsonb_array_elements_text(case when jsonb_typeof(a.value)='array'
             then a.value else jsonb_build_array(a.value) end) option_id
            where submitted and key=any(cast(:keys as text[])) group by version,key,option_id""",
            keys=list(choice),
        ):
            counts[r.version, r.key][r.option_id] = r.n
    for version, doc in versions.items():
        for key, q in _questions(doc).items():
            lookup = (version, key)
            row = answered.get(lookup)
            if q["type"] not in CHOICES | NUMERIC or not applicable.get(lookup):
                continue
            chart = dict(
                version=version,
                label=q["text"],
                applicable=applicable[lookup],
                answered=row.n if row else 0,
                options=[],
            )
            if individual:
                chart.update(key=key)
            if q["type"] in CHOICES:
                chart["options"] = [
                    dict(
                        label=o["label"],
                        count=counts[lookup].get(o["id"], 0),
                        **({"id": o["id"]} if individual else {}),
                    )
                    for o in q["options"]
                ]
            elif row and row.total is not None and math.isfinite(row.total):
                chart.update(total=row.total, mean=round(row.total / row.n, 2))
            yield chart


def _answer(q, value):
    if value is None:
        return ""
    # Directory suggestions are saved as entered text. Only enumerated answers
    # use option IDs, even when free text happens to equal a suggestion ID.
    labels = (
        {o["id"]: o["label"] for o in q["options"]} if q["type"] in CHOICES | {"ranking", "matrix"} else {}
    )
    if q["type"] == "repeat":
        return f"{len(value)} items"
    if q["type"] in ("file", "photo"):
        return "\n".join(f"{f['name']} {f.get('note', '')} · {f['id']}" for f in value)
    if q["type"] == "measurement":
        return f"{value['value']} {value['unit']}"
    if isinstance(value, list):
        return " · ".join(labels.get(v, str(v)) for v in value)
    if isinstance(value, dict):
        return "\n".join(
            f"{k} · {labels.get(value[k], value[k])}" for k in q.get("rows", value) if k in value
        )
    return labels.get(value, value)


def _details(questions, data):
    # JSONB object order is not the questionnaire order. Repeated fields use
    # their frozen field sequence and have no additional visibility conditions.
    visible = set(data["applicable"]) if "applicable" in data else questions
    for key, q in questions.items():
        if key not in visible:
            continue
        value = data["answers"].get(key)
        item = dict(
            id=key,
            label=q["text"],
            value=_answer(q, value),
            note=data.get("notes", {}).get(key),
            flag=key in data.get("flags", []),
            files=[],
            items=[],
            recommendation=(data.get("recommendations") or {}).get(key),
        )
        if q["type"] in ("file", "photo"):
            item.update(files=value or [], value="")
        if q["type"] == "repeat":
            item["items"] = [
                dict(id=r["id"], fields=list(_details({f["id"]: f for f in q["fields"]}, r)))
                for r in value or []
            ]
        if q.get("manual") and (
            key in (data.get("score") or {}).get("pending", []) or key in data.get("grades", {})
        ):
            item["points"] = q.get("points", 0)
        yield item


def _record(row, questions=None):
    info = row.info or {}
    status = "Submitted" if row.submitted else "Draft" if row.draft else "Outstanding"
    record = dict(
        id=row.id if row.submitted else None,
        version=row.version,
        status=status,
        revision=row.revision,
        identity=" · ".join(f"{k.title()} {v}" for k, v in (row.identity_json or {}).items() if v),
        person=row.respondent or ("Anonymous" if row.submitted else "Unassigned"),
        attempt=row.attempt,
        store=row.store,
        due=str(row.due) if row.due else None,
        period=row.period,
        score=row.score,
        date=row.submitted_at.isoformat() if row.submitted_at else None,
        flag=row.submitted and row.flagged,
        pending=row.submitted and row.pending,
        failed=row.submitted and row.failed,
        overdue=row.overdue,
        **{k: info.get(k) for k in ORG},
    )
    if questions is not None and row.submitted:
        record.update(
            fields=list(_details(questions, row.data)),
            grades=row.data.get("grades", {}),
            earned=(row.data.get("score") or {}).get("earned"),
            available=(row.data.get("score") or {}).get("available"),
        )
    return record


_COLUMNS = """
id,version,revision,identity_json,submitted,draft,respondent,attempt,store,due,period,cast(score as float) score,
submitted_at,flagged,pending,failed,info,coalesce(not done and due < local_day,false) overdue
"""


def report(connection, form_id, params, individual, areas=None):
    versions = dict(
        connection.execute(
            text("""
        select version,doc-'cover' from public.fa_versions where form_id=:fid order by version desc
    """),
            {"fid": form_id},
        ).all()
    )
    if not versions:
        raise ApiError(400, "Publish a version to view results.")
    export = params.get("export")
    source, args = _source(form_id, params, individual, areas, versions)
    title = versions[args.get("ver", next(iter(versions)))]["title"]

    def query(sql, stream=False, **kwargs):
        stmt = text(source + sql)
        if stream:
            stmt = stmt.execution_options(yield_per=200)
        return connection.execute(stmt, {**args, **kwargs}).mappings()

    if params.get("id"):
        if not individual:
            raise ApiError(403, "Review permission required.")
        row = query(f"select {_COLUMNS},data from matched where submitted").first()
        if not row:
            raise ApiError(404, "Submission not available.")
        doc = versions[row.version]
        record = _record(row, _questions(doc))
        record["title"] = doc["title"]
        record["inspection"] = doc.get("category") == "Inspection"
        return _individual(record, export) if export else record

    if individual and params.get("map"):
        points = [
            dict(
                id=i,
                store_number=r.store,
                latitude=r.lat,
                longitude=r.lon,
                response=r.id,
                overdue=r.overdue,
                flag=r.flagged and r.submitted,
                submitted=r.submitted,
                person=r.respondent,
            )
            for i, r in enumerate(
                query("""
                    select store,cast(info->>'lat' as float) lat,cast(info->>'lon' as float) lon,
                      case when submitted then id end id,not done and due<local_day overdue,
                      flagged,submitted,respondent from matched where info->>'lat' is not null
                      and info->>'lon' is not null order by store,assignment_id,id limit 20001""")
            )
        ]
        return dict(points=points[:20000], truncated=len(points) > 20000, versions=list(versions))

    page = _number(params.get("page", 0), 10**7)
    panel = params.get("panel") if individual and not export else None
    # Navigating a record page needs neither historical distributions nor organization rollups.
    if panel == "Records":
        count = query("select count(*) n from matched").one().n
        page_rows = query(
            f"""
            select {_COLUMNS} from matched order by submitted_at desc nulls last, due, assignment_id, id
            limit :n offset :start""",
            n=PAGE,
            start=PAGE * page,
        )
        return dict(
            versions=list(versions),
            totals=dict(records=count),
            pageSize=PAGE,
            rows=[_record(row) for row in page_rows],
        )
    data = dict(
        versions=list(versions),
        totals=_totals(query(f"select {TOTALS} from matched").one()),
        charts=[] if panel == "Groups" else list(_charts(query, versions, individual)),
        groups=[],
        rows=[],
        pageSize=PAGE,
    )
    data["trend"] = (
        []
        if panel == "Groups"
        else [
            dict(r)
            for r in query("""
      select to_char(submitted_at at time zone 'UTC','YYYY-MM') as month,count(*) submissions from matched
      where submitted group by month order by month desc limit 24""")
        ]
    )
    if individual and panel != "Summary":
        group = params.get("group", "asm")
        by = (
            f"info->>'{group}'"
            if group in ORG
            else group
            if group in ("period", "respondent", "store")
            else "period"
        )
        data["groups"] = [
            _totals(r)
            for r in query(f"""
            select {by} label,{TOTALS} from matched where nullif({by},'') is not null
            group by label order by label limit 501""")
        ]
    if export:
        labels = [
            f"{k} = {v}"
            for k, v in params.items()
            if v not in (None, "")
            and (individual or k == "version")
            and k
            in (
                *ORG,
                "from",
                "to",
                "min",
                "max",
                "group",
                "status",
                "within",
                "period",
                "respondent",
                "store",
                "version",
            )
        ]
        if "qid" in args:
            q = _questions(versions[args["ver"]])[args["qid"]]
            option = next(o["label"] for o in q["options"] if o["id"] == args["choice"])
            labels.append(q["text"] + " = " + option)
        filters = " · ".join(labels)
        if export == "pdf":
            return _pdf(title, data, filters)
        if export != "xlsx":
            raise ApiError(400, "Choose PDF or Excel.")
        rows = (
            query(
                f"select {_COLUMNS},data from matched order by submitted_at desc nulls last,id", stream=True
            )
            if individual
            else ()
        )
        return _book(title, data, filters, versions, rows)
    if individual and not panel:
        data["rows"] = [
            _record(row)
            for row in query(
                f"""
            select {_COLUMNS} from matched order by submitted_at desc nulls last, due, assignment_id, id
            limit :n offset :start""",
                n=PAGE,
                start=PAGE * page,
            )
        ]
    return data


LABELS = {
    "assigned": "Responsibilities",
    "completed": "Completed",
    "completion": "Completion %",
    "outstanding": "Outstanding",
    "overdue": "Overdue",
    "submissions": "Submitted attempts",
    "drafts": "Drafts",
    "review": "For review",
    "pending": "Awaiting grade",
    "failed": "Failed",
    "average": "Mean score %",
    "people": "Assigned people",
    "locations": "Assigned stores",
    "respondents": "Distinct signed-in accounts",
    "submitted_stores": "Stores with submissions",
}
META = (
    "id version person identity attempt date store period due status overdue score pending failed flag".split()
    + list(ORG)
)


class _Selection(str):
    """Distinguish generated percentages from arbitrary respondent text."""


def _lines(title, data, filters, record):
    yield "Form", title
    if record:
        labels = {"id": "Response", "identity": "Self-reported details", "rsm": "RSM", "asm": "ASM"}
        for key in META:
            if key in ("pending", "failed", "overdue", "flag"):
                continue
            if record.get(key) is not None and record.get(key) != "":
                value = record[key]
                if key == "score":
                    value = f"{value}% · " + ("Failed" if record.get("failed") else "Passed")
                yield labels.get(key, key.title()), str(value)
        if record.get("pending"):
            yield "Grade", "Pending manual review"
        if record.get("flag"):
            yield "Review", "Flagged"
        for item in record["fields"]:
            yield ("Review · " if item["flag"] else "") + item["label"], _description(item)
            for i, group in enumerate(item["items"], 1):
                for field in group["fields"]:
                    yield f"{i}. {field['label']}", _description(field)
        return
    yield "Filters", filters or "All accessible records"
    for k, label in LABELS.items():
        yield label, str(data["totals"][k]) if data["totals"][k] is not None else "—"
    yield "Completion", "Completed / assigned in the filtered records."
    if len(data["groups"]) > 500:
        yield (
            "Group limit",
            (
                "First 500 groups shown. Totals cover all matching records. "
                "Narrow the filters to see more groups."
            ),
        )
    for g in data["groups"][:500]:
        yield (
            g["label"],
            f"{g['completed']} of {g['assigned']} completed · {g['overdue']} overdue · {g['submissions']} submitted",
        )
    for t in data["trend"]:
        yield t["month"], f"{t['submissions']} submitted"
    for c in data["charts"]:
        yield f"V{c['version']} · {c['label']}", f"{c['answered']} answered · {c['applicable']} applicable"
        if "mean" in c:
            yield "Mean", c["mean"]
            yield "Total", c["total"]
        for o in c["options"]:
            yield (
                "   " + o["label"],
                _Selection(f"{o['count']} selected · {100 * o['count'] / c['applicable']:.1f}%"),
            )


def _description(item):
    result = str(item["value"]) if item["value"] != "" else ""
    for f in item["files"]:
        result += f"{f['name']} · {f['id']}\n{f.get('note', '')}\n"
    if item["note"]:
        result += "\nNote · " + item["note"]
    if item.get("recommendation"):
        result += "\nSuggested action · " + item["recommendation"]
    return result or "—"


def _download(out, fmt):
    mime = (
        "application/pdf"
        if fmt == "pdf"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return Response(
        out.getvalue(),
        media_type=mime,
        headers={
            "Content-Disposition": f'attachment; filename="FieldPlanner-results.{fmt}"',
            "Cache-Control": "private, no-store",
        },
    )


def _pdf(title, data=None, filters="", record=None):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.utils import simpleSplit
    from reportlab.lib.textsplit import wordSplit

    out = BytesIO()
    c = Canvas(out, pagesize=(612, 792))
    c.setTitle("Field Planner  /  Forms & Assessments")

    def start():
        c.setFillColorRGB(0.06, 0.19, 0.27)
        c.rect(0, 730, 612, 62, fill=1, stroke=0)
        c.setFillColorRGB(1, 1, 1)
        c.setFont("Helvetica-Bold", 14)
        c.drawString(34, 754, "Field Planner    /    " + ("Response" if record else "Results & analytics"))
        c.setFillColorRGB(0.3, 0.4, 0.47)
        c.setFont("Helvetica", 9)
        c.drawString(34, 24, "Private   /   Forms & Assessments")
        c.drawRightString(577, 24, f"Page {c.getPageNumber()}")
        return 700

    y = start()

    def wrap(value, font):
        for line in simpleSplit(str(value), font, 10, 258):
            if c.stringWidth(line, font, 10) <= 258:
                yield line
            else:
                for _, piece in wordSplit(line, 258, font, 10):
                    yield piece

    from itertools import zip_longest

    for label, value in _lines(title, data, filters, record):
        lines = list(zip_longest(wrap(label, "Helvetica-Bold"), wrap(value, "Helvetica"), fillvalue=""))
        if y < min(680, 50 + 14 * len(lines)):
            c.showPage()
            y = start()
        if isinstance(value, _Selection):
            share = float(value.rsplit(" ", 1)[1][:-1])
            c.setFillColorRGB(0.84, 0.95, 0.92)
            c.rect(315, y - 4, 259 * share / 100, 16, fill=1, stroke=0)
        for left, right in lines:
            if y < 55:
                c.showPage()
                y = start()
            c.setFillColorRGB(0.01, 0.37, 0.32)
            c.setFont("Helvetica-Bold", 10)
            c.drawString(34, y, left)
            c.setFillColorRGB(0.06, 0.19, 0.27)
            c.setFont("Helvetica", 10)
            c.drawString(315, y, right)
            y -= 14
        c.setStrokeColorRGB(0.86, 0.9, 0.92)
        c.line(34, y, 578, y)
        y -= 9
    c.save()
    return _download(out, "pdf")


def _book(title, data=None, filters="", versions=None, rows=(), record=None):
    from openpyxl import Workbook
    from src.turnover_exports import _sheet, _excel_cell

    book = Workbook(write_only=True)
    invalid = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")

    def clean(v):
        return invalid.sub("", v) if isinstance(v, str) else v

    def sheet(name, headers, widths):
        sh = _sheet(book, name, widths, "B2")
        sh.oddHeader.left.text = "Field Planner  /  Forms & Assessments"
        sh.row_dimensions[1].height = 38 if name == "Overview" else 68
        sh.append([_excel_cell(sh, clean(h), heading=True) for h in headers])

        def append(values):
            # Write-only mode, literal strings including leading '='.
            from openpyxl.cell import WriteOnlyCell

            def cell(v):
                if not isinstance(v, str):
                    return v
                v = clean(v)
                if not v.startswith(("=", "#")):
                    return v
                obj = WriteOnlyCell(sh, value=v)
                obj.data_type = "s"
                return obj

            if name == "Overview":
                sh.append([_excel_cell(sh, clean(v), emphasis=i == 0) for i, v in enumerate(values)])
            else:
                sh.append([cell(v) for v in values])

        return append

    summary = sheet("Overview", ["Field Planner", "Response" if record else "Results & analytics"], [55, 63])
    for line in _lines(title, data, filters, record):
        summary(line)
    if rows or record:
        notes = sheet("Notes", ["Response", "Question", "Note"], [40, 46, 68])
        items = sheet(
            "Repeated items",
            ["Response", "Group", "Item", "Question", "Answer", "Note"],
            [40, 32, 40, 36, 54, 40],
        )

        def supporting(rec):
            for item in rec["fields"]:
                if item["note"]:
                    notes([rec["id"], item["label"], item["note"]])
                if item.get("recommendation"):
                    notes([rec["id"], item["label"], "Suggested action · " + item["recommendation"]])
                for group in item["items"]:
                    for f in group["fields"]:
                        items([rec["id"], item["label"], group["id"], f["label"], _description(f), f["note"]])

        if record:
            supporting(record)
        versions_used = {}
        for row in rows:
            if row.version not in versions_used:
                questions = _questions(versions[row.version])
                write = sheet(
                    f"Version {row.version}",
                    [k.title() for k in META] + [q["text"] for q in questions.values()],
                    [40] + [23] * (len(META) - 1) + [36] * len(questions),
                )
                versions_used[row.version] = (questions, write)
            questions, write = versions_used[row.version]
            rec = _record(row, questions)
            answered = {}
            if row.submitted:
                supporting(rec)
                answered = {
                    item["id"]: _description(item) if item["files"] else item["value"]
                    for item in rec["fields"]
                }
            write([rec[k] for k in META] + [answered.get(key) for key in questions])
    out = BytesIO()
    book.save(out)
    return _download(out, "xlsx")


def _individual(record, fmt):
    if fmt not in ("pdf", "xlsx"):
        raise ApiError(400, "Choose PDF or Excel.")
    return (_pdf if fmt == "pdf" else _book)(record["title"], record=record)


def preview_report(doc, data, fmt):
    score = data.get("score") or {}
    return _individual(
        dict(
            id="Preview",
            title=doc["title"],
            fields=list(_details(_questions(doc), data)),
            score=score.get("percent"),
            failed=score.get("passed") is False,
            pending=bool(score.get("pending")),
            flag=bool(data.get("flags")),
        ),
        fmt,
    )
