"""Expected people and coverage from a fixed generator, independent of the application."""
import csv
import json
import random
from functools import lru_cache
from io import BytesIO
from time import perf_counter
from uuid import uuid4

from openpyxl import Workbook
from .lab import checked, login, users

# Approximate central ZIPs for synthetic addresses, ordered within corridors.
MARKETS = """Mentor OH 44060,Cleveland OH 44114,Akron OH 44308,Canton OH 44702,Wooster OH 44691,Mansfield OH 44902,Columbus OH 43215,Dayton OH 45402,Cincinnati OH 45202
Detroit MI 48226,Ann Arbor MI 48104,Lansing MI 48933,Grand Rapids MI 49503
Chicago IL 60601,Joliet IL 60432,Peoria IL 61602,Springfield IL 62701
Indianapolis IN 46204,Fort Wayne IN 46802,Toledo OH 43604
Milwaukee WI 53202,Madison WI 53703,Green Bay WI 54301
Minneapolis MN 55401,St. Paul MN 55101,Duluth MN 55802,Fargo ND 58102
Des Moines IA 50309,Omaha NE 68102,Lincoln NE 68508,Sioux Falls SD 57104
Kansas City MO 64106,Topeka KS 66603,Wichita KS 67202,Dodge City KS 67801
Boston MA 02108,Worcester MA 01608,Providence RI 02903,Springfield MA 01103
Portland ME 04101,Manchester NH 03101,Concord NH 03301,Burlington VT 05401
New York NY 10001,Newark NJ 07102,Stamford CT 06901,Hartford CT 06103
Buffalo NY 14202,Rochester NY 14604,Syracuse NY 13202,Albany NY 12207
Philadelphia PA 19103,Wilmington DE 19801,Baltimore MD 21202,Washington DC 20001
Pittsburgh PA 15222,Wheeling WV 26003,Charleston WV 25301,Beckley WV 25801
Richmond VA 23219,Norfolk VA 23510,Raleigh NC 27601,Durham NC 27701
Charlotte NC 28202,Greenville SC 29601,Columbia SC 29201,Charleston SC 29401
Atlanta GA 30303,Macon GA 31201,Savannah GA 31401
Jacksonville FL 32202,Orlando FL 32801,Tampa FL 33602,Miami FL 33130
Louisville KY 40202,Lexington KY 40507,Knoxville TN 37902,Chattanooga TN 37402
Nashville TN 37201,Memphis TN 38103,Little Rock AR 72201
Birmingham AL 35203,Montgomery AL 36104,Mobile AL 36602,Jackson MS 39201
New Orleans LA 70112,Baton Rouge LA 70801,Lafayette LA 70501,Houston TX 77002
Dallas TX 75201,Fort Worth TX 76102,Oklahoma City OK 73102,Tulsa OK 74103
Austin TX 78701,San Antonio TX 78205,Corpus Christi TX 78401
Denver CO 80202,Colorado Springs CO 80903,Pueblo CO 81003,Cheyenne WY 82001
Phoenix AZ 85004,Tucson AZ 85701,Albuquerque NM 87102,Santa Fe NM 87501
Salt Lake City UT 84101,Boise ID 83702,Missoula MT 59802,Butte MT 59701
Seattle WA 98101,Tacoma WA 98402,Portland OR 97205,Eugene OR 97401
San Francisco CA 94103,San Jose CA 95113,Sacramento CA 95814,Reno NV 89501
Los Angeles CA 90012,Anaheim CA 92805,San Diego CA 92101,Las Vegas NV 89101""".splitlines()


@lru_cache
def anchors():
    with open("data/us_city_anchors.csv") as stream:
        return {(r["city"], r["state"]): (float(r["latitude"]), float(r["longitude"]))
                for r in csv.DictReader(stream)}


def roster(area, size=500, pmt=13, teams=4, bet=8, calibration=5, seed=20270101):
    assert 1 <= size <= 900 and bet >= 2*teams
    rng = random.Random(seed+area)
    towns = [t.rsplit(" ", 2) for t in MARKETS[area % len(MARKETS)].split(",")]
    points = []
    for i in range(size):
        k = int((i/size)**1.35*len(towns))
        city, state, zipcode = towns[k]
        lat, lon = anchors()[city.lower(), state]
        spread = .04 if k == 0 else .021
        x, y = lat+rng.uniform(-spread, spread), lon+rng.uniform(-spread, spread)
        assert 24 < x < 50 and -125 < y < -66
        points.append((k, x, y, city, state, zipcode))
    people, stores = [], []
    points.sort()
    names = ["Avery", "Jordan", "Lane", "Morgan", "Dana", "Cameron", "Sam", "Kai", "Ash",
             "Bailey", "Lee", "Taylor", "Casey", "Blair", "Sky", "Robin", "Chris", "Fin"]
    labels = [f"District {area+1:02} Crew {t+1}" for t in range(teams)]
    roles = ["PMT"]*pmt + ["Calibration"]*calibration + ["Brand Enhancement"]*bet
    for i, role in enumerate(roles):
        j = i if i<pmt else (i-pmt)*pmt//calibration if i<pmt+calibration else (i-pmt-calibration)*pmt//bet
        _, x, y, city, state, _ = points[int((j+.5)*size/pmt)]
        people.append(dict(full_name=f"{names[i%len(names)]} Field{area+1:02}{i+1:02}",
                           employee_number=f"T{area+1:02}{i+1:02}", role=role, home_city=city,
                           home_state=state, home_latitude=round(x,6), home_longitude=round(y,6)))
    for i, (_, x, y, city, state, zipcode) in enumerate(points):
        n = 10000 + ((area*900+i)*7919+seed)%90000
        p = i//38 if (size,pmt)==(500,13) and i<266 else (7+(i-266)//39 if (size,pmt)==(500,13) else i*pmt//size)
        t = i//132 if (size,teams)==(500,4) else i*teams//size
        stores.append(dict(store_number=str(n), store_name=f"Copper Trail {n}", address=f"{n} Fictional Spur",
                           city=city, state=state, zip=zipcode, latitude=round(x,6), longitude=round(y,6),
                           assigned_pmt=people[p]["full_name"], brand_team=labels[t],
                           assigned_calibration=people[pmt+i*calibration//size]["full_name"]))
    return people, labels, stores


def upload(c, uid, kind, rows, conflict=False, reverse=False):
    w = Workbook(write_only=True)
    sheet = w.create_sheet("Coverage")
    keys = list(rows[0])[::(-1 if reverse else 1)]
    sheet.append([k.replace("_"," ").title() for k in keys]+["Region memo"])
    for r in rows:
        sheet.append([r[k] for k in keys]+["Trial"])
    buf = BytesIO()
    w.save(buf)
    path = f"/api/workspaces/{uid}/{kind}-import/"
    opts = dict(content=buf.getvalue(), params={"name":"territory.xlsx"},
                headers={"Content-Type":"application/octet-stream"})
    scan = checked(c.post(path+"preview", **opts))
    opts["params"].update(sheet=scan["sheet"], mapping=json.dumps(scan["mapping"]),
                          fingerprint=scan["fingerprint"], create_employees="false", mode="overwrite")
    opts["headers"]["X-Import-Attempt"] = uuid4().hex
    res = c.post(path+"apply", **opts)
    if conflict:
        assert scan["ownership"]["conflicts"] and res.status_code == 409
        return
    data = checked(res)
    assert not data["errors"], (data["errors"][:1], scan["mapping"])
    return data["created"]


def seed_area(app, area, *, files=False, **kw):
    engine = app.state.engine
    name = f"asm{area+1:02}"
    uid = users(engine)[name]
    c = login(app,name)
    def ingest(kind, rows):
        if files:
            return upload(c,uid,kind,rows,reverse=area%2)
        return mapped_import(engine,name,kind,rows)
    people, labels, stores = roster(area, **kw)
    start = perf_counter()
    with engine.connect() as db:
        if not db.exec_driver_sql(f"select count(*) from fp_{name}.employees").scalar():
            assert ingest("employee", people) == len(people)
        path = f"/api/workspaces/{uid}/employee-teams"
        for j, label in enumerate(labels):
            current = checked(c.get(path))
            if any(r["team_name"]==label for r in current["rows"]):
                continue
            bet = [r["id"] for r in current["people"] if r["role"]=="Brand Enhancement"]
            ids = [b for i,b in enumerate(bet) if (i*len(labels)//len(bet))==j]
            checked(c.post(path,json=dict(team_name=label, team_type="Brand Enhancement",
                                          roster_version=current["roster_version"], members=ids)))
        if not db.exec_driver_sql(f"select count(*) from fp_{name}.stores").scalar():
            assert ingest("store",stores)==len(stores)
        actual = db.exec_driver_sql(f"""select s.store_number,p.full_name,b.team_name,k.full_name
            from fp_{name}.stores s left join fp_{name}.employees p on p.id=s.assigned_pmt_employee_id
            left join fp_{name}.teams b on b.id=s.assigned_brand_team_id
            left join fp_{name}.employees k on k.id=s.assigned_calibration_employee_id where s.active""").all()
        expected = {(r["store_number"],r["assigned_pmt"],r["brand_team"],r["assigned_calibration"]) for r in stores}
        assert len(actual)==len(stores) and set(actual)==expected, (actual[:1],stores[:1])
    return round(perf_counter()-start,3)


def mapped_import(engine, name, kind, rows):
    """Exercise the same post-mapping services on larger loads, including ownership review."""
    import pandas as pd
    from src import asm_ownership, react_employees, react_stores
    from .lab import session
    frame = pd.DataFrame(rows).fillna("").astype(str)
    with session(engine,name) as db:
        args = (db,"fp_"+name,name)
        if kind=="employee":
            result = react_employees.import_employee_workbook(*args,frame,"overwrite",False,"")
        else:
            eligible, review = asm_ownership.workbook(db,frame,True,True)
            assert review and not review["conflicts"]
            result = react_stores.import_workbook(*args,eligible,"overwrite",False,False,create_employees=False)
        assert not result["errors"], result["errors"][:1]
        return result["created"]
