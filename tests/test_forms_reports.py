"""Independent reconciliation, workbooks and permission boundaries on a private PostgreSQL socket."""

from io import BytesIO
import json
from pathlib import Path
import pytest
from openpyxl import load_workbook
from sqlalchemy import text
from src.forms_reports import preview_report, report, ApiError
from test_react_api_postgres import api_environment, private_postgres, react_test_url


def fixture():
    doc = dict(
        title="Fictional HVAC",
        sections=[
            dict(
                questions=[
                    dict(
                        id="present",
                        text="In service?",
                        type="yesno",
                        options=[dict(id="yes", label="Yes"), dict(id="no", label="No")],
                    ),
                    dict(id="units", text="Units", type="quantity"),
                    dict(
                        id="equipment",
                        text="Equipment",
                        type="repeat",
                        fields=[
                            dict(id="serial", text="Serial", type="text"),
                            dict(id="photos", text="Evidence", type="photo"),
                        ],
                    ),
                ]
            )
        ],
    )
    items = [
        dict(
            id=str(i),
            answers=dict(serial=f"unit {i}", photos=[dict(id=f"img{i}", name="unit.jpg", note="OK")]),
        )
        for i in range(4)
    ]
    data = dict(
        answers=dict(present="yes", units=4, equipment=items),
        applicable=["present", "units", "equipment"],
        notes={"present": "=1+2"},
        flags=["present"],
        score=dict(percent=75, passed=False, pending=[]),
    )
    return doc, data


def test_forms_reporting(api_environment):
    doc, data = fixture()
    with api_environment.begin() as db:
        db.execute(text(Path("database_migrations/react_forms_v1.sql").read_text()))
        db.execute(text("insert into fa_forms(id,owner,draft) values('f',1,'{}')"))
        db.execute(
            text("insert into fa_versions(form_id,version,doc) values('f',1,:doc)"), dict(doc=json.dumps(doc))
        )
        db.execute(
            text("""
          insert into fa_assignments(id,form_id,version,user_id,respondent,period,due,store,area_id,info,status,responsibility)
          select i::text,'f',1,10+i,'Fiction '||i,'2027',current_date-1,'S'||i,case when i<3 then 1 else 2 end,
                 jsonb_build_object('asm','Area '||i,'lat',30,'lon',-80),case when i<3 then 'completed' else 'open' end,i::text
          from generate_series(1,5) i
        """)
        )
        db.execute(
            text("""
           insert into fa_responses(id,form_id,version,participant,attempt,assignment_id,respondent,status,data,submitted_at)
           values ('a','f',1,'1',1,'1','A','submitted',:a,now()),
                  ('b','f',1,'1',2,'1','A','submitted',:b,now()),
                  ('c','f',1,'2',1,'2','B','submitted',:b,now()),
                  ('d','f',1,'x',1,null,'Anonymous','submitted',:b,now()),
                  ('e','f',1,'3',1,'3','Draft','draft',:a,null)
        """),
            dict(a=json.dumps(data), b=json.dumps(dict(answers={"present": "no"}, applicable=["present"]))),
        )
        db.execute(
            text("""
           insert into fa_responses(id,form_id,version,participant,attempt,assignment_id,respondent,status,data,superseded)
           values ('stale','f',1,'4',1,'4','Expired','draft',:a,true)
        """),
            dict(a=json.dumps(data)),
        )

        def results(**params):
            return report(db, "f", params, True)

        summary = results()
        t = summary["totals"]
        assert (t["assigned"], t["completed"], t["completion"], t["overdue"]) == (5, 2, 40, 3)
        assert (t["submissions"], t["failed"], t["review"], t["drafts"]) == (4, 1, 1, 1)
        assert summary["charts"][1]["applicable"] == 1
        assert results(version="1", question="present", choice="yes")["totals"]["submissions"] == 1
        assert results(map="1")["points"][0]["latitude"] == 30
        limited = report(db, "f", {}, False, [1])
        assert limited["totals"]["submissions"] == 3 and not limited["rows"] and not limited["groups"]
        assert "serial" not in str(limited) and "Fiction" not in str(limited)
        for key in ("d", "e"):
            with pytest.raises(ApiError):
                report(db, "f", {"id": key}, True, [1])
        with pytest.raises(ApiError):
            report(db, "f", {"id": "a"}, False)
        book = load_workbook(BytesIO(results(export="xlsx").body))
        assert book["Version 1"].max_row == 8
        assert book["Notes"]["C2"].data_type == "s"
        assert book["Repeated items"].max_row == 9
        assert results(export="pdf").body.startswith(b"%PDF")
        assert results(id="a", export="pdf").body.startswith(b"%PDF")
        assert len(results(id="a")["fields"][2]["items"]) == 4

        # A retired attempt must not count as another draft or close an open job.
        rows = results(panel="Records")["rows"]
        assert len(rows) == 7 and len([r for r in rows if r["status"] == "Draft"]) == 1
        assert next(r["status"] for r in rows if r["store"] == "S4") == "Outstanding"
        assert all("fields" not in r for r in rows)
        assert len(results(status="draft", panel="Records")["rows"]) == 1
        assert results(status="review", within="draft")["totals"]["records"] == 0
        assert results(status="review", within="failed")["totals"]["records"] == 1
        assert (
            results(status="failed", version=1, question="present", choice="no")["totals"]["submissions"] == 0
        )
        assert results(min="74.95", max="75.01")["totals"]["submissions"] == 1
        assert results(max=0)["totals"]["submissions"] == 0
        for args in (
            {"max": "nan"},
            {"status": "bad"},
            {"within": "bad"},
            {"store": {}},
            {"asm": "a\x00b"},
            {"version": "1", "question": "present", "choice": "bogus"},
        ):
            with pytest.raises(ApiError):
                results(**args)
        assert report(db, "f", {}, True, [])["totals"]["records"] == 0
        scoped = report(db, "f", {"map": True}, True, [2])
        assert {p["store_number"] for p in scoped["points"]} == {"S3", "S4", "S5"}
        assert all(not p["flag"] and p["response"] is None for p in scoped["points"])
        groups = report(db, "f", {"panel": "Groups", "group": "asm"}, True, [2])["groups"]
        assert len(groups) == 3 and sum(g["completed"] for g in groups) == 0
        assert sum(g["overdue"] for g in groups) == 3
        # Aggregate-only reports ignore probes by respondent, location or answer.
        probe = dict(map=1, panel="Records", status="failed", respondent="A", store="S1")
        assert report(db, "f", probe, False, [1]) == limited
        restricted = load_workbook(BytesIO(report(db, "f", dict(probe, export="xlsx"), False, [1]).body))
        assert restricted.sheetnames == ["Overview"]
        assert all(
            "Fiction" not in str(row) and "unit.jpg" not in str(row)
            for row in list(restricted.active.values)[2:]
        )
        db.execute(
            text("insert into fa_versions(form_id,version,doc) values('f',2,:doc)"),
            dict(doc=json.dumps(dict(doc, title="New wording"))),
        )
        old = load_workbook(BytesIO(results(export="xlsx", version=1, question="present", choice="yes").body))
        assert old["Overview"]["B2"].value == doc["title"]
        assert "In service? = Yes" in old["Overview"]["B3"].value

        # Keep the same bounded group list as the screen and disclose the cap.
        # The detail export must still contain every matching responsibility.
        db.execute(
            text("""
            insert into fa_assignments(id,form_id,version,user_id,respondent,area_id,store,period,
                info,responsibility)
            select 'large'||n,'f',1,1,'Fiction',1,'Site'||n,'Large','{}','Site'||n
              from generate_series(1,501) n
        """)
        )
        grouped = load_workbook(BytesIO(results(export="xlsx", group="store", period="Large").body))
        overview = dict(grouped["Overview"].values)
        assert "First 500 groups" in overview["Group limit"]
        assert len([k for k in overview if str(k).startswith("Site")]) == 500
        assert len(list(grouped["Version 1"].values)) == 502


def test_forms_preview_reports_wrap():
    doc, data = fixture()
    doc["sections"][0]["questions"][0]["text"] = "X" * 1000
    assert preview_report(doc, data, "pdf").body.startswith(b"%PDF")
    book = load_workbook(BytesIO(preview_report(doc, data, "xlsx").body))
    assert "Failed" in dict(book["Overview"].values)["Score"]
    data["score"] = dict(percent=None, pending=["units"])
    pending = load_workbook(BytesIO(preview_report(doc, data, "xlsx").body))
    assert dict(pending["Overview"].values)["Grade"] == "Pending manual review"


def test_matrix_order_and_entered_directory_text():
    # Display the text a guest entered even when it matches an internal suggestion ID.
    doc = dict(
        title="Review",
        sections=[
            dict(
                questions=[
                    dict(
                        id="worker",
                        text="Worker",
                        type="employee",
                        options=[dict(id="A", label="Suggestion")],
                    ),
                    dict(
                        id="grid",
                        text="Grid",
                        type="matrix",
                        rows=["Second", "First"],
                        options=[dict(id="y", label="Yes"), dict(id="n", label="No")],
                    ),
                ]
            )
        ],
    )
    data = dict(answers=dict(worker="A", grid={"First": "y", "Second": "n"}), applicable=["worker", "grid"])
    book = load_workbook(BytesIO(preview_report(doc, data, "xlsx").body))
    fields = dict(book["Overview"].values)
    assert fields["Worker"] == "A" and fields["Grid"] == "Second · No\nFirst · Yes"
