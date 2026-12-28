"""Catalog checks shared by the release preflight and the selected workspace API."""
from sqlalchemy import text

COLUMNS = {
    "personal_routes": dict(id="int4", owner_id="int4", version="int4", day="date", name="text",
                            plan="jsonb", updated_at="timestamptz"),
    "personal_places": dict(id="int4", owner_id="int4", place="jsonb"),
    "personal_checkins": dict(visit_id="int4", owner_id="int4", recorded_by="text", local_time="time",
                              route_id="int4", previous="jsonb", request_id="uuid", visit_version="timestamp"),
}

# Writes omit these fields and rely on the workspace to populate them.
GENERATED = {"personal_routes": {"id", "version", "updated_at"}, "personal_places": {"id"}}


def ready(connection, schema):
    # Resolve only objects in the selected workspace, even if the search path has a fallback.
    rows = connection.execute(text("""
        select c.relname, jsonb_object_agg(a.attname, t.typname) as fields,
               array_agg(a.attname) filter (where a.atthasdef or a.attidentity <> '') as generated,
               has_table_privilege(c.oid,'SELECT') and has_table_privilege(c.oid,'INSERT')
               and has_table_privilege(c.oid,'UPDATE') and has_table_privilege(c.oid,'DELETE') as writable,
               (select array_agg(pg_get_constraintdef(k.oid)) from pg_constraint k
                where k.conrelid=c.oid and k.convalidated) as constraints
        from pg_namespace n join pg_class c on c.relnamespace=n.oid
        join pg_attribute a on a.attrelid=c.oid and a.attnum>0 and not a.attisdropped
        join pg_type t on t.oid=a.atttypid
        where n.nspname=:schema and c.relkind='r'
              and c.relname in ('personal_routes','personal_places','personal_checkins')
        group by c.oid
    """), {"schema": schema})
    tables = {r.relname: r for r in rows}
    for name, columns in COLUMNS.items():
        row = tables.get(name)
        if not row or not row.writable or not columns.items() <= row.fields.items():
            return False
        if not GENERATED.get(name, set()).issubset(row.generated or ()):
            return False
        keys = set(row.constraints or [])
        if name == "personal_checkins":
            if not {"PRIMARY KEY (visit_id)", "UNIQUE (owner_id, request_id)"} <= keys:
                return False
        elif "PRIMARY KEY (id)" not in keys:
            return False
    return bool(connection.scalar(text("""
        select count(*)=4 from pg_constraint k
        join pg_class c on c.oid=k.conrelid join pg_namespace n on n.oid=c.relnamespace
        where n.nspname=:schema and k.contype='f' and k.convalidated and (
            (c.relname in ('personal_routes','personal_places') and k.confrelid='public.app_users'::regclass
                and k.confdeltype='c' and pg_get_constraintdef(k.oid) like 'FOREIGN KEY (owner_id) %')
            or (c.relname='personal_checkins' and (
                (k.confrelid=to_regclass(format('%I.site_visits',n.nspname)) and k.confdeltype='c'
                 and pg_get_constraintdef(k.oid) like 'FOREIGN KEY (visit_id) %')
                or (k.confrelid=to_regclass(format('%I.personal_routes',n.nspname)) and k.confdeltype='n'
                    and pg_get_constraintdef(k.oid) like 'FOREIGN KEY (owner_id, route_id) %')
            )))
    """), {"schema": schema}))
