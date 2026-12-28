"""Additional inputs for the private training workspace."""
import os
from pathlib import Path
from seed import prepare


def populate(conn, n, engine, monkeypatch):
    prepare(conn, 9 if n in (20,22,23,25,29,30,32,33,34,39,46) else 6)
    if n in (25,26,27,29,34,38):
        conn.exec_driver_sql("""
            alter table public.app_users add column updated_at timestamp, add column street_address text,
                add column position_title text, add column s_number text, add column city text,
                add column state text, add column zip_code text, add column secret_question text, add column secret_answer_hash text;
            select setval('public.app_users_id_seq', 5);
        """)
        if n in (26,27,38):
            conn.exec_driver_sql("update public.app_users set account_role='Admin' where id=4")
    if n in (25,34):
        conn.exec_driver_sql("update public.app_users set account_role='Manager' where id=4")
        conn.exec_driver_sql("update public.app_users set manager_user_id=null, first_name='North', last_name='Shore' where id=3")
    if n == 34:
        monkeypatch.setenv("FILM_ROLE", "manager")
        conn.exec_driver_sql("""
            update public.app_users set manager_user_id=2,account_role='User' where id in (3,4);
            update fp_member.equipment_reporting_work_orders set director='Great Lakes', rsm='North Region',
             asm='North Shore',asm_key='north shore', technician='Kai Morgan', technician_key='kai morgan';
            update equipment_reporting_work_orders set director='Great Lakes', rsm='Central Region',
             asm='Lake District',asm_key='lake district',wo=concat('Lake-',wo),status='Closed Complete',raw_status='Closed Complete';
        """)
    if n in (22,32):
        conn.exec_driver_sql("update public.app_users set account_role='Manager' where id=4")
        conn.exec_driver_sql("update stores set assigned_pmt_employee_id=4 where store_number='4104'")
        from sqlalchemy import text
        conn.execute(text(Path("database_migrations/gps.sql").read_text()))
    if n == 47:
        conn.exec_driver_sql("""update stores set store_number='20405',address='75 Sample Way'
                                where store_number='4101'""")
    if n == 41:
        conn.exec_driver_sql(Path('database_migrations/asm_store_transfers.sql').read_text())
        conn.exec_driver_sql('''
            insert into public.fp_asm_members values (3,'OH'),(4,'OH');
            update public.app_users set first_name='North',last_name='Shore' where id=3;
            update employees set employee_number='LD24' where id=1;
            insert into fp_member.employees(full_name,employee_number,role,active,created_at,updated_at)
            values ('Maya Reed','LD24','PMT',true,now(),now());
        ''')
        conn.exec_driver_sql(Path('database_migrations/asm_store_ownership.sql').read_text())
    if n == 39:
        conn.exec_driver_sql('''insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,
            work_type,status,team_id,rain_delay,created_at,updated_at)
            select 1,current_date,1,id,'Brand Enhancement','Scheduled',1,false,now(),now()
            from stores where store_number='4101' ''')
    if n == 30:
        conn.exec_driver_sql("update employees set active=false where id=4")
    if n in (21,31):
        orders()
    if n in (19,25):
        forecast(conn,monkeypatch)
    if n == 19:
        snow_example(conn, monkeypatch)


def forecast(conn, monkeypatch):
    # Feed fictional provider observations through the real application risk calculations.
    import json
    from io import BytesIO
    from urllib.parse import parse_qs,urlsplit
    from datetime import datetime,timedelta
    from zoneinfo import ZoneInfo
    from src import weather
    days=[(datetime.now(ZoneInfo('America/New_York')).date()+timedelta(days=i)).isoformat() for i in range(7)]
    conn.exec_driver_sql("update teams set city='Cleveland',state='OH'")
    def provider(request,timeout):
        url=urlsplit(request.full_url)
        args=parse_qs(url.query)
        if 'geocoding' in url.netloc:
            payload={'results':[dict(name=args['name'][0],admin1='Ohio',country_code='US',latitude=41.49,longitude=-81.69)]}
        elif 'daily' in args:
            payload={'daily':dict(time=days,weather_code=[0,95,61,3,0,2,0],temperature_2m_max=[55]*7,
                    temperature_2m_min=[39]*7,precipitation_probability_max=[0,85,70,45,0,20,0],
                    precipitation_sum=[0,.51,.3,0,0,0,0],wind_gusts_10m_max=[12,42,20,10,11,10,8])}
        else:
            payload={'hourly':dict(time=[days[1]+'T10:00',days[1]+'T11:00'],weather_code=[95,61],
                                   precipitation=[.2,.1],precipitation_probability=[85,65])}
        return BytesIO(json.dumps(payload).encode())
    monkeypatch.setattr(weather,'urlopen',provider)


def orders():
    from openpyxl import Workbook
    for name in ('January','February'):
        book=Workbook()
        sheet=book.active
        sheet.title='Orders'
        sheet.append(['Work Order','Status','Store Number','PM Technician','Line of Service','Category','Created Date','Priority','Closed By','Actual Work Duration','Short Description'])
        for i in range(1,6):
            closed=i in (2,4) or i==1 and name=='February'
            tech='Maya Reed' if i<4 else 'Avery Bell'
            sheet.append([f'WO-80{i}','Closed Complete' if closed else 'Open',str(4101 if i<3 else 4100+i),tech,
                          'Maintenance','Cooling' if i<3 else 'Lighting',f'2027-01-0{i}','Normal', tech if closed else None,
                          25+i*20 if closed else None,'Check fan' if i<3 else 'Replace lamp'])
        book.save(Path(os.environ['FILM'])/(name+'.xlsx'))

def snow_example(conn, monkeypatch):
    """Practice amounts on public NWS Cleveland forecast cells. Never request a live forecast."""
    from datetime import datetime, timedelta, timezone
    import json
    from sqlalchemy import text
    from src import react_snow, react_snow_model

    rows = json.loads(Path(__file__).with_name('snow-example.json').read_text())
    start = datetime.now(timezone.utc).replace(minute=0,second=0,microsecond=0)
    start -= timedelta(hours=start.hour % 6)
    for row in rows:
        conn.execute(text("""update stores set latitude=:lat, longitude=:lon, city=:city, zip=null,
            assigned_brand_team_id=null, address='Practice lot ' || :store where store_number=:store"""), row)

    def lookup(path, seconds):
        if path.startswith('points/'):
            row = next(r for r in rows if path == f"points/{r['lat']:.4f},{r['lon']:.4f}")
            from zoneinfo import ZoneInfo
            return f"gridpoints/CLE/{row['x']},{row['y']}", ZoneInfo("America/New_York"), row['city'], "OH"
        row = next(r for r in rows if path == f"gridpoints/CLE/{r['x']},{r['y']}")
        records = [{"validTime":(start+timedelta(hours=i*6)).isoformat()+"/PT6H",
                    "value":row['mm']/2 if i in (4,5) else 0} for i in range(29)]
        return {"values":records, "uom":"wmoUnit:mm"}, start, {"type":"Polygon","coordinates":[row['ring']]}
    monkeypatch.setattr(react_snow, "_cached", lookup)
    # The practice storm falls in the first two days. Later practice periods
    # stay dry so the same five lots can be followed across outlooks.
    def extension(point, now):
        return start, [(start+timedelta(hours=i*6), start+timedelta(hours=(i+1)*6), 0)
                       for i in range(29, 60)]
    monkeypatch.setattr(react_snow_model, "forecast", extension)
