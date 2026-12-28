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
    doc = dict(title="Fictional HVAC", sections=[dict(questions=[
        dict(id="present",text="In service?",type="yesno",options=[dict(id="yes",label="Yes"),dict(id="no",label="No")]),
        dict(id="units",text="Units",type="quantity"),
        dict(id="equipment",text="Equipment",type="repeat",fields=[dict(id="serial",text="Serial",type="text"),
                                                                 dict(id="photos",text="Evidence",type="photo")])])])
    items = [dict(id=str(i),answers=dict(serial=f"unit {i}",photos=[dict(id=f"img{i}",name="unit.jpg",note="OK")])) for i in range(4)]
    data = dict(answers=dict(present="yes",units=4,equipment=items), applicable=["present","units","equipment"],
                notes={"present":"=1+2"},flags=["present"],score=dict(percent=75,passed=False,pending=[]))
    return doc,data


def test_forms_reporting(api_environment):
    doc,data = fixture()
    with api_environment.begin() as db:
        db.execute(text(Path("database_migrations/react_forms_v1.sql").read_text()))
        db.execute(text("insert into fa_forms(id,owner,draft) values('f',1,'{}')"))
        db.execute(text("insert into fa_versions(form_id,version,doc) values('f',1,:doc)"),dict(doc=json.dumps(doc)))
        db.execute(text("""
          insert into fa_assignments(id,form_id,version,user_id,respondent,period,due,store,area_id,info,status,responsibility)
          select i::text,'f',1,10+i,'Fiction '||i,'2027',current_date-1,'S'||i,case when i<3 then 1 else 2 end,
                 jsonb_build_object('asm','Area '||i,'lat',30,'lon',-80),case when i<3 then 'completed' else 'open' end,i::text
          from generate_series(1,5) i
        """))
        db.execute(text("""
           insert into fa_responses(id,form_id,version,participant,attempt,assignment_id,respondent,status,data,submitted_at)
           values ('a','f',1,'1',1,'1','A','submitted',:a,now()),
                  ('b','f',1,'1',2,'1','A','submitted',:b,now()),
                  ('c','f',1,'2',1,'2','B','submitted',:b,now()),
                  ('d','f',1,'x',1,null,'Anonymous','submitted',:b,now()),
                  ('e','f',1,'3',1,'3','Draft','draft',:a,null)
        """), dict(a=json.dumps(data),b=json.dumps(dict(answers={"present":"no"},applicable=["present"]))))
        results = lambda **params: report(db,"f",params,True)
        summary = results()
        t = summary["totals"]
        assert (t["assigned"],t["completed"],t["completion"],t["overdue"]) == (5,2,40,3)
        assert (t["submissions"],t["failed"],t["review"],t["drafts"]) == (4,1,1,1)
        assert summary["charts"][1]["applicable"] == 1
        assert results(version="1",question="present",choice="yes")["totals"]["submissions"] == 1
        assert results(map="1")["points"][0]["latitude"] == 30
        limited = report(db,"f",{},False,[1])
        assert limited["totals"]["submissions"]==3 and not limited["rows"] and not limited["groups"]
        assert "serial" not in str(limited) and "Fiction" not in str(limited)
        for key in ("d","e"):
            with pytest.raises(ApiError):
                report(db,"f",{"id":key},True,[1])
        with pytest.raises(ApiError):
            report(db,"f",{"id":"a"},False)
        book = load_workbook(BytesIO(results(export="xlsx").body))
        assert book["Version 1"].max_row == 8
        assert book["Notes"]["C2"].data_type == "s"
        assert book["Repeated items"].max_row == 9
        assert results(export="pdf").body.startswith(b"%PDF")
        assert results(id="a",export="pdf").body.startswith(b"%PDF")
        assert len(results(id="a")["fields"][2]["items"]) == 4


def test_forms_preview_reports_wrap():
    doc,data=fixture()
    doc["sections"][0]["questions"][0]["text"]="X"*1000
    assert preview_report(doc,data,"pdf").body.startswith(b"%PDF")
    assert preview_report(doc,data,"xlsx").body.startswith(b"PK")
