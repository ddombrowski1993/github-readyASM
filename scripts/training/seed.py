"""Small fictional Lake District fixture for the isolated recording session."""
import csv
from pathlib import Path
from sqlalchemy import text


def prepare(conn, number):
    conn.exec_driver_sql('set local search_path=fp_outside')
    people = [('Maya','Reed','PMT',None), ('Jordan','Lane','Brand Enhancement',1),
              ('Eli','Park','Calibration',None), ('Avery','Bell','PMT',None)]
    for i,(first,last,role,team) in enumerate(people,1):
        if number == 7 and i == 4:
            role, team = "Brand Enhancement", 1
        if number == 3 and i == 1:
            continue
        conn.execute(text("""insert into employees
            (id,first_name,last_name,full_name,role,team_id,active,monthly_pmt_store_target,
             home_city,home_state,home_latitude,home_longitude,created_at,updated_at)
            values (:i,:first,:last,:name,:role,:team,true,3,'Cleveland','OH',41.49,:lon,now(),now())"""),
            dict(i=i,first=first,last=last,name=first+' '+last,role=role,team=team,lon=-81.69-i*.006))
    conn.exec_driver_sql("select setval('employees_id_seq',4)")
    if number == 7:
        # The directory distinguishes intentional pairings from legacy routing teams.
        conn.exec_driver_sql("""
            insert into public.app_metadata(metadata_key,metadata_value,updated_at)
            select 'hybrid.employee-team.'||current_schema()||'.'||id,created_at::text,now()
            from teams where id=1
        """)
    if number == 3:
        import os
        conn.exec_driver_sql("update employees set team_id=null where id=2")
        if os.environ.get("LESSON") == "03":
            conn.exec_driver_sql("""insert into employees
                (first_name,last_name,full_name,role,employee_number,active,created_at,updated_at)
                values ('Robin','Dale','Robin Dale','Brand Enhancement','LD25',true,now(),now())""")
    with Path(__file__).with_name('Lake-District.csv').open() as file:
        for i,row in enumerate(csv.DictReader(file),1):
            excluded = i == 6
            tech = 4 if number == 3 else None if number == 4 else 1
            conn.execute(text("""insert into stores
                (store_number,store_name,address,city,state,zip,latitude,longitude,active,service_type,
                 assigned_pmt_employee_id,assigned_brand_team_id,assigned_calibration_employee_id,created_at,updated_at)
                 values (:num,:name,:address,'Cleveland','OH',:zip,:lat,:lon,true,:service,:tech,:team,:cal,now(),now())"""),
                dict(num=row['Store Number'],name=row['Store Name'],address=row['Address'],zip=row['ZIP'],
                     lat=row['Latitude'] or 41.505,lon=row['Longitude'] or -81.697,service=row['Service Type'],
                     tech=None if excluded else tech,team=None if excluded else 1,cal=None if excluded else 3))
    if number == 4:
        import os
        if os.environ.get("LESSON") == "04":
            conn.exec_driver_sql("""
                insert into teams (team_name, team_type, active, created_at, updated_at)
                values ('Harbor', 'Brand Enhancement', true, now(), now());
                insert into map_areas (area_name, area_type, team_id, geometry_json, color, active, created_at, updated_at)
                values ('Lakeside', 'Brand Enhancement', 1,
                    '{"type":"Polygon","coordinates":[[[-81.68,41.50],[-81.65,41.50],[-81.65,41.52],[-81.68,41.52],[-81.68,41.50]]]}',
                    '#007d57', true, now(), now());
            """)
        from openpyxl import Workbook
        book = Workbook()
        book.active.append(['Store Number','Assigned PMT'])
        for store in range(4101,4106):
            book.active.append([str(store),'Maya Reed'])
        book.save(Path(os.environ['FILM'])/'Assignments.xlsx')
    if number >= 9:
        operations(conn, number)


def operations(conn, number):
    from src.equipment_reporting_models import EquipmentReportingBase
    EquipmentReportingBase.metadata.create_all(conn)
    conn.exec_driver_sql("""
      insert into schedules(schedule_name,start_date,end_date,status,created_at,updated_at)
      values ('Lake PMT Winter','2027-01-01','2027-02-28','Published',now(),now()),
             ('Lake PMT Fall','2026-09-01','2026-10-31','Published',now(),now());
      insert into pmt_schedule_runs(run_name,cycle_start,cycle_end,months,default_monthly_target,status,created_at,updated_at)
      values ('Lake PMT Winter','2027-01-01','2027-02-28',2,3,'Published',now(),now()),
             ('Lake PMT Fall','2026-09-01','2026-10-31',2,3,'Published',now()-interval '3 months',now());
      insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,
                                 work_type,status,rain_delay,created_at,updated_at)
      select 1, date '2027-01-11'+i, i+1, id,1,1,'PMT','Scheduled',false,now(),now()
      from (select *,id-2 as i from stores where id between 2 and 4) s;
      insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,
                                 work_type,status,rain_delay,created_at,updated_at)
      values (1,'2027-02-02',1,5,1,1,'PMT','Scheduled',false,now(),now()),
             (1,'2027-02-03',2,6,1,1,'PMT','Scheduled',false,now(),now()),
             (2,'2026-09-10',1,2,1,2,'PMT','Completed',false,now(),now());
      insert into equipment_reporting_snapshots
        (cycle,scope_kind,scope_label,as_of,imported_by,filename,worksheet,fingerprint,row_count,validation,status)
      values ('2027-H1','Full regional snapshot','Ohio','2027-01-31','Lake District','January.xlsx','Data','jan',2,'{}','Validated');
      insert into equipment_reporting_work_orders
        select * from fp_member.equipment_reporting_work_orders;
      update equipment_reporting_work_orders set store='4101',store_raw='4101',technician='Maya Reed',
        technician_key='maya reed',dispatched='January';
      insert into pmt_carryover_imports(filename,fingerprint,source_start,source_end,imported_by,raw_row_count,
        cancelled_pm_row_count,unique_store_count,matched_count,unmatched_count,duplicate_wo_count,filters,created_at,updated_at)
      values ('December.csv','dec','2026-07-01','2026-12-31','Lake District',1,1,1,1,0,0,'{}',now(),now());
      insert into pmt_carryover_stores(import_id,store_id,source_start,source_end,source_store_key,store_number,
        cancelled_wo_count,source_detail,status,routing_priority,priority_reason,created_at,updated_at)
      values(1,2,'2026-07-01','2026-12-31','4101','4101',1,'{"work_orders":["PM-1001"]}',
        'Open Carryover',true,'Prior-cycle cancelled WOs',now(),now());
    """)
    if number == 10:
        conn.exec_driver_sql('update stores set assigned_pmt_employee_id=4 where id=4')
        conn.exec_driver_sql("""
          insert into schedules(schedule_name,start_date,end_date,status,created_at,updated_at)
          values ('Lake PMT Summer','2027-07-01','2027-08-31','Published',now(),now());
          insert into pmt_schedule_runs(run_name,cycle_start,cycle_end,months,default_monthly_target,status,created_at,updated_at)
          values ('Lake PMT Summer','2027-07-01','2027-08-31',2,3,'Published',now(),now());
          insert into schedule_items(schedule_id,schedule_date,sequence_number,store_id,employee_id,pmt_schedule_run_id,
                                     work_type,status,rain_delay,created_at,updated_at)
          values (3,'2027-07-12',1,4,1,3,'PMT','Scheduled',false,now(),now());
        """)
