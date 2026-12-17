"""Bounded, module-filtered lookups. Never project private addresses or operational notes."""
from datetime import date

from sqlalchemy import inspect, text

from src import hybrid_modules as modules
from src.react_support import prefix


def search(session, workspace, slug, enabled, query):
    if not query or len(query)>120 or "\x00" in query:
        raise ValueError("Enter up to 120 characters.")
    results = []
    schema = session.scalar(text("select current_schema()"))
    tables = set(inspect(session.connection()).get_table_names(schema=schema))
    args = dict(today=date.today().isoformat(),q=query.lower(),slug=slug,prefix=prefix(workspace)+"%")

    def collect(kind, page, sql):
        # SQL fragments below are fixed projections. All request values use binds.
        hits = session.execute(text(f"""
            select *, lower(title)=:q as exact from ({sql}) entries
            where strpos(lower(concat_ws(' ',title,subtitle)),:q)>0
            order by lower(title)=:q desc, strpos(lower(title),:q)=1 desc, title, id limit 6
        """),args).mappings()
        for hit in hits:
            results.append(dict(page=page,kind=kind,**dict(hit)))

    if enabled["Stores"]:
        collect("Store","Stores","""
            select id,store_number as title,concat_ws(' · ',store_name,address,city,state,zip) as subtitle
            from stores where active
        """)
    if enabled["Employees"]:
        collect("Employee","Employees","""
            select id,full_name as title,concat_ws(' · ',employee_number,role) as subtitle
            from employees where active
        """)
        from src.react_employees import DIRECTORY_IDS
        collect("Team","Employees",f"select id,team_name as title,team_type as subtitle from teams where id in ({DIRECTORY_IDS})")
        for kind in ("Warehouse","RMT","Contact"):
            collect(kind,"Employees",f"""
                select r->>'id' as id,
                    case when r->>'kind'='Warehouse' then coalesce(nullif(r->>'number',''),r->>'name') else coalesce(e.full_name,r->>'name') end as title,
                    concat_ws(' · ',case when r->>'kind'='Warehouse' and r->>'number'<>'' then r->>'name' end,
                        nullif(r->>'area',''),nullif(r->>'role',''),nullif(r->>'phone',''),nullif(r->>'email','')) as subtitle
                from (select case when metadata_key like :prefix then cast(metadata_value as jsonb) end as r
                      from public.app_metadata where metadata_key like :prefix) entries
                left join employees e on 'e'||e.id=r->>'identity'
                where r->>'kind'='{kind}' and r->>'active'='true'
                  and (coalesce(r->>'identity','')='' or e.active)
                  and coalesce(r->>'start','')<=:today
                  and coalesce(nullif(r->>'end',''),'9999-12-31')>=:today
            """)
    if enabled[modules.PUBLISHED]:
        collect("PMT schedule",modules.PUBLISHED,"""
            select id,run_name as title,concat_ws(' · ', '#'||id,cycle_start,cycle_end) as subtitle
            from pmt_schedule_runs where lower(trim(status))='published'
        """)
    if enabled[modules.BET]:
        collect("BET schedule",modules.BET,"""
            select s.id,s.schedule_name as title,concat_ws(' · ', '#'||s.id,s.status,s.start_date,s.end_date) as subtitle
            from schedules s where s.status in ('Published','Draft','Paused')
              and exists (select 1 from schedule_items i where i.schedule_id=s.id and i.work_type='Brand Enhancement')
        """)
    if enabled["Calibration"]:
        collect("Calibration schedule","Calibration","""
            select id,schedule_name as title,concat_ws(' · ', '#'||id,status,start_date,end_date) as subtitle
            from schedules where schedule_type='Calibration Scheduler'
        """)
    if enabled[modules.ORDERS] and "pm_work_order_snapshots" in tables:
        collect("Work order",modules.ORDERS,"""
            select id,work_order_id as title,store_number as subtitle
            from pm_work_order_snapshots where workspace_key=:slug
        """)
    if enabled["equipment"] and {"equipment_reporting_work_orders","equipment_reporting_snapshots"} <= tables:
        collect("Equipment order","equipment","""
            select distinct on(w.wo) w.snapshot_id as id,w.wo as title,
                concat_ws(' · ',w.store,w.equipment,w.status,s.as_of) as subtitle
            from equipment_reporting_work_orders w join equipment_reporting_snapshots s on s.id=w.snapshot_id
            where s.status='Validated' and strpos(lower(w.wo),:q)>0
            order by w.wo,s.as_of desc,s.id desc
        """)
    if enabled[modules.GPS] and "gps_batches" in tables:
        collect("Vehicle",modules.GPS,"""
            select distinct on(v) profile_id as id,v as title,'GPS' as subtitle
            from gps_batches b cross join lateral (
                select jsonb_array_elements_text(b.receipt->'vehicles') as v
                union all
                select btrim(value) from unnest(string_to_array(b.profile->>'vehicles',',')) as declared(value)
                where nullif(b.profile->>'from','') is not null and nullif(b.profile->>'to','') is not null
            ) vehicles
            where b.removed_at is null and nullif(v,'') is not null order by v,b.at desc,b.id desc
        """)
    return sorted(results,key=lambda r:not r["exact"])
