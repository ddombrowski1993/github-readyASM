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
