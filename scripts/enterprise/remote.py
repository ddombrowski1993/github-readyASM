"""Small offline rural and border exercise on a newly created disposable PostgreSQL lab."""
import json
import subprocess
from itertools import permutations

from sqlalchemy import text

from . import directory, geography, lab


# Each data row has a distinct fictional business identity. ZIPs are fixtures.
TOWNS = (
    ("Newport", "WA", "99156"), ("Oldtown", "ID", "83822"),
    ("Sandpoint", "ID", "83864"), ("Bonners Ferry", "ID", "83805"),
    ("Troy", "MT", "59935"), ("Libby", "MT", "59923"),
    ("Yaak", "MT", "59935"), ("Troy", "ID", "83871"),
    ("Troy", "MT", "59935"), ("Noxon", "MT", "59853"),
    ("Heron", "MT", "59844"), ("Clark Fork", "ID", "83811"),
)


def exercise(app):
    client = lab.login(app, "asm01")
    base = f"/api/workspaces/{lab.users(app.state.engine)['asm01']}/"
    get = lambda path: lab.checked(client.get(base+path))
    post = lambda path, data: lab.checked(client.post(base+path, json=data))
    stores, goal, result = {}, {}, {}
    for i, (city, state, zipcode) in enumerate(TOWNS, 1):
        x, y = directory.anchors()[city.lower(), state]
        item = dict(store_number=str(78000+i), store_name=f"Fir Valley {city} {i:02}",
                    city=city, state=state, zip=zipcode, latitude=x, longitude=y, address=f"{i} Fictional Pass",
                    service_type={10:"COCM", 11:"CODO"}.get(i, "Standard"))
        goal[i] = item
        values = item.copy()
        if i == 1:
            for issue in (dict(latitude=None, longitude=None), dict(latitude=91), dict(latitude=y,longitude=x)):
                assert client.post(base+"stores", json=dict(item, **issue)).status_code == 400
        if i == 3:
            values.pop("address")
        if i == 7:
            values["zip"] = "10001"
        if i == 8:
            values["latitude"], values["longitude"] = directory.anchors()["troy", "MT"]
        if i == 12:
            values.update(latitude=0, longitude=0)
        created = client.post(base+"stores", json=values)
        if i == 12:
            assert created.status_code == 400
            result["zero_blocked"] = True
            created = client.post(base+"stores", json=item)
        stores[i] = lab.checked(created)["id"]
    assert client.post(base+"stores", json=dict(goal[1],store_number="78001.0")).status_code == 409

    def patch(i, **changes):
        path = "stores/"+str(stores[i])
        return lab.checked(client.patch(base+path, json=dict(version=get(path)["updated_at"], **changes)))

    register = get("store-register")
    assert register["total"] == 12
    assert get("store-register?q=Fir%20Valley%20Troy")["total"] == 3
    assert not get("stores/"+str(stores[3]))["address"]
    assert get("stores/"+str(stores[7]))["zip"] == "10001"
    members = [post("employee-profile", dict(first_name=name,last_name="Trial",role="Brand Enhancement",
                                             employee_number="RID"+name))["id"] for name in ("Sky","Lane")]
    post("employee-teams", dict(team_name="Boundary Crew",team_type="Brand Enhancement",members=members,
                                 roster_version=get("employee-teams")["roster_version"]))
    home = directory.anchors()["post falls", "ID"]
    pmt, calibration = [post("employee-profile", dict(first_name=name, last_name="Trial", role=role,
                        employee_number="RID"+name, home_latitude=home[0], home_longitude=home[1]))["id"]
                        for name, role in (("Avery", "PMT"), ("Alex", "Calibration"))]
    # Recreate a pre-existing placeholder in a disposable fixture only. New writes must reject it.
    with lab.session(app.state.engine, "asm01") as db:
        db.execute(text("""update stores set assigned_pmt_employee_id=:p, assigned_calibration_employee_id=:c
                           where store_number in ('78001','78012')"""), dict(p=pmt, c=calibration))
        db.execute(text("update stores set latitude=0, longitude=0 where store_number='78012'"))
    pool = get("bet-planning?manual=true")
    assert "78012" in {s["store_number"] for s in pool["excluded"]}
    assert {"78010","78011"} <= {s["store_number"] for s in pool["excluded"]}
    draft = dict(team=pool["teams"][0]["id"], start="2028-02-29",end="2028-03-02", weekdays=["Tuesday"],
                 direction="start north", capacity=2, name="Boundary")
    for i in (10,11):
        assert client.post(base+"bet-planning/draft", json=dict(draft,manual=[stores[i]])).status_code == 409
    sample = client.post(base+"bet-planning/draft", json=dict(draft,manual=[stores[1],stores[12]]))
    result["zero_bet_status"] = sample.status_code
    assert sample.status_code == 409
    from src.pmt_planning import DAILY_LIMIT, HOME_ROUTE
    pmt_data = dict(start="2028-02", end="2028-02", technicians=[dict(id=pmt)], default_target=2,
                    name="Boundary", direction=HOME_ROUTE, mode=DAILY_LIMIT, daily_limit=2)
    cal_data = dict(draft, employee=calibration, direction="closest to start", basis="Technician Home Address")
    monthly = dict(pmt_data, direction="North to South", mode="Monthly store list only")
    for payload in (pmt_data, monthly):
        preview_data = post("pmt-planning/draft", payload)
        assert [s["store_number"] for s in preview_data["draft"]] == ["78001"]
        exception, = preview_data["unscheduled"]
        assert exception["Store Number"] == "78012" and "latitude" in exception["Reason"]
        result[payload["mode"]] = exception["Reason"]
    pre = post("calibration-planning/draft", cal_data)
    assert [s["store_number"] for s in pre["rows"]] == ["78001"]
    assert pre["missing_coordinates"] == ["78012"] and "78012" in pre["warning"]
    result["calibration_miles"] = pre["total_miles"]

    date = "2028-02-29"
    route_path = "site-visits/route"
    origin = dict(label="Trial depot",address="Fictional base",latitude=home[0],longitude=home[1])
    def preview(order, mode="custom"):
        params = dict(mode=mode,day=date,start=origin,end="same",
                      stops=[dict(store_id=stores[i],store_number=goal[i]["store_number"]) for i in order])
        return params, client.post(base+route_path,json=dict(params,preview=True))

    assert preview([12])[1].status_code == 400
    patch(12,latitude=goal[12]["latitude"],longitude=goal[12]["longitude"])
    patch(12,latitude=None,longitude=None)
    assert get("store-register")["options"]["missing_count"] == 1
    assert preview([12])[1].status_code == 400
    assert "78012" in {r["store_number"] for r in get("bet-planning?manual=true")["excluded"]}
    patch(12,latitude=goal[12]["latitude"],longitude=goal[12]["longitude"])
    for path, params, key in (("bet-planning/draft", dict(draft, manual=[stores[1], stores[12]]), "rows"),
                              ("calibration-planning/draft", cal_data, "rows"),
                              ("pmt-planning/draft", pmt_data, "draft")):
        restored = post(path, params)[key]
        assert sorted(s["store_number"] for s in restored) == ["78001", "78012"]
    assert preview([5,5])[1].status_code == 400
    twins = lab.checked(preview([5,9])[1])["route"]["stops"]
    assert twins[0]["store_id"] != twins[1]["store_id"] and twins[1]["miles"] == 0

    order = list(range(1,9))
    args, reply = preview(order, "recommended")
    wrong = lab.checked(reply)
    result["misplaced_miles"] = wrong["route"]["miles"]
    old = {s["store_number"]:s for s in wrong["route"]["stops"]}
    assert not old["78003"]["address"] and old["78007"]["zip"] == "10001"
    assert old["78008"]["latitude"] == goal[5]["latitude"]
    for i in (3,7,8):
        patch(i, **{k:goal[i][k] for k in ("address","zip","latitude","longitude")})
    stale = client.post(base+route_path,json=dict(args,signature=wrong["signature"]))
    assert stale.status_code == 409
    assert not get("site-visits/personal?day="+date)["routes"]
    corrected = lab.checked(preview(order, "recommended")[1])
    saved = post(route_path, dict(args,signature=corrected["signature"]))
    actual = get(route_path + "?id=" + str(saved["id"]))
    points = [home]+[(goal[i]["latitude"],goal[i]["longitude"]) for i in order]
    costs = [[geography.distance(a,b)/1.609344 for b in points] for a in points]
    def distance(sequence):
        return sum(costs[i][j] for i,j in zip((0,*sequence),(*sequence,0)))
    best = min(map(distance, permutations(order)))
    saved_order = [int(r["store_number"])-78000 for r in actual["stops"]]
    assert sorted(saved_order)==order and not actual["road"]
    for i, stop in zip(saved_order,actual["stops"]):
        assert all(stop[k]==goal[i][k] for k in ("latitude","longitude","address","city","state","zip"))
    assert abs(distance(saved_order)-best)<0.01 and abs(best-actual["miles"])<0.06
    result.update(stores=12, actual=actual["miles"], best=round(best,3), saved_order=saved_order,
                  border_miles=round(costs[1][2],2), mistaken_marker_miles=round(costs[5][8],2))
    print(json.dumps(result),flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable Python assertions")
    lab.isolate()
    root = lab.start()
    print(root, flush=True)
    try:
        lab.bootstrap(root)
        with lab.api(root) as app:
            lab.onboard(lab.login(app, "steward"), "asm01")
            exercise(app)
    finally:
        subprocess.run(["pg_ctl","-D",root/"data","-m","fast","stop"],check=True)
