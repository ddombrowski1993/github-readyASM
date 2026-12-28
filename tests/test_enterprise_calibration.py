from src.react_calibration_schedule import prepare
from src.react_workflows import workspace_session
from test_react_api_postgres import api_environment, private_postgres, react_test_url


def test_replacement_home_coordinates_without_city(api_environment):
    with api_environment.begin() as db:
        db.exec_driver_sql("""
            set local search_path = fp_member;
            update employees set role='Calibration',home_latitude=41,home_longitude=-82,
                home_city=case when id=2 then 'Mentor' end,
                home_state=case when id=2 then 'OH' end;
            update stores set assigned_calibration_employee_id=1
        """)
    args = dict(employee=1,capacity=1,weekdays=["Monday"],direction="closest to start",
                basis="Technician Home Address",start="2028-01-01",end="2028-02-01",name="Winter")
    with workspace_session(api_environment,"fp_member") as db:
        preview = prepare(db,args)
        assert preview["start_label"]=="Technician home"
        assert preview["first_leg_miles"]>0 and not preview["warning"]
        published = prepare(db,dict(args,confirm=True,signature=preview["signature"]),actor="member")
        assert published["created"]==1


def test_calibration_missing_and_placeholder_stores_visible_and_recoverable(api_environment):
    from functools import partial
    import pytest
    from src.calibration_schedule import assigned_calibration_stores
    from src.pmt_schedule_reader import read_query
    from src.react_territories import TerritoryConflict

    with api_environment.begin() as db:
        db.exec_driver_sql("""
            set local search_path = fp_member;
            update employees set role='Calibration',home_latitude=41,home_longitude=-82 where id=1;
            update stores set assigned_calibration_employee_id=1;
            insert into stores
                (store_number, active, assigned_calibration_employee_id, latitude, longitude, created_at, updated_at)
            values ('202',true,1,0,0,now(),now()), ('303',true,1,null,null,now(),now()),
                   ('404',true,1,91,-82,now(),now()), ('505',false,1,0,0,now(),now());
        """)
    args = dict(employee=1, capacity=5, weekdays=["Tuesday"], direction="closest to start",
                basis="Technician Home Address", start="2028-02-29", end="2028-02-29", name="Winter")
    with workspace_session(api_environment, "fp_member") as db:
        preview = prepare(db, args)
        assert [s["store_number"] for s in preview["rows"]] == ["101"]
        assert preview["eligible"] == 1 and preview["total_miles"] < 100
        assert preview["missing_coordinates"] == ["202", "303", "404"]
        assert "202, 303, 404" in preview["warning"] and "505" not in preview["warning"]
        # Existing callers outside React retain the original non-null filter.
        legacy = assigned_calibration_stores(1, query=partial(read_query, session=db))
        assert legacy.store_number.tolist() == ["101", "202", "404"]
    with api_environment.begin() as db:
        db.exec_driver_sql("update fp_member.stores set latitude=40.2,longitude=-82 where id=2")
    with workspace_session(api_environment, "fp_member") as db:
        with pytest.raises(TerritoryConflict):
            prepare(db, dict(args, confirm=True, signature=preview["signature"]), actor="member")
        revised = prepare(db, args)
        assert {s["store_number"] for s in revised["rows"]} == {"101", "202"}
        assert "303, 404" in revised["warning"] and "202" not in revised["warning"]
        saved = prepare(db, dict(args, confirm=True, signature=revised["signature"]), actor="member")
        assert saved["created"] == 2
